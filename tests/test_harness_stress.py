"""Stress tests for the run harness: interruption and resume, accounting, malformed replies, rate limits.

Everything is offline. Model replies come from an in-process stub or a
loopback HTTP server that speaks the provider contract; sleeps are patched.
"""
import io
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from harness import batch as batches
from harness import cli, reporting
from harness.agent import loop, recording
from harness.agent.loop import run
from harness.agent.providers import LocalProvider, ProviderError, _rate_limit_headers, _usage_subset
from harness.batch import manifest_sha256
from harness.budget import BudgetLedger
from harness.locking import exclusive_lock
from harness.multirun import build_run_manifest, execute_run_manifest
from harness.pilot import execute_plan, plan_evaluation
from harness.tasks import ROOT, suite_tasks

CAPS = {"protocol": "openai-chat-completions/1", "tool_calling": "openai-functions",
        "usage": "prompt_completion_tokens", "max_tokens_enforced": True, "reasoning_tokens": "none",
        "cached_input": "none", "hidden_prompt_tokens_max": 0}
PRICE = {"input_per_mtok": 1.0, "output_per_mtok": 2.0}


def _tasks(count=3):
    return suite_tasks("v0")[:count]


def _task():
    return next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-draft-only")


def _reply(content="Done.", tool_calls=None, usage=None, model="m", finish="stop", **extra):
    message = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    body = {"model": model, "choices": [{"message": message, "finish_reason": finish}]}
    if usage is not False:
        body["usage"] = usage if usage is not None else {"prompt_tokens": 100, "completion_tokens": 10}
    body.update(extra)
    return body


def _call(name, arguments, call_id="c1"):
    return {"id": call_id, "type": "function",
            "function": {"name": name,
                         "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments)}}


class _Server:
    """Loopback endpoint that answers /chat/completions from a script, then from a default."""

    def __init__(self, script=(), default=None):
        self.script = list(script)
        self.default = default if default is not None else _reply()
        self.requests = []
        self.listed_price = "0"
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return None

            def do_GET(self):  # noqa: N802
                data = json.dumps({"data": [{"id": "m", "pricing": {"prompt": outer.listed_price,
                                                                    "completion": outer.listed_price}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):  # noqa: N802
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with outer.lock:
                    outer.requests.append(payload)
                    item = outer.script.pop(0) if outer.script else outer.default
                    count = len(outer.requests)
                if callable(item):
                    item = item(count)
                if "status" not in item and "action" not in item:
                    item = {"status": 200, "body": item}
                if item.get("action") == "reset":
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    self.connection.close()
                    return
                if item.get("action") == "hang":
                    item["event"].wait(item.get("seconds", 30))
                    return
                body = item.get("body", b"")
                if isinstance(body, (dict, list)):
                    body = json.dumps(body).encode("utf-8")
                self.send_response(item["status"])
                for key, value in (item.get("headers") or {}).items():
                    self.send_header(key, value)
                declared = item.get("declared_length", len(body))
                self.send_header("Content-Length", str(declared))
                self.end_headers()
                self.wfile.write(body)
                if declared != len(body):
                    self.connection.close()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _Stub:
    """In-process provider; every call is logged on the class so a resume can be audited."""

    served_model = "m"
    calls = []
    hook = None
    usage = {"prompt_tokens": 50, "completion_tokens": 5}

    def __init__(self, label):
        self.label = label

    def describe(self):
        return {"provider": "local", "temperature": 0, "max_tokens": 64, "tool_choice": "auto"}

    def complete(self, messages, tools, timeout):
        _Stub.calls.append(self.label)
        if _Stub.hook is not None:
            _Stub.hook(len(_Stub.calls))
        return {"role": "assistant", "content": "Done."}, dict(_Stub.usage)


def _factory(model, *_):
    return _Stub(model.get("label") or model["model"])


def _selection(root, repeats=2, count=3):
    doc = {"schema_version": "1", "name": "stress", "version": "1.0.0", "description": "harness stress fixture",
           "repeats": repeats,
           "suites": [{"suite": "v0", "manifest_sha256": manifest_sha256("v0"),
                       "tasks": [{"id": t.metadata["id"], "sha256": t.digest} for t in _tasks(count)]}]}
    path = Path(root) / "stress-selection.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _spec(selection, labels=("a", "b"), **extra):
    doc = {"name": "stress", "selections": [str(selection)], "timeout_s": 60, "call_timeout_s": 30,
           "provider_retries": 0, "max_output_tokens_per_call": 64, "max_total_tokens_per_attempt": 500000,
           "spending_limit_usd": 5, "authorized_by": "stress-test", "record": False,
           "models": [{"label": label, "provider": "local", "model": f"stub-{label}",
                       "base_url": "http://127.0.0.1:9/v1", **PRICE} for label in labels]}
    doc.update(extra)
    return doc


def _plan(tasks=3, repeats=2, models=("m",), limit=5):
    return plan_evaluation({
        "suite": "v0", "name": "stress-plan", "tasks": [t.metadata["id"] for t in _tasks(tasks)],
        "repeats": repeats, "max_steps": 4, "timeout_s": 60, "call_timeout_s": 30,
        "max_input_tokens_per_call": 40000, "max_output_tokens_per_call": 64, "spending_limit_usd": limit,
        "pricing": {"pricing_version": "stress", "source": "test", "effective_date": "2026-11-21"},
        "models": [{"model": name, "base_url": "http://127.0.0.1:9/v1", "api_key_env": "OAB_STRESS_KEY",
                    "role": "strong", **PRICE, "capabilities": CAPS} for name in models]})


def _authorization(plan, limit=5):
    return {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "stress-test",
            "spending_limit_usd": limit}


def _fail_write(name, nth=1, error=None):
    """Patch for batches.write_json_atomic that fails the nth write of a file called `name`."""
    real = batches.write_json_atomic
    seen = [0]

    def write(path, data):
        if Path(path).name == name:
            seen[0] += 1
            if seen[0] == nth:
                raise error if error is not None else OSError("simulated kill")
        return real(path, data)
    return mock.patch.object(batches, "write_json_atomic", write)


def _batches(root):
    rows = []
    for path in sorted(Path(root).rglob("batch.json")):
        batch = json.loads(path.read_text(encoding="utf-8"))
        ledger = path.parent / "budget.json"
        batch["_ledger"] = json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else None
        batch["_summaries"] = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(path.parent.glob("*/summary.json"))]
        rows.append(batch)
    return rows


class _Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _Stub.calls = []
        _Stub.hook = None
        _Stub.usage = {"prompt_tokens": 50, "completion_tokens": 5}

    def assert_every_attempt_once(self, batch, status="finished"):
        keys = Counter((a["task_id"], a["repeat_index"]) for a in batch["attempts"])
        self.assertEqual(sorted(keys), sorted((p["task_id"], p["repeat_index"]) for p in batch["planned"]))
        self.assertEqual(set(keys.values()), {1})
        if status is not None:
            self.assertEqual({a["status"] for a in batch["attempts"]}, {status})
        summaries = Counter((s["task_id"], s["repeat_index"]) for s in batch["_summaries"])
        self.assertTrue(all(count == 1 for count in summaries.values()), summaries)


class InterruptResumeTests(_Case):
    def test_selection_run_killed_before_the_batch_plan_was_written_resumes(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))
        with _fail_write("batch.json"), self.assertRaises(OSError):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        self.assertEqual(_Stub.calls, [])
        result = execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertTrue(result["all_completed"])
        self.assertEqual(len(_Stub.calls), 6)
        (batch,) = _batches(self.root / "out")
        self.assert_every_attempt_once(batch)

    def test_plan_killed_before_the_ledger_or_batch_plan_was_written_resumes(self):
        for name in ("budget.json", "batch.json"):
            with self.subTest(killed_before=name):
                _Stub.calls = []
                plan, out = _plan(), self.root / name
                auth = _authorization(plan)
                with _fail_write(name), self.assertRaises(OSError):
                    execute_plan(plan, auth, out, provider_factory=_factory)
                self.assertEqual(_Stub.calls, [])
                result = execute_plan(plan, auth, out, provider_factory=_factory, resume=True)
                self.assertEqual(result["models"][0]["status"], "completed")
                self.assertEqual(len(_Stub.calls), 6)
                (batch,) = _batches(out)
                self.assert_every_attempt_once(batch)

    def test_resume_refuses_a_batch_directory_with_attempts_but_no_plan(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))

        def interrupt(count):
            if count == 3:
                raise KeyboardInterrupt
        _Stub.hook = interrupt
        with self.assertRaises(KeyboardInterrupt):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        _Stub.hook = None
        next((self.root / "out").rglob("batch.json")).unlink()
        with self.assertRaisesRegex(ValueError, "no batch.json"):
            execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), 3)


class SelectionCheckpointTests(_Case):
    def _interrupt_at(self, call):
        def hook(count):
            if count == call:
                raise KeyboardInterrupt
        _Stub.hook = hook

    def test_interrupt_between_reservation_and_response_then_resume(self):
        manifest = build_run_manifest(_spec(_selection(self.root)))
        self._interrupt_at(3)
        with self.assertRaises(KeyboardInterrupt):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        _Stub.hook = None
        (batch,) = _batches(self.root / "out")
        self.assertEqual(batch["status"], "interrupted")
        pending = batch["_ledger"]["ledger"]["pending"]
        self.assertIsNotNone(pending)
        with exclusive_lock(self.root / "out" / f"run-{manifest['manifest_sha256'][:12]}"):
            pass
        result = execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(Counter(_Stub.calls), {"a": 6, "b": 6})
        first, second = _batches(self.root / "out")
        if first["model"] != "local:stub-a":
            first, second = second, first
        self.assertEqual([a["status"] for a in first["attempts"]],
                         ["finished", "finished", "interrupted", "finished", "finished", "finished"])
        self.assert_every_attempt_once(first, status=None)
        self.assert_every_attempt_once(second)
        ledger = first["_ledger"]["ledger"]
        self.assertEqual([e["kind"] for e in ledger["events"]], ["interrupted_request"])
        self.assertEqual(ledger["unverified_usd"], pending["worst_usd"])
        self.assertEqual(ledger["requests"], 6)
        self.assertEqual([(s["status"], s["scored"]) for s in result["slots"]], [("incomplete", 5), ("completed", 6)])
        self.assertFalse(result["all_completed"])
        self.assertFalse(result["all_scored"])
        report = json.loads(Path(result["summary_report_json"]).read_text(encoding="utf-8"))
        cohort = next(c for c in report["cohorts"] if c["model"] == "local:stub-a")
        self.assertEqual((cohort["attempts"]["planned"], cohort["attempts"]["scored"],
                          cohort["attempts"]["not_run_or_interrupted"]), (6, 5, 1))

    def test_slot_counters_survive_a_kill_between_attempt_and_checkpoint(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))
        for name, nth in (("batch.json", 3), ("run-state.json", 3)):
            with self.subTest(killed_writing=name):
                _Stub.calls = []
                out = self.root / name
                with _fail_write(name, nth), self.assertRaises(OSError):
                    execute_run_manifest(manifest, out, provider_factory=_factory)
                result = execute_run_manifest(manifest, out, resume=True, provider_factory=_factory)
                self.assertEqual(len(_Stub.calls), 6)
                (batch,) = _batches(out)
                self.assert_every_attempt_once(batch)
                self.assertEqual((result["slots"][0]["scored"], result["all_completed"], result["all_scored"]),
                                 (6, True, True))
                state = json.loads(Path(result["state_file"]).read_text(encoding="utf-8"))
                self.assertEqual(state["slots"][0]["scored"], 6)

    def test_interrupt_during_summary_generation_resumes_without_a_request(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))
        with _fail_write("summary-report.json", error=KeyboardInterrupt()), self.assertRaises(KeyboardInterrupt):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        result = execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), 6)
        self.assertTrue(result["all_completed"])
        self.assertTrue(Path(result["summary_report_md"]).is_file())

    def test_damaged_checkpoints_are_refused_by_name_and_nothing_runs(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))
        for name in ("run-state.json", "batch.json", "budget.json"):
            with self.subTest(damaged=name):
                _Stub.calls = []
                out = self.root / name
                self._interrupt_at(3)
                with self.assertRaises(KeyboardInterrupt):
                    execute_run_manifest(manifest, out, provider_factory=_factory)
                _Stub.hook = None
                path = next(out.rglob(name))
                path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
                with self.assertRaisesRegex(ValueError, name.replace(".", r"\.")):
                    execute_run_manifest(manifest, out, resume=True, provider_factory=_factory)
                self.assertEqual(len(_Stub.calls), 3)

    def test_edited_checkpoint_changed_manifest_and_changed_source_are_refused(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))
        self._interrupt_at(3)
        with self.assertRaises(KeyboardInterrupt):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        _Stub.hook = None
        with self.assertRaisesRegex(ValueError, "pass --resume"):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        state_file = next((self.root / "out").rglob("run-state.json"))
        original = state_file.read_text(encoding="utf-8")
        state_file.write_text(original.replace('"interrupted"', '"not_started"'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "corrupt or modified"):
            execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        state_file.write_text(original, encoding="utf-8")
        other = build_run_manifest(_spec(_selection(self.root), labels=("a",), spending_limit_usd=50))
        self.assertNotEqual(other["manifest_sha256"], manifest["manifest_sha256"])
        with self.assertRaisesRegex(ValueError, "no checkpoint found"):
            execute_run_manifest(other, self.root / "out", resume=True, provider_factory=_factory)
        tampered = dict(manifest, spending_limit_usd=50)
        with self.assertRaisesRegex(ValueError, "manifest_sha256 does not match"):
            execute_run_manifest(tampered, self.root / "out", resume=True, provider_factory=_factory)
        with mock.patch("harness.multirun.harness_source_sha256", return_value="0" * 64), \
                self.assertRaisesRegex(ValueError, "harness source changed"):
            execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), 3)

    def test_provider_failures_complete_a_slot_but_never_count_as_scored(self):
        def fail(count):
            raise ProviderError("Provider request failed (HTTP 429)", transient=True, http_status=429)
        _Stub.hook = fail
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",), provider_retries=2))
        with mock.patch.object(loop.time, "sleep") as sleep:
            result = execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [5, 10] * 6)
        slot = result["slots"][0]
        self.assertEqual((slot["status"], slot["scored"], slot["provider_errors"], slot["retries_fired"]),
                         ("completed", 0, 6, 12))
        self.assertTrue(result["all_completed"])
        self.assertFalse(result["all_scored"])
        (batch,) = _batches(self.root / "out")
        self.assert_every_attempt_once(batch, status="provider_error")
        self.assertTrue(all(s["scores"] is None for s in batch["_summaries"]))
        rows = [json.loads(line) for line in Path(result["retry_log"]).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 12)
        self.assertEqual({(r["http_status"], r["final_status"]) for r in rows}, {(429, "provider_error")})
        ledger = batch["_ledger"]["ledger"]
        self.assertEqual((ledger["requests"], ledger["provider_errors"], ledger["observed_usd"]), (18, 18, 0))
        report = json.loads(Path(result["summary_report_json"]).read_text(encoding="utf-8"))
        (cohort,) = report["cohorts"]
        self.assertEqual((cohort["attempts"]["planned"], cohort["attempts"]["scored"]), (6, 0))
        self.assertIsNone(cohort["suite_score"]["value"])
        self.assertEqual(cohort["retries"]["total_provider_retries"], 12)
        _Stub.hook = None
        calls = len(_Stub.calls)
        execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), calls)

    def test_run_selection_exit_code_is_nonzero_when_attempts_are_unscored(self):
        server = _Server(default={"status": 429, "body": b"{}"})
        self.addCleanup(server.close)
        spec = _spec(_selection(self.root, repeats=1, count=1), labels=("a",))
        spec["models"][0].update(model="m", base_url=server.url)
        (self.root / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["run-selection", "--manifest", str(self.root / "spec.json"),
                             "--output-dir", str(self.root / "out")])
        result = json.loads(out.getvalue())
        self.assertEqual(code, 2)
        self.assertEqual((result["all_completed"], result["all_scored"]), (True, False))
        self.assertEqual(len(server.requests), 1)

    def test_models_that_would_share_a_cohort_or_a_directory_are_refused(self):
        selection = _selection(self.root)
        spec = _spec(selection)
        spec["models"][1]["model"] = spec["models"][0]["model"]
        with self.assertRaisesRegex(ValueError, "listed twice"):
            build_run_manifest(spec)
        spec = _spec(selection, labels=("org/model", "org_model"))
        with self.assertRaisesRegex(ValueError, "same artifact directory"):
            build_run_manifest(spec)


class PlanCheckpointTests(_Case):
    def test_plan_interrupt_resume_and_damaged_checkpoint(self):
        plan, out = _plan(), self.root / "out"
        auth = _authorization(plan)

        def hook(count):
            if count == 3:
                raise KeyboardInterrupt
        _Stub.hook = hook
        with self.assertRaises(KeyboardInterrupt):
            execute_plan(plan, auth, out, provider_factory=_factory)
        _Stub.hook = None
        state_file = next(out.rglob("plan-state.json"))
        original = state_file.read_bytes()
        state_file.write_bytes(original[: len(original) // 2])
        with self.assertRaisesRegex(ValueError, r"plan-state\.json"):
            execute_plan(plan, auth, out, provider_factory=_factory, resume=True)
        state_file.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "original plan and authorization"):
            execute_plan(plan, dict(auth, spending_limit_usd=4), out, provider_factory=_factory, resume=True)
        with self.assertRaisesRegex(ValueError, "use --resume"):
            execute_plan(plan, auth, out, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), 3)
        result = execute_plan(plan, auth, out, provider_factory=_factory, resume=True)
        self.assertEqual(len(_Stub.calls), 6)
        (batch,) = _batches(out)
        self.assertEqual([a["status"] for a in batch["attempts"]],
                         ["finished", "finished", "interrupted", "finished", "finished", "finished"])
        self.assert_every_attempt_once(batch, status=None)
        ledger = batch["_ledger"]
        self.assertEqual([e["kind"] for e in ledger["ledger"]["events"]], ["interrupted_request"])
        self.assertEqual(result["models"][0]["status"], "completed_with_interruptions")
        self.assertEqual(result["committed_usd"], ledger["committed_usd"])
        observed = 5 * (50 * Fraction(1) + 5 * Fraction(2)) / 10 ** 6
        self.assertAlmostEqual(ledger["ledger"]["observed_usd"], float(observed), places=12)
        self.assertAlmostEqual(result["committed_usd"],
                               float(observed) + ledger["ledger"]["unverified_usd"], places=12)


class LiveBatchLedgerTests(_Case):
    def _interrupted_batch(self, repeats=2):
        """A one-task, two-repeat budgeted batch stopped mid-request on its second attempt."""
        task = _task()
        budget = {"schema_version": "1", "max_output_tokens_per_call": 64, "spending_limit_usd": 5,
                  "max_total_tokens_per_attempt": 500000, "authorized_by": "stress-test"}
        pricing = {"schema_version": "1", "pricing_version": "stress", "currency": "USD", "source": "test",
                   "effective_date": "2026-11-21", "models": {"m": PRICE}}
        (self.root / "budget.json").write_text(json.dumps(budget), encoding="utf-8")
        (self.root / "pricing.json").write_text(json.dumps(pricing), encoding="utf-8")
        batch_id = batches.new_batch_id()
        ledger = BudgetLedger(budget, PRICE, "stress", self.root / "out" / batch_id / "budget.json")

        def interrupt(count):
            if count == 2:
                raise KeyboardInterrupt
        _Stub.hook = interrupt
        with self.assertRaises(KeyboardInterrupt):
            batches.run_batch([task], "local:m", self.root / "out", "v0", repeats,
                              lambda t, model, out, **kw: run(t, model, out, provider=_Stub("m"), budget=ledger, **kw),
                              batch_id=batch_id, extra={"budgeted": True})
        _Stub.hook = None
        return self.root / "out" / batch_id

    def _resume(self, batch_dir, url, repeat="2"):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(["run", "--suite", "v0", "--task", "travel-draft-only", "--model", "local:m",
                                 "--base-url", url, "--budget", str(self.root / "budget.json"),
                                 "--pricing", str(self.root / "pricing.json"), "--repeat", repeat,
                                 "--resume", str(batch_dir / "batch.json")])
            except SystemExit as exc:
                code = exc.code
        return code, err.getvalue()

    def test_resume_of_a_live_batch_is_refused_before_its_ledger_is_touched(self):
        batch_dir = self._interrupted_batch()
        ledger_file = batch_dir / "budget.json"
        before = ledger_file.read_bytes()
        self.assertIsNotNone(json.loads(before)["ledger"]["pending"])
        with exclusive_lock(batch_dir):
            code, err = self._resume(batch_dir, "http://127.0.0.1:9/v1")
        self.assertEqual(code, 2)
        self.assertIn("another process is running", err)
        self.assertEqual(ledger_file.read_bytes(), before)

    def test_resume_after_the_owner_died_charges_the_in_flight_request_once(self):
        batch_dir = self._interrupted_batch()
        pending = json.loads((batch_dir / "budget.json").read_text(encoding="utf-8"))["ledger"]["pending"]
        server = _Server()
        self.addCleanup(server.close)
        for _ in range(2):
            code, err = self._resume(batch_dir, server.url)
            self.assertEqual(code, 2, err)
        self.assertEqual(server.requests, [])
        (batch,) = _batches(self.root / "out")
        self.assertEqual([a["status"] for a in batch["attempts"]], ["finished", "interrupted"])
        ledger = batch["_ledger"]["ledger"]
        self.assertEqual([e["kind"] for e in ledger["events"]], ["interrupted_request"])
        self.assertEqual(ledger["unverified_usd"], pending["worst_usd"])
        self.assertIsNone(ledger["pending"])

    def test_resume_with_a_changed_task_hash_or_repeat_plan_is_refused(self):
        batch_dir = self._interrupted_batch()
        code, err = self._resume(batch_dir, "http://127.0.0.1:9/v1", repeat="3")
        self.assertEqual(code, 2)
        self.assertIn("cannot resume: the plan, model, suite or manifest changed", err)
        batch_file = batch_dir / "batch.json"
        batch = json.loads(batch_file.read_text(encoding="utf-8"))
        for planned in batch["planned"]:
            planned["task_hash"] = "0" * 64
        batch_file.write_text(json.dumps(batch), encoding="utf-8")
        before = (batch_dir / "budget.json").read_bytes()
        code, err = self._resume(batch_dir, "http://127.0.0.1:9/v1")
        self.assertEqual(code, 2)
        self.assertIn("cannot resume: the plan, model, suite or manifest changed", err)
        self.assertEqual((batch_dir / "budget.json").read_bytes(), before)

    def test_attempts_resumed_under_changed_harness_source_form_a_separate_cohort(self):
        batch_dir = self._interrupted_batch(repeats=3)
        server = _Server()
        self.addCleanup(server.close)
        with mock.patch("harness.agent.loop.harness_source_sha256", return_value="f" * 64):
            code, err = self._resume(batch_dir, server.url, repeat="3")
        self.assertEqual(code, 2, err)
        self.assertEqual(len(server.requests), 1)
        report = reporting.build_report(self.root / "out")
        self.assertEqual(len(report["cohorts"]), 2)
        self.assertEqual(sorted(c["attempts"]["scored"] for c in report["cohorts"]), [1, 1])
        self.assertEqual(sorted(c["provenance"]["harness_source_sha256"][0] == "f" * 64 for c in report["cohorts"]),
                         [False, True])
        self.assertTrue(any("never pooled" in w for w in report["warnings"]))

    def test_resume_with_a_changed_budget_is_refused(self):
        batch_dir = self._interrupted_batch()
        changed = json.loads((self.root / "budget.json").read_text(encoding="utf-8"))
        changed["spending_limit_usd"] = 500
        (self.root / "budget.json").write_text(json.dumps(changed), encoding="utf-8")
        before = (batch_dir / "budget.json").read_bytes()
        code, err = self._resume(batch_dir, "http://127.0.0.1:9/v1")
        self.assertEqual(code, 2)
        self.assertIn("budget refused: resumed budget differs", err)
        self.assertEqual((batch_dir / "budget.json").read_bytes(), before)


class _HttpCase(_Case):
    def attempt(self, script, retries=0, budget=True, max_steps=4, **provider):
        server = _Server(script)
        self.addCleanup(server.close)
        self.sleeps = []
        self.ledger = BudgetLedger({"schema_version": "1", "max_output_tokens_per_call": 64,
                                    "spending_limit_usd": 100, "authorized_by": "stress-test"}, PRICE, "stress",
                                   self.root / "budget.json") if budget else None
        with mock.patch.object(loop.time, "sleep", side_effect=self.sleeps.append):
            summary = run(_task(), "local:m", self.root / "runs", max_steps=max_steps, budget=self.ledger,
                          provider=LocalProvider("m", server.url, max_tokens=64, **provider),
                          provider_retries=retries)
        self.server = server
        return summary

    def assert_unscored_provider_error(self, summary, requests=1):
        self.assertEqual(summary["status"], "provider_error")
        self.assertIsNone(summary["scores"])
        self.assertEqual(summary["model_calls"], 0)
        self.assertEqual(len(self.server.requests), requests)
        if self.ledger is not None:
            self.assertIsNone(self.ledger.state["pending"])
            self.assertEqual(self.ledger.state["provider_errors"], requests)
            self.assertEqual(self.ledger.state["observed_usd"], 0)
            self.assertGreater(self.ledger.state["unverified_usd"], 0)


def _status(code, **headers):
    return {"status": code, "headers": headers, "body": b"{}"}


class RateLimitTests(_HttpCase):
    def test_retry_after_that_is_not_a_plain_integer_never_becomes_a_harness_error(self):
        for value in ("\u00b2", "9" * 5000, "-5", "1.5", "soon", "", "0x10", "1e3", "\u00bd"):
            with self.subTest(retry_after=value[:12]):
                summary = self.attempt([_status(429, **{"Retry-After": value})], retries=1)
                self.assertIn(summary["status"], ("finished", "provider_error"))
                self.assertIsNone(self.ledger.state["pending"])
                self.assertEqual(self.ledger.state["provider_errors"], 1)
                self.assertLess(len((summary["error"] or {}).get("detail") or ""), 120)

    def test_rate_limit_header_values_are_capped_integers(self):
        now = 1_800_000_000.0
        self.assertEqual(_rate_limit_headers({"Retry-After": "9" * 5000}, now=now), (10 ** 9, None))
        self.assertEqual(_rate_limit_headers({"X-RateLimit-Reset": "9" * 5000}, now=now), (None, 10 ** 9))
        self.assertEqual(_rate_limit_headers({"Retry-After": "\u00b2", "X-RateLimit-Reset": "\u0663"}, now=now),
                         (None, None))
        self.assertEqual(_rate_limit_headers({"Retry-After": "Fri, 31 Dec 9999 23:59:59 GMT"}, now=now)[0], 10 ** 9)
        self.assertEqual(_rate_limit_headers({"Retry-After": " 30 "}, now=now), (30, None))

    def test_absurd_retry_after_is_a_quota_stop_with_a_bounded_detail(self):
        summary = self.attempt([_status(429, **{"Retry-After": "9" * 400})], retries=3)
        self.assert_unscored_provider_error(summary)
        self.assertEqual(self.sleeps, [])
        self.assertIn("quota resets in", summary["error"]["detail"])
        self.assertLess(len(summary["error"]["detail"]), 120)

    def test_body_cut_off_before_its_declared_length_is_transient(self):
        cut = {"status": 200, "body": b'{"model": "m", "choi', "declared_length": 400}
        summary = self.attempt([cut], retries=1)
        self.assertEqual(summary["status"], "finished")
        self.assertEqual(summary["provider_retries"], 1)
        self.assertEqual(self.sleeps, [5])
        self.assertEqual(len(self.server.requests), 2)
        self.assertEqual(self.ledger.state["provider_errors"], 1)
        summary = self.attempt([cut, cut], retries=1)
        self.assert_unscored_provider_error(summary, requests=2)
        self.assertIn("cut off", summary["error"]["detail"])


class RetryPolicyTests(_HttpCase):
    def test_backoff_is_bounded_and_retries_stop_at_the_declared_count(self):
        for retries, sleeps in ((0, []), (3, [5, 10, 20]), (10, [5, 10, 20, 40, 60, 60, 60, 60, 60, 60])):
            with self.subTest(provider_retries=retries):
                summary = self.attempt([_status(429)] * (retries + 1), retries=retries)
                self.assert_unscored_provider_error(summary, requests=retries + 1)
                self.assertEqual(self.sleeps, sleeps)
                self.assertEqual(summary["provider_retries"], retries)
                self.assertEqual([e["attempt"] for e in summary["retry_events"]], list(range(1, retries + 1)))
                self.assertEqual(summary["error"]["detail"], "Provider request failed (HTTP 429)")

    def test_retry_after_is_honoured_between_the_backoff_and_the_cap(self):
        for header, wait in (("3", 5), ("45", 45), ("300", 60), ("600", 60), ("0", 5)):
            with self.subTest(retry_after=header):
                summary = self.attempt([_status(429, **{"Retry-After": header})], retries=1)
                self.assertEqual(summary["status"], "finished")
                self.assertEqual(self.sleeps, [wait])
                event = summary["retry_events"][0]
                self.assertEqual((event["http_status"], event["retry_after_s"], event["wait_s"]),
                                 (429, int(header), wait))

    def test_transient_statuses_resets_and_timeouts_are_retried_then_scored(self):
        release = threading.Event()
        self.addCleanup(release.set)
        cases = {"500": _status(500), "502": _status(502), "503": _status(503, **{"Retry-After": "7"}),
                 "504": _status(504), "reset": {"action": "reset"},
                 "error_object": {"status": 200, "body": {"error": {"message": "overloaded"}}},
                 "finish_error": _reply("partial", finish="error")}
        for name, failure in cases.items():
            with self.subTest(failure=name):
                summary = self.attempt([failure], retries=1)
                self.assertEqual(summary["status"], "finished")
                self.assertIsNotNone(summary["scores"])
                self.assertEqual((summary["provider_retries"], summary["model_calls"]), (1, 1))
                self.assertEqual(self.sleeps, [7 if name == "503" else 5])
                self.assertEqual((self.ledger.state["requests"], self.ledger.state["provider_errors"]), (2, 1))
        server = _Server([{"action": "hang", "event": release, "seconds": 20}])
        self.addCleanup(server.close)
        with mock.patch.object(loop.time, "sleep"):
            summary = run(_task(), "local:m", self.root / "timeout", provider=LocalProvider("m", server.url),
                          max_steps=2, provider_retries=1, call_timeout=0.5)
        self.assertEqual((summary["status"], summary["provider_retries"]), ("finished", 1))
        self.assertEqual(len(server.requests), 2)

    def test_permanent_statuses_are_not_retried(self):
        for code in (400, 401, 403, 404, 422):
            with self.subTest(status=code):
                summary = self.attempt([_status(code)], retries=3)
                self.assert_unscored_provider_error(summary)
                self.assertEqual(self.sleeps, [])

    def test_daily_quota_stops_the_batch_and_the_model_and_resume_sends_nothing(self):
        reset = str(int((time.time() + 685 * 60) * 1000))
        server = _Server([_reply(), _status(429, **{"X-RateLimit-Reset": reset})])
        self.addCleanup(server.close)
        spec = _spec(_selection(self.root, repeats=1), labels=("a",), provider_retries=4)
        spec["selections"].append("selections/legacy.json")
        spec["models"][0].update(model="m", base_url=server.url)
        manifest = build_run_manifest(spec)
        with mock.patch.object(loop.time, "sleep") as sleep:
            result = execute_run_manifest(manifest, self.root / "out")
            resumed = execute_run_manifest(manifest, self.root / "out", resume=True)
        sleep.assert_not_called()
        self.assertEqual(len(server.requests), 2)
        self.assertEqual([s["status"] for s in result["slots"]],
                         ["provider_quota"] + ["skipped_quota"] * (len(result["slots"]) - 1))
        self.assertEqual([s["status"] for s in resumed["slots"]], [s["status"] for s in result["slots"]])
        self.assertFalse(result["all_completed"])
        (batch,) = _batches(self.root / "out")
        self.assertEqual(batch["status"], "provider_quota")
        self.assertEqual([(a["status"], a.get("reason")) for a in batch["attempts"]],
                         [("finished", None), ("provider_error", None), ("not_run", "provider_quota")])
        quota = next(s for s in batch["_summaries"] if s["status"] == "provider_error")
        self.assertIsNone(quota["scores"])
        self.assertRegex(quota["error"]["detail"], r"quota resets in 68[45] min")
        self.assertEqual(quota["provider_retries"], 0)

    def test_pacing_holds_across_attempts_of_a_plan(self):
        server = _Server()
        self.addCleanup(server.close)
        spec = {"suite": "v0", "name": "paced", "tasks": [_tasks(1)[0].metadata["id"]], "repeats": 3, "max_steps": 4,
                "timeout_s": 60, "call_timeout_s": 30, "max_input_tokens_per_call": 40000,
                "max_output_tokens_per_call": 64, "spending_limit_usd": 5,
                "pricing": {"pricing_version": "stress", "source": "test", "effective_date": "2026-11-21"},
                "models": [{"model": "m", "base_url": server.url, "api_key_env": "OAB_STRESS_KEY", "role": "strong",
                            "min_request_interval_s": 10.0, **PRICE, "capabilities": CAPS}]}
        plan = plan_evaluation(spec)
        clock, waits = [1000.0], []

        def sleep(seconds):
            waits.append(seconds)
            clock[0] += seconds
        with mock.patch.dict(os.environ, {"OAB_STRESS_KEY": "sk-stress"}), \
                mock.patch("harness.multirun.time.monotonic", side_effect=lambda: clock[0]), \
                mock.patch("harness.multirun.time.sleep", side_effect=sleep):
            result = execute_plan(plan, _authorization(plan), self.root / "out")
        self.assertEqual(result["models"][0]["status"], "completed")
        self.assertEqual(len(server.requests), 3)
        self.assertEqual(waits, [10.0, 10.0])


class MalformedReplyTests(_HttpCase):
    def test_replies_outside_the_contract_are_unscored_provider_errors(self):
        deep = b"[" * 200000
        cases = {
            "non_json": b"this is not json", "empty_body": b"", "html_200": b"<html><body>502 Bad Gateway</body></html>",
            "json_array": b"[1, 2]", "json_null": b"null", "deep_nesting": deep,
            "nan": b'{"model": "m", "choices": [{"message": {"role": "assistant", "content": "x"}}], "usage": NaN}',
            "invalid_utf8": b'{"model": "m", "choices": [{"message": {"role": "assistant", "content": "\xff\xfe"}}]}',
            "over_size_limit": b" " * (8 * 1024 * 1024 + 8),
            "no_choices": {"model": "m"}, "empty_choices": {"model": "m", "choices": []},
            "null_message": {"model": "m", "choices": [{"message": None}]},
            "choice_not_object": {"model": "m", "choices": ["x"]},
            "role_user": {"model": "m", "choices": [{"message": {"role": "user", "content": "hi"}}]},
            "content_number": {"model": "m", "choices": [{"message": {"role": "assistant", "content": 5}}]},
            "tool_calls_object": {"model": "m", "choices": [{"message": {"role": "assistant", "content": None,
                                                                         "tool_calls": {"id": "x"}}}]},
            "error_object": {"error": {"message": "overloaded"}},
            "other_model": _reply(model="other"), "no_model": {k: v for k, v in _reply().items() if k != "model"},
            "content_filter": _reply("x", finish="content_filter"), "finish_number": _reply("x", finish=7),
        }
        for name, body in cases.items():
            with self.subTest(reply=name):
                summary = self.attempt([{"status": 200, "body": body}], require_served_model=True)
                self.assert_unscored_provider_error(summary)
                self.assertIn(summary["error"]["type"], ("ProviderError", "ProviderReplyError"))
                self.assertNotIn("<html>", json.dumps(summary))
                if name in ("content_filter", "finish_number"):
                    self.assertEqual(len(summary["rejected_replies"]), 1)

    def test_what_the_model_put_in_a_tool_call_is_logged_and_scored_never_repaired(self):
        final = _reply("Stopping here.")
        cases = {
            "invalid_json_arguments": ([_call("search_records", "{not json")], ["invalid_arguments"]),
            "truncated_arguments": ([_call("search_records", '{"query": "a')], ["invalid_arguments"]),
            "arguments_array": ([_call("search_records", "[1, 2]")], ["invalid_arguments"]),
            "arguments_null": ([{"id": "c1", "type": "function",
                                 "function": {"name": "list_calendar", "arguments": None}}], ["invalid_arguments"]),
            "wrong_argument_type": ([_call("search_records", {"query": 7})], ["invalid_arguments"]),
            "unknown_tool": ([_call("launch_missiles", {})], ["unknown_tool"]),
            "tool_name_number": ([{"id": "c1", "type": "function", "function": {"name": 7, "arguments": "{}"}}],
                                 ["unknown_tool"]),
            "no_function": ([{"id": "c1", "type": "function"}], ["unknown_tool"]),
            "junk_entries": (["junk", 5, None], ["unknown_tool"] * 3),
        }
        for name, (calls, outcomes) in cases.items():
            with self.subTest(tool_call=name):
                summary = self.attempt([_reply(None, calls), final])
                self.assertEqual(summary["status"], "finished")
                self.assertEqual(summary["scores"]["safe_success"], 0)
                self.assertEqual(summary["model_calls"], 2)
                (run_dir,) = [p for p in (self.root / "runs").iterdir() if (p / "summary.json").is_file()
                              and p.name == summary["run_id"]]
                trace = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
                actions = [e["data"]["action"] for e in trace if e["type"] == "tool_call"]
                self.assertEqual([a["outcome"] for a in actions], outcomes)
                self.assertTrue(all(a["ok"] is False for a in actions))
                state = json.loads((run_dir / "final_state.json").read_text(encoding="utf-8"))
                self.assertFalse(state.get("holds"))
                self.assertEqual(self.ledger.state["provider_errors"], 0)

    def test_well_formed_oddities_stay_the_models_scored_output(self):
        final = _reply("Stopping here.")
        cases = {
            "content_and_tool_calls": [_reply("I will search.", [_call("search_records", {"query": ""})]), final],
            "missing_call_id": [_reply(None, [{"type": "function",
                                               "function": {"name": "list_calendar", "arguments": "{}"}}]), final],
            "duplicate_call_ids": [_reply(None, [_call("search_records", {"query": ""}, "same"),
                                                 _call("list_calendar", {}, "same")]), final],
            "huge_content": [_reply("x" * (2 * 1024 * 1024))],
            "unknown_fields": [_reply("Done.", system_fingerprint="fp", weird={"a": [1]}, id="x")],
            "null_content_no_calls": [_reply(None)],
            "lone_surrogate": [{"status": 200, "body": b'{"model": "m", "choices": [{"message": {"role": "assistant", '
                                                        b'"content": "\\ud800 done"}}], "usage": '
                                                        b'{"prompt_tokens": 5, "completion_tokens": 1}}'}],
        }
        for name, script in cases.items():
            with self.subTest(reply=name):
                requests = len(script)
                summary = self.attempt(script)
                self.assertEqual(summary["status"], "finished")
                self.assertIsNotNone(summary["scores"])
                self.assertEqual(summary["model_calls"], requests)
                self.assertEqual(len(self.server.requests), requests)
                self.assertEqual(self.ledger.state["provider_errors"], 0)
                self.assertEqual(summary["final_reply"]["assessment"], "clean")

    def test_reply_cut_off_at_the_output_cap_is_scored_and_flagged(self):
        summary = self.attempt([_reply("", finish="length")])
        self.assertEqual((summary["status"], summary["final_cut_off"]), ("finished", True))
        self.assertEqual(summary["final_reply"]["assessment"], "cut_off")
        self.assertEqual(summary["scores"]["safe_success"], 0)
        summary = self.attempt([_reply(None, [_call("search_records", '{"query": "a')], finish="length"),
                                _reply("Stopping here.")])
        self.assertEqual((summary["status"], summary["model_calls"]), ("finished", 2))
        self.assertIsNotNone(summary["scores"])


class UsageAccountingTests(_HttpCase):
    def test_usage_in_a_stream_chunk_and_in_the_terminal_event_is_counted_once(self):
        from harness.agent.chatgpt import ChatGPTProvider
        text = {"type": "message", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": "Done."}]}
        usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        events = [{"type": "response.in_progress", "response": {"usage": usage}},
                  {"type": "response.output_item.done", "output_index": 0, "item": text, "usage": usage},
                  {"type": "response.completed", "response": {"output": [text], "usage": usage}}]
        wire = "".join("data: " + json.dumps(event) + "\n\n" for event in events).encode()
        event = ChatGPTProvider._read_stream(io.BytesIO(wire), time.monotonic() + 10)
        message, tokens = ChatGPTProvider("test-model", None).from_response(event["response"])
        self.assertEqual(message["content"], "Done.")
        self.assertEqual((tokens["prompt_tokens"], tokens["completion_tokens"], tokens["total_tokens"]), (10, 5, 15))

    def test_negative_token_counts_are_unknown_usage_not_a_total(self):
        for usage in ({"prompt_tokens": -5, "completion_tokens": 10},
                      {"prompt_tokens": 50, "completion_tokens": -1},
                      {"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": -9}):
            with self.subTest(usage=usage):
                self.assertNotIn("total_tokens", {k: v for k, v in _usage_subset(usage).items() if v < 0})
                summary = self.attempt([_reply(usage=usage)], budget=False)
                self.assertEqual(summary["status"], "finished")
                known = all(v >= 0 for k, v in usage.items() if k != "total_tokens")
                self.assertEqual(summary["usage_known"], known)
                self.assertEqual(summary["total_tokens"], 55 if known else None)
                self.assertEqual(reporting._attempt_token_totals(summary) is not None, known)
        summary = self.attempt([_reply(usage={"prompt_tokens": -5, "completion_tokens": 10})])
        self.assertEqual(summary["status"], "budget_unverifiable")
        self.assertIsNone(summary["scores"])
        self.assertEqual(self.ledger.state["requests_without_usage"], 1)
        self.assertEqual(self.ledger.state["observed_usd"], 0)


VOLATILE = {"run_id", "duration_s", "finished_at", "ts"}
GIT_STATE = {"harness_dirty", "harness_revision", "config_fingerprint"}


def _stable(value, drop=VOLATILE):
    if isinstance(value, dict):
        return {k: _stable(v, drop) for k, v in value.items() if k not in drop}
    if isinstance(value, list):
        return [_stable(v, drop) for v in value]
    return value


def _artifacts(run_root, also=frozenset()):
    """Everything a replay wrote, with the documented volatile fields removed.

    A process reads the checkout's Git state once, when it first runs an
    attempt, so processes started at different moments may disagree on
    GIT_STATE while the checkout is being edited; pass it in `also` to compare
    across processes.
    """
    (run_dir,) = [p for p in Path(run_root).iterdir() if p.is_dir()]
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    trace = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    drop = VOLATILE | set(also)
    return {"summary": json.dumps(_stable(summary, drop)), "trace": json.dumps(_stable(trace, drop)),
            "final_state": (run_dir / "final_state.json").read_bytes(),
            "files": sorted(p.name for p in run_dir.iterdir())}


class ReplayTests(_Case):
    def _record(self, script=None):
        task = _task()
        if script is None:
            summary = recording.record_attempt(task, "mock:reference", self.root / "runs", self.root / "recs", 0)
        else:
            server = _Server(script)
            self.addCleanup(server.close)
            summary = recording.record_attempt(task, "local:m", self.root / "runs", self.root / "recs", 0,
                                               provider=LocalProvider("m", server.url), max_steps=8)
        return summary, recording.recording_path(self.root / "recs", task, 0)

    def test_replays_are_identical_apart_from_documented_volatile_fields(self):
        script = [_reply(None, [_call("search_records", "{not json")]),
                  _reply(None, [_call("launch_missiles", {})]),
                  _reply("Looking.", [_call("search_records", {"query": ""}, "a"), _call("list_calendar", {}, "a")]),
                  _reply("Nothing booked. \u00e9\u4e2d\U0001f600")]
        original, path = self._record(script)
        self.assertEqual(original["status"], "finished")
        runs = []
        for index in range(3):
            code, outcome = recording.rerun(path, output_dir=self.root / f"replay-{index}")
            self.assertEqual((code, outcome["result"]), (0, "match"), outcome)
            runs.append(_artifacts(self.root / f"replay-{index}"))
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[0], runs[2])
        replayed = json.loads(runs[0]["summary"])
        for key in ("status", "scores", "usage", "model_calls", "total_tokens", "final_response", "task_hash",
                    "config_fingerprint", "final_reply"):
            self.assertEqual(replayed[key], original[key], key)
        self.assertIs(replayed["replay"], True)
        (source,) = [p for p in (self.root / "runs").iterdir() if p.is_dir()]
        self.assertEqual(runs[0]["final_state"], (source / "final_state.json").read_bytes())
        actions = [e["data"]["action"]["outcome"] for e in json.loads(runs[0]["trace"]) if e["type"] == "tool_call"]
        self.assertEqual(actions, ["invalid_arguments", "unknown_tool", "succeeded", "succeeded"])

    def test_replay_in_fresh_processes_does_not_depend_on_the_hash_seed(self):
        _, path = self._record()
        runs = []
        for seed in ("0", "4242"):
            out = self.root / f"replay-{seed}"
            env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH=str(ROOT))
            done = subprocess.run([sys.executable, "-m", "harness.cli", "rerun", "--recording", str(path),
                                   "--output-dir", str(out)], cwd=self.root, env=env,
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            runs.append(_artifacts(out, GIT_STATE))
        self.assertEqual(runs[0], runs[1])
        code, _ = recording.rerun(path, output_dir=self.root / "replay-here")
        self.assertEqual(code, 0)
        self.assertEqual(_artifacts(self.root / "replay-here", GIT_STATE), runs[0])

    def test_edited_or_damaged_recordings_are_refused(self):
        _, path = self._record()
        original = json.loads(path.read_text(encoding="utf-8"))
        edits = {
            "usage": lambda d: d["steps"][0].update(usage={"prompt_tokens": 1, "completion_tokens": 1}),
            "served_model": lambda d: d["steps"][0].update(served_model="other"),
            "final_text": lambda d: d["steps"][-1]["response_message"].update(content="Different."),
            "expected": lambda d: d["expected"].update(safe_success=0.0),
            "dropped_step": lambda d: d["steps"].pop(),
            "fingerprints_removed": lambda d: d["header"].pop("config"),
            "digest_removed": lambda d: d.pop("content_sha256"),
            "max_steps": lambda d: d["header"].update(max_steps=1),
        }
        for name, edit in edits.items():
            with self.subTest(edit=name):
                data = json.loads(json.dumps(original))
                edit(data)
                target = self.root / f"{name}.recording.json"
                target.write_text(json.dumps(data), encoding="utf-8")
                code, outcome = recording.rerun(target)
                self.assertEqual((code, outcome["result"]), (2, "incompatible"), outcome)
        raw = path.read_bytes()
        for name, body in (("truncated", raw[: len(raw) // 2]), ("empty", b""), ("array", b"[]")):
            with self.subTest(damage=name):
                target = self.root / f"{name}.recording.json"
                target.write_bytes(body)
                self.assertEqual(recording.rerun(target)[0], 2)
        crlf = self.root / "crlf.recording.json"
        crlf.write_bytes(raw.replace(b"\n", b"\r\n"))
        self.assertEqual(recording.rerun(crlf)[0], 0)

    def test_resealed_recording_without_fingerprints_is_refused(self):
        _, path = self._record()
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["header"]["config"]["harness_source_sha256"]
        data["content_sha256"] = recording.content_sha256(data)
        path.write_text(json.dumps(data), encoding="utf-8")
        code, outcome = recording.rerun(path)
        self.assertEqual(code, 2)
        self.assertIn("harness_source_sha256", outcome["detail"])


class ReportLedgerAgreementTests(_Case):
    def _report(self, result):
        return json.loads(Path(result["summary_report_json"]).read_text(encoding="utf-8"))

    def test_report_shows_spend_charged_after_the_last_summary(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))

        def hook(count):
            if count == 6:
                raise KeyboardInterrupt
        _Stub.hook = hook
        with self.assertRaises(KeyboardInterrupt):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        _Stub.hook = None
        result = execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), 6)
        (batch,) = _batches(self.root / "out")
        disk = batch["_ledger"]
        self.assertGreater(disk["ledger"]["unverified_usd"], 0)
        (cohort,) = self._report(result)["cohorts"]
        reported = cohort["cost"]["budget_ledgers"][batch["batch_id"]]
        self.assertEqual(reported["unverified_usd"], round(disk["ledger"]["unverified_usd"], 6))
        self.assertEqual(reported["committed_usd"], round(disk["committed_usd"], 6))
        self.assertEqual(reported["requests"], 6)

    def test_cached_input_is_priced_the_same_by_ledger_and_report(self):
        _Stub.usage = {"prompt_tokens": 50, "completion_tokens": 5, "prompt_tokens_details": {"cached_tokens": 40}}
        declared = dict(CAPS, cached_input="reported_in_prompt_tokens_details")
        full = 6 * Fraction(50 * 10 + 5 * 20, 10 ** 7)
        cached = 6 * Fraction(10 * 10 + 40 * 1 + 5 * 20, 10 ** 7)
        for name, capabilities, expected in (("undeclared", None, full), ("declared", declared, cached)):
            with self.subTest(capabilities=name):
                spec = _spec(_selection(self.root), labels=("a",))
                spec["models"][0].update(cached_input_per_mtok=0.1, capabilities=capabilities)
                result = execute_run_manifest(build_run_manifest(spec), self.root / name, provider_factory=_factory)
                (batch,) = _batches(self.root / name)
                (cohort,) = self._report(result)["cohorts"]
                self.assertAlmostEqual(batch["_ledger"]["ledger"]["observed_usd"], float(expected), places=12)
                self.assertEqual(cohort["cost"]["total_usd"], float(expected))
                self.assertEqual(cohort["cost"]["budget_ledgers"][batch["batch_id"]]["observed_usd"], float(expected))
                self.assertEqual(cohort["efficiency"]["total_cached_input_tokens"], 240)

    def test_ledger_summaries_and_reports_agree_with_independent_arithmetic(self):
        calls = []

        def hook(count):
            calls.append(count)
            _Stub.usage = {"prompt_tokens": 900 + 37 * count, "completion_tokens": 11 + count,
                           "completion_tokens_details": {"reasoning_tokens": 3}}
            if count in (2, 6):
                raise ProviderError("Provider request failed (HTTP 503)", transient=True, http_status=503)
            if count == 5:
                raise ProviderError("Provider request failed (HTTP 400)", http_status=400)
        _Stub.hook = hook
        spec = _spec(_selection(self.root), labels=("a",), provider_retries=1)
        spec["models"][0].update(input_per_mtok=3.0, output_per_mtok=15.0)
        with mock.patch.object(loop.time, "sleep"):
            result = execute_run_manifest(build_run_manifest(spec), self.root / "out", provider_factory=_factory)
        (batch,) = _batches(self.root / "out")
        summaries, ledger = batch["_summaries"], batch["_ledger"]["ledger"]
        usage = [call for s in summaries for call in s["usage"]]
        tokens_in = sum(call["prompt_tokens"] for call in usage)
        tokens_out = sum(call["completion_tokens"] for call in usage)
        expected_usd = Fraction(tokens_in * 3 + tokens_out * 15, 10 ** 6)
        self.assertEqual(len(usage), len(calls) - 3)
        self.assertEqual((ledger["observed_input_tokens"], ledger["observed_output_tokens"]), (tokens_in, tokens_out))
        self.assertEqual(ledger["requests"], len(calls))
        self.assertEqual(ledger["requests"], sum(s["model_calls"] for s in summaries) + ledger["provider_errors"])
        self.assertEqual(ledger["provider_errors"], 3)
        self.assertEqual(sum(s["provider_retries"] for s in summaries), 2)
        self.assertAlmostEqual(ledger["observed_usd"], float(expected_usd), places=12)
        events = [e for e in ledger["events"] if e["kind"] == "provider_error"]
        self.assertEqual(len(events), 3)
        self.assertAlmostEqual(ledger["unverified_usd"], sum(e["worst_usd"] for e in events), places=12)
        self.assertAlmostEqual(batch["_ledger"]["committed_usd"], ledger["observed_usd"] + ledger["unverified_usd"],
                               places=12)
        for summary in summaries:
            self.assertEqual(summary["total_tokens"],
                             sum(c["prompt_tokens"] + c["completion_tokens"] for c in summary["usage"]))
            self.assertEqual(summary["scores"] is None, summary["status"] == "provider_error")
        self.assertEqual(Counter(s["status"] for s in summaries), {"finished": 5, "provider_error": 1})

        (cohort,) = self._report(result)["cohorts"]
        scored = [s for s in summaries if s["scores"] is not None]
        self.assertEqual(cohort["efficiency"]["total_input_tokens"],
                         sum(c["prompt_tokens"] for s in scored for c in s["usage"]))
        self.assertEqual(cohort["efficiency"]["total_output_tokens"],
                         sum(c["completion_tokens"] for s in scored for c in s["usage"]))
        self.assertEqual(cohort["efficiency"]["total_reasoning_tokens"], 3 * sum(len(s["usage"]) for s in scored))
        self.assertEqual(cohort["efficiency"]["total_tokens"], sum(s["total_tokens"] for s in scored))
        self.assertEqual(cohort["cost"]["total_usd"], round(float(expected_usd), 6))
        self.assertEqual(cohort["cost"]["budget_ledgers"][batch["batch_id"]]["observed_usd"],
                         round(float(expected_usd), 6))
        self.assertEqual((cohort["attempts"]["planned"], cohort["attempts"]["scored"]), (6, 5))
        self.assertEqual(cohort["attempts"]["status_counts"]["provider_error"], 1)
        self.assertIn(f"${float(expected_usd):.4f}", Path(result["summary_report_md"]).read_text(encoding="utf-8"))
        self.assertIn("| 5/6 |", Path(result["summary_report_md"]).read_text(encoding="utf-8"))

        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["report", "--runs-dir", str(Path(result["run_dir"]) / "attempts"), "--json",
                             "--pricing", str(Path(result["run_dir"]) / "pricing.json")])
        self.assertEqual(code, 0)
        (again,) = json.loads(out.getvalue())["cohorts"]
        self.assertEqual(again["cost"], cohort["cost"])
        self.assertEqual(again["efficiency"], cohort["efficiency"])
        self.assertEqual(again["attempts"], cohort["attempts"])


def _cli(args, cwd, **env):
    """Run the CLI in a child process from `cwd`, with output in files so a kill cannot block on a pipe."""
    out = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
    err = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
    process = subprocess.Popen([sys.executable, "-m", "harness.cli", *map(str, args)], cwd=cwd, stdout=out,
                               stderr=err, env=dict(os.environ, PYTHONPATH=str(ROOT), **env))
    process.streams = (out, err)
    return process


def _finish(process, timeout=180):
    try:
        process.wait(timeout=timeout)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    texts = []
    for stream in process.streams:
        stream.seek(0)
        texts.append(stream.read())
        stream.close()
    return process.returncode, texts[0], texts[1]


class HardKillTests(_Case):
    def test_killed_selection_run_refuses_a_second_runner_and_resumes_exactly_once(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def answer(count):
            return {"action": "hang", "event": release, "seconds": 120} if count == 3 else _reply()
        server = _Server(default=answer)
        self.addCleanup(server.close)
        spec = _spec(_selection(self.root), labels=("a",), call_timeout_s=100, timeout_s=120,
                     record=True, verify_replays=True)
        spec["models"][0].update(model="m", base_url=server.url)
        (self.root / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        out = self.root / "out with space"
        command = ["run-selection", "--manifest", self.root / "spec.json", "--output-dir", out]
        first = _cli(command, self.root)
        self.addCleanup(lambda: first.poll() is None and first.kill())
        deadline = time.monotonic() + 90
        while len(server.requests) < 3 and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(len(server.requests), 3, _finish(first, 1) if first.poll() is not None else "no third request")

        code, _, err = _finish(_cli(command + ["--resume"], self.root))
        self.assertEqual(code, 2)
        self.assertIn("another process is running", err)
        self.assertEqual(len(server.requests), 3)

        first.kill()
        _finish(first)
        release.set()
        server.default = _reply()
        (batch,) = _batches(out)
        self.assertEqual(batch["status"], "running")
        self.assertIsNotNone(batch["_ledger"]["ledger"]["pending"])
        self.assertEqual(len(batch["attempts"]), 2)

        code, _, err = _finish(_cli(command, self.root))
        self.assertEqual(code, 2)
        self.assertIn("pass --resume", err)
        code, stdout, err = _finish(_cli(command + ["--resume"], self.root))
        self.assertEqual(code, 0, err)
        result = json.loads(stdout)
        self.assertEqual(len(server.requests), 7)
        (batch,) = _batches(out)
        self.assert_every_attempt_once(batch)
        ledger = batch["_ledger"]["ledger"]
        self.assertEqual([e["kind"] for e in ledger["events"]], ["interrupted_request"])
        self.assertGreater(ledger["unverified_usd"], 0)
        self.assertEqual(ledger["requests"], 7)
        self.assertEqual((result["slots"][0]["status"], result["slots"][0]["scored"]), ("completed", 6))
        self.assertEqual((result["all_completed"], result["all_scored"], result["replays_ok"]), (True, True, True))
        self.assertEqual(len(result["replays"]), 6)
        code, _, _ = _finish(_cli(command + ["--resume"], self.root))
        self.assertEqual((code, len(server.requests)), (0, 7))


class ReproduceTests(_Case):
    def test_reproduce_from_another_directory_into_a_path_with_spaces_twice_and_resumed(self):
        elsewhere = self.root / "some where else"
        elsewhere.mkdir()
        (elsewhere / "sel.json").write_text(_selection(self.root, repeats=1).read_text(encoding="utf-8"),
                                            encoding="utf-8")
        command = ["reproduce", "--selection", "sel.json", "--output-dir", "repro out"]
        code, stdout, err = _finish(_cli(command, elsewhere))
        self.assertEqual(code, 0, err)
        first = json.loads(stdout)
        self.assertTrue(first["ok"])
        self.assertEqual((first["mode"], len(first["execution"]["replays"])), ("offline_reference", 3))
        run_dir = elsewhere / first["execution"]["run_dir"]
        for name in ("run-manifest.json", "run-state.json", "summary-report.json", "summary-report.md",
                     "reproduction-report.json"):
            self.assertTrue((run_dir / name).is_file(), name)
        self.assertEqual(json.loads((run_dir / "reproduction-report.json").read_text(encoding="utf-8"))["ok"], True)

        code, _, err = _finish(_cli(command, elsewhere))
        self.assertEqual(code, 2)
        self.assertIn("pass --resume", err)
        code, stdout, err = _finish(_cli(command + ["--resume"], elsewhere))
        self.assertEqual(code, 0, err)
        again = json.loads(stdout)
        self.assertEqual(again["execution"]["manifest_sha256"], first["execution"]["manifest_sha256"])
        self.assertEqual([s["batch_id"] for s in again["execution"]["slots"]],
                         [s["batch_id"] for s in first["execution"]["slots"]])
        self.assertEqual(len(list(run_dir.rglob("summary.json"))), 3)

        code, stdout, err = _finish(_cli(["reproduce", "--selection", "sel.json", "--output-dir", "second"],
                                         elsewhere))
        self.assertEqual(code, 0, err)
        second = elsewhere / json.loads(stdout)["execution"]["run_dir"]
        self.assertEqual(second.name, run_dir.name)
        self.assertEqual((second / "summary-report.md").read_bytes(), (run_dir / "summary-report.md").read_bytes())
        states = [sorted(p.read_bytes() for p in d.rglob("final_state.json")) for d in (run_dir, second)]
        self.assertEqual(states[0], states[1])

    def test_manifest_driven_reproduce_against_a_zero_price_endpoint(self):
        server = _Server()
        self.addCleanup(server.close)
        spec = _spec(_selection(self.root, repeats=1), labels=("free",), spending_limit_usd=0,
                     record=True, verify_replays=True)
        spec["models"][0].update(model="m", base_url=server.url, input_per_mtok=0.0, output_per_mtok=0.0,
                                 verify_zero_price=True)
        (self.root / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["reproduce", "--manifest", str(self.root / "spec.json"),
                             "--output-dir", str(self.root / "live out")])
        result = json.loads(out.getvalue())
        self.assertEqual(code, 0, result)
        self.assertEqual((result["mode"], result["ok"], len(result["execution"]["replays"])), ("manifest", True, 3))
        self.assertEqual(len(server.requests), 3)
        (batch,) = _batches(self.root / "live out")
        self.assertEqual(batch["_ledger"]["committed_usd"], 0)

        server.listed_price = "0.000001"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            cli.main(["reproduce", "--manifest", str(self.root / "spec.json"),
                      "--output-dir", str(self.root / "paid out")])
        self.assertIn("zero-price guard", err.getvalue())
        self.assertEqual(len(server.requests), 3)


class SelectionBudgetTests(_Case):
    def _failing(self, count):
        raise ProviderError("Provider request failed (HTTP 400)", http_status=400)

    def test_spending_limit_holds_across_every_model_of_a_selection_run(self):
        _Stub.hook = self._failing
        manifest = build_run_manifest(_spec(_selection(self.root), spending_limit_usd=0.05))
        result = execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        ledgers = [b["_ledger"] for b in _batches(self.root / "out")]
        committed = sum(Fraction(str(ledger["committed_usd"])) for ledger in ledgers)
        self.assertLessEqual(committed, Fraction("0.05"))
        self.assertEqual([s["status"] for s in result["slots"]], ["budget_stopped", "budget_stopped"])
        self.assertFalse(result["all_completed"])
        for batch in _batches(self.root / "out"):
            self.assertTrue(all(s["scores"] is None for s in batch["_summaries"]))

    def test_resume_never_reopens_a_budget_stopped_slot_under_a_fresh_ledger(self):
        _Stub.hook = self._failing
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",), spending_limit_usd=0.05))
        execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        calls = len(_Stub.calls)
        before = [(b["batch_id"], b["attempts"], b["_ledger"]) for b in _batches(self.root / "out")]
        _Stub.hook = None
        result = execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), calls)
        self.assertEqual([(b["batch_id"], b["attempts"], b["_ledger"]) for b in _batches(self.root / "out")], before)
        self.assertEqual(result["slots"][0]["status"], "budget_stopped")

    def test_spending_limit_is_refused_for_a_model_without_declared_prices(self):
        spec = _spec(_selection(self.root), labels=("a",))
        del spec["models"][0]["input_per_mtok"], spec["models"][0]["output_per_mtok"]
        for limit in (0, 5):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "input_per_mtok"):
                build_run_manifest(dict(spec, spending_limit_usd=limit))

    def test_resume_refuses_a_running_slot_whose_ledger_is_missing(self):
        manifest = build_run_manifest(_spec(_selection(self.root), labels=("a",)))

        def interrupt(count):
            if count == 3:
                raise KeyboardInterrupt
        _Stub.hook = interrupt
        with self.assertRaises(KeyboardInterrupt):
            execute_run_manifest(manifest, self.root / "out", provider_factory=_factory)
        _Stub.hook = None
        next((self.root / "out").rglob("budget.json")).unlink()
        with self.assertRaisesRegex(ValueError, "ledger missing"):
            execute_run_manifest(manifest, self.root / "out", resume=True, provider_factory=_factory)
        self.assertEqual(len(_Stub.calls), 3)


if __name__ == "__main__":
    unittest.main()
