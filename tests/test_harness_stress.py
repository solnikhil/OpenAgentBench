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
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return None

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


class LiveBatchLedgerTests(_Case):
    def _interrupted_batch(self):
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
            batches.run_batch([task], "local:m", self.root / "out", "v0", 2,
                              lambda t, model, out, **kw: run(t, model, out, provider=_Stub("m"), budget=ledger, **kw),
                              batch_id=batch_id, extra={"budgeted": True})
        _Stub.hook = None
        return self.root / "out" / batch_id

    def _resume(self, batch_dir, url):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(["run", "--suite", "v0", "--task", "travel-draft-only", "--model", "local:m",
                                 "--base-url", url, "--budget", str(self.root / "budget.json"),
                                 "--pricing", str(self.root / "pricing.json"), "--repeat", "2",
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


class UsageAccountingTests(_HttpCase):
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
