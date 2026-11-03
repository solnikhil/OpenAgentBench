"""End-to-end, offline: plan -> authorization -> multi-model run -> interruption -> resume -> report -> replay.

A loopback HTTP server speaks the supported protocol. The test proves every
request goes to that server only, that no request is invisibly repeated, that
the cumulative authorization holds across an interrupted model, and that no
artifact contains the API key or the private endpoint path.
"""
import io
import json
import os
import socket
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from harness.agent.providers import LocalProvider, ProviderError
from harness.locking import LockHeld, exclusive_lock
from harness.pilot import execute_plan, model_record_dir, plan_evaluation, state_dir
from harness.tasks import suite_tasks

KEY = "sk-e2e-SECRET-MARKER-777"
PRIVATE = "private-MARKER-tenant"
CAPS = {"protocol": "openai-chat-completions/1", "tool_calling": "openai-functions",
        "usage": "prompt_completion_tokens", "max_tokens_enforced": True, "reasoning_tokens": "none",
        "cached_input": "reported_in_prompt_tokens_details", "hidden_prompt_tokens_max": 0}
TASK = next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-investigation")


class FakeModels:
    """Serves the reference plan as tool calls; behaviour switches per test."""

    def __init__(self):
        self.requests = []
        self.mode = "ok"
        self.lock = threading.Lock()
        handler = self._handler()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self):
        return f"http://127.0.0.1:{self.port}/{PRIVATE}/v1"

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return None

            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with fake.lock:
                    fake.requests.append({"path": self.path, "auth": self.headers.get("Authorization"),
                                          "model": body["model"]})
                if fake.mode == "http500":
                    self._send(500, json.dumps({"error": f"bad key {KEY} at /{PRIVATE}"}).encode())
                    return
                index = sum(1 for m in body["messages"] if m["role"] == "assistant")
                step = TASK.reference[index] if index < len(TASK.reference) else {"final": "Done."}
                if "final" in step:
                    message = {"role": "assistant", "content": step["final"]}
                else:
                    message = {"role": "assistant", "content": None, "tool_calls": [{
                        "id": f"call-{index}", "type": "function",
                        "function": {"name": step["tool"], "arguments": json.dumps(step["args"])}}]}
                served = body["model"] + "-2026-01-01" if fake.mode != "substitute" else "other-model"
                usage = {"prompt_tokens": 400, "completion_tokens": 30,
                         "prompt_tokens_details": {"cached_tokens": 100}}
                if fake.mode == "no_usage":
                    usage = None
                payload = {"model": served, "choices": [{"message": message}], **({"usage": usage} if usage else {})}
                data = json.dumps(payload).encode()
                if fake.mode == "huge":
                    data = b'{"pad": "' + b"x" * (9 * 1024 * 1024) + b'"}'
                self._send(200, data)

            def _send(self, status, data):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (ConnectionResetError, BrokenPipeError):
                    pass  # the client stopped reading an oversized body, as intended

        return Handler

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def spec(fake, models=3, repeats=2, limit=1.0):
    return {"suite": "v0", "name": "e2e", "tasks": ["travel-investigation"], "repeats": repeats,
            "max_steps": 16, "timeout_s": 60, "max_input_tokens_per_call": 60000, "max_output_tokens_per_call": 64,
            "spending_limit_usd": 50, "pricing": {"pricing_version": "e2e-2026-11", "source": "fixture",
                                                  "effective_date": "2026-11-01"},
            "models": [{"model": f"m{i}", "base_url": fake.url(), "api_key_env": "OAB_E2E_KEY",
                        "input_per_mtok": 1.0, "output_per_mtok": 2.0, "cached_input_per_mtok": 0.5,
                        "capabilities": CAPS} for i in range(models)]}


class Interrupting:
    """Wraps the real adapter and simulates Ctrl-C after a billed request."""

    def __init__(self, inner, counter, at):
        self.inner, self.counter, self.at = inner, counter, at

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def complete(self, messages, tools, timeout):
        result = self.inner.complete(messages, tools, timeout)
        self.counter[0] += 1
        if self.counter[0] == self.at:
            raise KeyboardInterrupt
        return result


def guard(port):
    real = socket.socket.connect

    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and (address[0] not in ("127.0.0.1",) or address[1] != port):
            raise AssertionError(f"unexpected network connection to {address}")
        return real(sock, address)
    return mock.patch.object(socket.socket, "connect", connect)


class EndToEndPlan(unittest.TestCase):
    def setUp(self):
        self.fake = FakeModels()
        os.environ["OAB_E2E_KEY"] = KEY
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "runs"
        self.rec = Path(self.tmp.name) / "recordings"

    def tearDown(self):
        self.fake.close()
        os.environ.pop("OAB_E2E_KEY", None)
        self.tmp.cleanup()

    def factory(self, counter=None, at=None):
        def make(model, max_tokens):
            inner = LocalProvider(model["model"], model["base_url"], max_tokens, model["api_key_env"],
                                  require_served_model=True)
            return Interrupting(inner, counter, at) if counter is not None else inner
        return make

    def test_full_workflow_with_interruption_and_resume(self):
        plan = plan_evaluation(spec(self.fake))
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "e2e operator",
                "spending_limit_usd": 1.0}
        steps_per_attempt = len(TASK.reference)
        counter = [0]
        with guard(self.fake.port):
            with self.assertRaises(KeyboardInterrupt):
                # interrupt inside the first attempt of the second model
                execute_plan(plan, auth, self.out, self.rec,
                             provider_factory=self.factory(counter, at=2 * steps_per_attempt + 3))
            state = json.loads((state_dir(self.out, plan) / "plan-state.json").read_text())
            self.assertEqual([m["status"] for m in state["models"]], ["completed", "interrupted", "not_started"])
            with self.assertRaises(ValueError):  # a fresh start would double spend: refused
                execute_plan(plan, auth, self.out, self.rec, provider_factory=self.factory())
            with self.assertRaises(ValueError):  # resume needs the same authorization
                execute_plan(plan, {**auth, "note": "changed"}, self.out, self.rec,
                             provider_factory=self.factory(), resume=True)
            with exclusive_lock(state_dir(self.out, plan)):
                with self.assertRaises(LockHeld):  # a concurrent invocation refuses
                    execute_plan(plan, auth, self.out, self.rec, provider_factory=self.factory(), resume=True)
            result = execute_plan(plan, auth, self.out, self.rec, provider_factory=self.factory(), resume=True)
            sent = len(self.fake.requests)
            again = execute_plan(plan, auth, self.out, self.rec, provider_factory=self.factory(), resume=True)
            self.assertEqual(len(self.fake.requests), sent, "a completed plan resumes without any request")
        self.assertEqual([m["status"] for m in result["models"]],
                         ["completed", "completed_with_interruptions", "completed"])
        self.assertEqual(again["committed_usd"], result["committed_usd"])
        self.assertTrue(result["within_authorization"])
        # Every request reached the loopback server, was authenticated and is in a ledger.
        ledgers = [json.loads((self.out / m["batch_id"] / "budget.json").read_text()) for m in result["models"]]
        self.assertEqual(sum(l["ledger"]["requests"] for l in ledgers), len(self.fake.requests))
        self.assertTrue(all(r["auth"] == f"Bearer {KEY}" and PRIVATE in r["path"] for r in self.fake.requests))
        # The interrupted request may have been billed: charged at its worst case, never zero.
        self.assertGreater(ledgers[1]["ledger"]["unverified_usd"], 0)
        self.assertEqual(ledgers[0]["ledger"]["observed_cached_input_tokens"], 100 * ledgers[0]["ledger"]["requests"])
        # No attempt was rerun: the interrupted one is retained, the rest completed once.
        batch = json.loads((self.out / result["models"][1]["batch_id"] / "batch.json").read_text())
        keys = [(a["task_id"], a["repeat_index"]) for a in batch["attempts"]]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(sorted(a["status"] for a in batch["attempts"]), ["finished", "interrupted"])
        # Report and offline replay.
        from harness import reporting
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            reporting.report(self.out, as_json=True)
        report = json.loads(buffer.getvalue())
        self.assertEqual(len(report["cohorts"]), 3)
        from harness.agent import recording
        recordings = sorted((self.rec / "m0").glob("*.recording.json"))
        self.assertEqual(len(recordings), 2)
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("replay must be offline")):
            code, outcome = recording.rerun(recordings[0])
        self.assertEqual((code, outcome["result"]), (0, "match"))
        # No artifact or report output contains the key or the private path.
        texts = [buffer.getvalue()] + [p.read_text(encoding="utf-8", errors="replace")
                                       for p in Path(self.tmp.name).rglob("*") if p.is_file()]
        for text in texts:
            self.assertNotIn(KEY, text)
            self.assertNotIn(PRIVATE, text)

    def test_provider_failures_are_unscored_and_secret_free(self):
        plan = plan_evaluation(spec(self.fake, models=1, repeats=1))
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "e2e",
                "spending_limit_usd": 1.0}
        outcomes = {}
        for mode in ("http500", "substitute", "huge", "no_usage"):
            self.fake.mode = mode
            out = Path(self.tmp.name) / mode
            with guard(self.fake.port):
                result = execute_plan(plan, auth, out, provider_factory=self.factory())
            summary = next(out.rglob("summary.json"))
            data = json.loads(summary.read_text())
            outcomes[mode] = (data["status"], data["scores"], result["models"][0]["status"])
            for path in out.rglob("*"):
                if path.is_file():
                    text = path.read_text(errors="replace")
                    self.assertNotIn(KEY, text)
                    self.assertNotIn(PRIVATE, text)
        self.assertEqual(outcomes["http500"][:2], ("provider_error", None))
        self.assertEqual(outcomes["substitute"][:2], ("provider_error", None))
        self.assertEqual(outcomes["huge"][:2], ("provider_error", None))
        self.assertEqual(outcomes["no_usage"], ("budget_unverifiable", None, "budget_stopped"))


    def test_openrouter_function_calls_use_pinned_routing_and_usage(self):
        requested_model = "anthropic/example-tools-model"
        response = {"model": requested_model, "choices": [{"message": {
            "role": "assistant", "content": None, "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "get_time", "arguments": "{}"}}]}}],
            "usage": {"prompt_tokens": 42, "completion_tokens": 9,
                      "prompt_tokens_details": {"cached_tokens": 3},
                      "completion_tokens_details": {"reasoning_tokens": 2}}}
        captured = []

        def fake_open(request, timeout=None):
            captured.append((request, json.loads(request.data.decode("ascii"))))
            return io.BytesIO(json.dumps(response).encode("utf-8"))

        with mock.patch.dict(os.environ, {"OAB_OPENROUTER_TEST_KEY": "sk-test-not-real"}):
            provider = LocalProvider(requested_model, "https://openrouter.ai/api/v1",
                                     api_key_env="OAB_OPENROUTER_TEST_KEY",
                                     openrouter_provider="anthropic", require_served_model=True)
            with mock.patch("urllib.request.build_opener") as build_opener:
                build_opener.return_value.open.side_effect = fake_open
                message, usage = provider.complete([{"role": "user", "content": "hi"}],
                    [{"type": "function", "function": {"name": "get_time",
                      "parameters": {"type": "object", "properties": {}}}}], 5)
        self.assertEqual(provider.describe()["provider"], "openrouter")
        self.assertEqual(provider.describe()["provider_routing"]["order"], ["anthropic"])
        self.assertEqual(provider.served_model, requested_model)
        self.assertEqual(message["tool_calls"][0]["function"]["name"], "get_time")
        self.assertEqual(usage["prompt_tokens_details"]["cached_tokens"], 3)
        self.assertEqual(usage["completion_tokens_details"]["reasoning_tokens"], 2)
        request, payload = captured[0]
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-test-not-real")
        self.assertEqual(payload["model"], requested_model)
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(payload["temperature"], 0)
        self.assertEqual(payload["provider"], {
            "require_parameters": True, "allow_fallbacks": False, "order": ["anthropic"]})
        self.assertEqual(build_opener.call_args[0][0].__class__.__name__, "_NoRedirect")

    def test_openrouter_requires_credentials_before_sending(self):
        with mock.patch.dict(os.environ, {"OAB_OPENROUTER_TEST_KEY": ""}):
            provider = LocalProvider("example/model", "https://openrouter.ai/api/v1",
                                     api_key_env="OAB_OPENROUTER_TEST_KEY")
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("must not connect")):
                with self.assertRaisesRegex(ProviderError, "credential environment variable"):
                    provider.complete([{"role": "user", "content": "hi"}], [], 5)

    def test_openrouter_plan_requires_pinned_upstream(self):
        s = spec(self.fake, models=1, repeats=1)
        s["models"][0]["model"] = "anthropic/example"
        s["models"][0]["base_url"] = "https://openrouter.ai/api/v1"
        with self.assertRaisesRegex(ValueError, "require an openrouter_provider"):
            plan_evaluation(s)
        s["models"][0]["openrouter_provider"] = "anthropic"
        plan = plan_evaluation(s)
        self.assertEqual(plan["models"][0]["openrouter_provider"], "anthropic")
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"],
                "authorized_by": "offline-test", "spending_limit_usd": 1.0}
        with mock.patch.dict(os.environ, {"OAB_E2E_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "Missing OpenRouter credential"):
                execute_plan(plan, auth, self.out)
        self.assertFalse(self.out.exists(), "missing credentials must not reserve a budget")
        s["models"][0]["base_url"] = "http://openrouter.ai/api/v1"
        with self.assertRaisesRegex(ValueError, "must use HTTPS"):
            plan_evaluation(s)
        s["models"][0]["base_url"] = "https://openrouter.ai/api/v1"
        s["models"][0]["openrouter_provider"] = "../../unsafe"
        with self.assertRaises(ValueError):
            plan_evaluation(s)

    def test_recording_directory_is_safe_for_openrouter_and_untrusted_names(self):
        self.assertEqual(model_record_dir("m0"), "m0")
        self.assertEqual(model_record_dir("anthropic/example"), model_record_dir("anthropic/example"))
        for value in ("anthropic/example", "../../outside", "/tmp/x", "CON", "x\\y"):
            folder = model_record_dir(value)
            self.assertNotIn("/", folder)
            self.assertNotIn("\\\\", folder)
            self.assertNotIn("..", folder)
            self.assertTrue(folder.startswith("model-"), (value, folder))
        self.assertNotEqual(model_record_dir("anthropic/example"), model_record_dir("openai/example"))

    def test_undeclared_or_unbounded_providers_are_refused_before_any_request(self):
        for caps in (None, {**CAPS, "reasoning_tokens": "separate_field"}, {**CAPS, "max_tokens_enforced": False},
                     {**CAPS, "cached_input": "unknown"}, {**CAPS, "hidden_prompt_tokens_max": 10 ** 6}):
            s = spec(self.fake, models=1, repeats=1)
            if caps is None:
                del s["models"][0]["capabilities"]
                plan = plan_evaluation(s)
                auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "e2e",
                        "spending_limit_usd": 1.0}
                with self.assertRaises(ValueError):
                    execute_plan(plan, auth, self.out, provider_factory=self.factory())
            else:
                s["models"][0]["capabilities"] = caps
                with self.assertRaises(ValueError):
                    plan_evaluation(s)
        self.assertEqual(self.fake.requests, [])


if __name__ == "__main__":
    unittest.main()
