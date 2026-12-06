"""Tests for the resumable multi-model selection runner, one-command reproduce, and plan extensions."""
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from harness import cli
from harness.multirun import (PacedProvider, build_run_manifest, execute_run_manifest,
                              reproduce, verify_endpoint_zero_price)
from harness.pilot import execute_plan, plan_evaluation
from harness.tasks import suite_tasks


class _MockRouter:
    """Loopback OpenAI-compatible router serving /models and /chat/completions with scripted 429s."""

    def __init__(self, fail_first_n=0, free_price=True, served=("demo/free-model",)):
        self.fail_first_n = fail_first_n
        self.free_price = free_price
        self.served = served
        self.requests = 0
        self.lock = threading.Lock()
        router = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return None

            def do_GET(self):  # noqa: N802
                price = "0" if router.free_price else "0.000001"
                body = {"data": [{"id": "demo/free-model:free", "name": "Demo Free",
                                  "context_length": 65536,
                                  "pricing": {"prompt": price, "completion": price}}]}
                data = json.dumps(body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):  # noqa: N802
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with router.lock:
                    router.requests += 1
                    n = router.requests
                if n <= router.fail_first_n:
                    self.send_response(429)
                    self.send_header("Retry-After", "1")
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    self.wfile.write(b"{}")
                    return
                body = {
                    "model": router.served[n % len(router.served)],
                    "choices": [{"message": {"role": "assistant", "content": "Done."}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 12},
                    "provider": "DemoHost",
                }
                data = json.dumps(body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class MultiRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_zero_price_plan_with_retries_and_seed_validates_and_runs(self):
        router = _MockRouter(fail_first_n=1, free_price=True)
        self.addCleanup(router.close)
        caps = {"protocol": "openai-chat-completions/1", "tool_calling": "openai-functions",
                "usage": "prompt_completion_tokens", "max_tokens_enforced": True,
                "reasoning_tokens": "none", "cached_input": "none", "hidden_prompt_tokens_max": 0,
                "accepted_served_models": ["demo/free-model"]}
        spec = {
            "suite": "v6", "name": "free-plan", "tasks": ["extreme-delegated-requests-s0"],
            "repeats": 1, "max_steps": 4, "timeout_s": 60, "call_timeout_s": 30,
            "provider_retries": 2, "reasoning_effort": "medium", "seed": 123,
            "max_input_tokens_per_call": 40000, "max_output_tokens_per_call": 128,
            "max_total_tokens_per_batch": 500000, "spending_limit_usd": 0,
            "pricing": {"pricing_version": "free-2026-11", "source": "router", "effective_date": "2026-11-21"},
            "models": [{"model": "demo/free-model:free", "base_url": router.url,
                        "api_key_env": "OAB_TEST_FREE_KEY", "input_per_mtok": 0, "output_per_mtok": 0,
                        "min_request_interval_s": 0, "capabilities": caps}],
        }
        plan = plan_evaluation(spec)
        self.assertEqual(plan["provider_retries"], 2)
        self.assertEqual(plan["seed"], 123)
        self.assertIn("Up to 2 transient provider retries", plan["retry_policy"])
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"],
                "authorized_by": "test", "spending_limit_usd": 0}
        with mock.patch.dict(os.environ, {"OAB_TEST_FREE_KEY": "sk-test"}), \
                mock.patch("harness.agent.loop.time.sleep"):
            result = execute_plan(plan, auth, self.root / "plan-out")
        self.assertEqual(result["models"][0]["status"], "completed")
        self.assertEqual(result["committed_usd"], 0.0)
        summary = json.loads(next((self.root / "plan-out").rglob("summary.json")).read_text(encoding="utf-8"))
        self.assertEqual(summary["provider_retries"], 1)
        self.assertEqual(summary["config"]["provider_retries"], 2)
        self.assertEqual(summary["config"]["seed"], 123)
        self.assertEqual(summary["config"]["reasoning_effort"], "medium")

    def test_selection_runner_retry_log_zero_price_guard_and_resume(self):
        router = _MockRouter(fail_first_n=1, free_price=True)
        self.addCleanup(router.close)
        # Paid endpoint must be refused by verify_endpoint_zero_price
        paid_router = _MockRouter(fail_first_n=0, free_price=False)
        self.addCleanup(paid_router.close)
        with self.assertRaises(ValueError):
            verify_endpoint_zero_price(paid_router.url, "demo/free-model:free")

        spec = {
            "name": "specialist-shakedown",
            "selections": ["selections/specialist.json"],
            "repeats": 1,
            "framing": "neutral",
            "surface": "api",
            "reasoning_effort": "medium",
            "seed": 99,
            "timeout_s": 60,
            "call_timeout_s": 30,
            "provider_retries": 2,
            "max_output_tokens_per_call": 16384,  # the selection's output floor (docs/TRACKS.md)
            "max_total_tokens_per_attempt": 500000,
            "record": True,
            "verify_replays": True,
            "models": [{
                "label": "demo-free",
                "provider": "local",
                "model": "demo/free-model:free",
                "base_url": router.url,
                "api_key_env": "OAB_TEST_FREE_KEY",
                "accepted_served_models": ["demo/free-model"],
                "require_served_model": True,
                "verify_zero_price": True,
                "min_request_interval_s": 0.01,
                "input_per_mtok": 0.0,
                "output_per_mtok": 0.0,
            }],
        }
        manifest = build_run_manifest(spec)
        with mock.patch.dict(os.environ, {"OAB_TEST_FREE_KEY": "sk-test"}), \
                mock.patch("harness.agent.loop.time.sleep"):
            res = execute_run_manifest(manifest, self.root / "runs")
            sent_after_first = router.requests
            # Resuming a completed run makes zero new requests
            res2 = execute_run_manifest(manifest, self.root / "runs", resume=True)
        self.assertTrue(res["all_completed"])
        self.assertTrue(res["replays_ok"])
        self.assertEqual(len(res["replays"]), 4)
        self.assertEqual(router.requests, sent_after_first)
        self.assertTrue(res2["all_completed"])
        retry_log = Path(res["retry_log"])
        self.assertTrue(retry_log.is_file())
        rows = [json.loads(line) for line in retry_log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["http_status"], 429)
        self.assertEqual(rows[0]["retry_after_s"], 1)
        self.assertTrue(Path(res["summary_report_md"]).is_file())
        md = Path(res["summary_report_md"]).read_text(encoding="utf-8")
        self.assertIn("demo/free-model:free", md)

    def test_nexus_auto_specs_build_and_smoke_runs_against_a_router_double(self):
        specs = Path(__file__).resolve().parents[1] / "pilots" / "selection-runs"
        for name in ("nexus-auto-smoke.json", "nexus-auto-shakedown.json"):
            entry = build_run_manifest(json.loads((specs / name).read_text(encoding="utf-8")))["models"][0]
            self.assertEqual((entry["model"], entry["served_model_rule"]), ("auto", "exact"))
            self.assertTrue(entry["require_served_model"])
            self.assertNotIn("auto", entry["accepted_served_models"])
        router = _MockRouter(served=("glm-5p3", "kimi-k3"))
        self.addCleanup(router.close)
        spec = json.loads((specs / "nexus-auto-smoke.json").read_text(encoding="utf-8"))
        spec["models"][0].update(base_url=router.url, min_request_interval_s=0)
        manifest = build_run_manifest(spec)
        with mock.patch.dict(os.environ, {"FIREWORKS_NEXUS_API_KEY": "fw_test"}):
            res = execute_run_manifest(manifest, self.root / "runs")
        self.assertTrue(res["all_completed"])
        self.assertTrue(res["replays_ok"])
        self.assertEqual(len(res["replays"]), 4)
        report = json.loads(Path(res["summary_report_json"]).read_text(encoding="utf-8"))
        calls = {}
        for cohort in report["cohorts"]:
            for served, count in cohort["served_model_calls"].items():
                calls[served] = calls.get(served, 0) + count
        self.assertEqual(sorted(calls), ["glm-5p3", "kimi-k3"])
        self.assertEqual(sum(calls.values()), router.requests)

        closed = _MockRouter(served=("claude-opus-5-5",))
        self.addCleanup(closed.close)
        spec["models"][0]["base_url"] = closed.url
        spec["name"] = "nexus-auto-closed-model"
        with mock.patch.dict(os.environ, {"FIREWORKS_NEXUS_API_KEY": "fw_test"}):
            refused = execute_run_manifest(build_run_manifest(spec), self.root / "runs-closed")
        self.assertEqual(sum(s["scored"] for s in refused["slots"]), 0)
        self.assertEqual(sum(s["provider_errors"] for s in refused["slots"]), 4)

    def test_one_command_offline_reproduce_specialist(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(["reproduce", "--selection", "selections/specialist.json",
                             "--output-dir", str(self.root / "repro")])
        self.assertEqual(code, 0, buf.getvalue())
        out = json.loads(buf.getvalue())
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "offline_reference")
        self.assertTrue(out["execution"]["all_completed"])
        self.assertTrue(out["execution"]["replays_ok"])
        self.assertEqual(len(out["execution"]["replays"]), 4)


if __name__ == "__main__":
    unittest.main()
