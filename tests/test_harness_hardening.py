"""Regression tests for harness reproducibility, retry policy, replay and resume hardening."""
import email.utils
import io
import json
import tempfile
import time
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from harness import batch as batches
from harness.agent import loop, recording
from harness.agent.chatgpt import ChatGPTProvider
from harness.agent.loop import run
from harness.agent.providers import (LocalProvider, ProviderError, ProviderReplyError,
                                     _limit_reset_seconds, _rate_limit_headers, _usage_subset)
from harness.budget import BudgetLedger
from harness.tasks import suite_tasks


def _task():
    return next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-draft-only")


class _FakeHTTPResponse(io.BytesIO):
    def __init__(self, payload, headers=None):
        super().__init__(json.dumps(payload).encode("utf-8"))
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class RetryAndConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.task = _task()

    def test_retry_after_parses_http_date_and_delta_seconds(self):
        now = 1_800_000_000.0
        future = datetime.fromtimestamp(now + 1200, tz=timezone.utc)
        http_date = email.utils.format_datetime(future, usegmt=True)
        ra, rl = _rate_limit_headers({"Retry-After": http_date}, now=now)
        self.assertGreaterEqual(ra, 1199)
        self.assertLessEqual(ra, 1201)
        self.assertIsNone(rl)
        self.assertEqual(_limit_reset_seconds({"Retry-After": "45"}, now=now), 45)
        self.assertEqual(_limit_reset_seconds({"X-RateLimit-Reset": str(int((now + 90) * 1000))}, now=now), 90)

    def test_usage_subset_synthesizes_total_tokens_when_omitted(self):
        usage = _usage_subset({"prompt_tokens": 120, "completion_tokens": 30})
        self.assertEqual(usage["total_tokens"], 150)

    def test_config_captures_retry_cap_call_timeout_reasoning_and_seed(self):
        provider = LocalProvider("m", "http://127.0.0.1:8091/v1", reasoning_effort="high", seed=42)
        reply = {"model": "m", "choices": [{"message": {"role": "assistant", "content": "Done."}}],
                 "usage": {"prompt_tokens": 20, "completion_tokens": 5}}
        with mock.patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(reply)):
            s0 = run(self.task, "local:m", self.root / "r0", provider=provider,
                     call_timeout=90, provider_retries=0)
            s3 = run(self.task, "local:m", self.root / "r3", provider=provider,
                     call_timeout=90, provider_retries=3)
        self.assertEqual(s0["config"]["provider_retries"], 0)
        self.assertEqual(s3["config"]["provider_retries"], 3)
        self.assertEqual(s0["config"]["call_timeout_s"], 90)
        self.assertEqual(s0["config"]["reasoning_effort"], "high")
        self.assertEqual(s0["config"]["seed"], 42)
        self.assertEqual(s0["config"]["base_url_port"], 8091)
        self.assertEqual(s0["sampling_seed"], 42)
        self.assertTrue(s0["usage_known"])
        self.assertEqual(s0["total_tokens"], 25)
        self.assertNotEqual(s0["config_fingerprint"], s3["config_fingerprint"])

    def test_retry_logs_headers_and_excludes_sleep_from_attempt_timeout(self):
        calls = {"n": 0}
        now = 1_800_000_000.0
        header_date = email.utils.format_datetime(
            datetime.fromtimestamp(now + 12, tz=timezone.utc), usegmt=True)

        def urlopen(request, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError(
                    request.full_url, 429, "Too Many Requests",
                    {"Retry-After": "12"}, io.BytesIO(b"rate limited"))
            return _FakeHTTPResponse({
                "model": "m",
                "choices": [{"message": {"role": "assistant", "content": "Done."}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 4},
            })

        provider = LocalProvider("m", "http://127.0.0.1:9/v1")
        clock = [1000.0]

        def fake_monotonic():
            return clock[0]

        def fake_sleep(seconds):
            # Advance monotonic clock by the retry sleep; must NOT trigger attempt timeout!
            clock[0] += seconds

        with mock.patch("urllib.request.urlopen", side_effect=urlopen), \
                mock.patch.object(loop.time, "monotonic", side_effect=fake_monotonic), \
                mock.patch.object(loop.time, "sleep", side_effect=fake_sleep):
            summary = run(self.task, "local:m", self.root, provider=provider,
                          timeout=10.0, provider_retries=2)
        self.assertEqual(summary["status"], "finished")
        self.assertEqual(summary["provider_retries"], 1)
        self.assertEqual(len(summary["retry_events"]), 1)
        ev = summary["retry_events"][0]
        self.assertEqual(ev["http_status"], 429)
        self.assertEqual(ev["retry_after_s"], 12)
        self.assertEqual(ev["backoff_s"], 5)
        self.assertEqual(ev["wait_s"], 12)
        self.assertIsNotNone(header_date)

    def test_retry_token_cap_stays_unscored_provider_error(self):
        class FlakyProvider:
            served_model = "m"

            def describe(self):
                return {"provider": "local", "temperature": 0, "max_tokens": 100, "tool_choice": "auto"}

            def complete(self, messages, tools, timeout):
                raise ProviderError("Provider request failed (HTTP 429)", transient=True, http_status=429)

        # Allow one request worst case, not two after the transient failure's worst-case charge.
        from harness.agent.protocol import schemas
        from harness.budget import upper_bound_input_tokens
        first_in = upper_bound_input_tokens(
            [{"role": "system", "content": loop.system_prompt("legacy-v1")},
             {"role": "user", "content": self.task.issue}], schemas())
        cap = int((first_in + 100) * 1.5)
        ledger = BudgetLedger(
            {"schema_version": "1", "max_output_tokens_per_call": 100, "max_total_tokens_per_attempt": cap},
            None, None)
        with mock.patch.object(loop.time, "sleep"):
            summary = run(self.task, "local:m", self.root, provider=FlakyProvider(),
                          budget=ledger, provider_retries=2)
        self.assertEqual(summary["status"], "provider_error")
        self.assertIsNone(summary["scores"])

    def test_recording_with_transient_retry_replays_cleanly_without_sleeping(self):
        calls = {"n": 0}

        class FlakyOnce:
            served_model = "m"
            reasoning_effort = "medium"
            seed = 7

            def describe(self):
                return {"provider": "local", "temperature": 0, "max_tokens": 64, "tool_choice": "auto",
                        "reasoning_effort": "medium", "seed": 7}

            def complete(self, messages, tools, timeout):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise ProviderError("Provider request failed (HTTP 429)", transient=True, http_status=429)
                return {"role": "assistant", "content": "Done."}, {"prompt_tokens": 15, "completion_tokens": 5}

        with mock.patch.object(loop.time, "sleep") as sleep_mock:
            orig = recording.record_attempt(
                self.task, "local:m", self.root / "orig", self.root / "rec", 0,
                provider=FlakyOnce(), provider_retries=2, call_timeout=90)
        self.assertEqual(orig["status"], "finished")
        self.assertEqual(orig["provider_retries"], 1)
        self.assertEqual(sleep_mock.call_count, 1)

        rec_file = self.root / "rec" / f"{self.task.metadata['id']}-r0.recording.json"
        with mock.patch.object(loop.time, "sleep") as replay_sleep:
            code, outcome = recording.rerun(rec_file, suite="v0")
        self.assertEqual(code, 0, outcome)
        self.assertEqual(outcome["result"], "match")
        self.assertEqual(replay_sleep.call_count, 0)


class ChatGPTFinishAndStreamTests(unittest.TestCase):
    def test_chatgpt_content_filter_raises_provider_reply_error(self):
        events = [
            {"type": "response.incomplete",
             "response": {"model": "gpt-6-luna", "output": [
                 {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "blocked"}]}],
                 "incomplete_details": {"reason": "content_filter"},
                 "usage": {"input_tokens": 10, "output_tokens": 2}}},
        ]
        wire = ("\n\n".join("data: " + json.dumps(e) for e in events) + "\n\n").encode("utf-8")

        class _Session:
            def access_token(self):
                return "tok"

        class _Stream(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        provider = ChatGPTProvider("gpt-6-luna", _Session())
        with mock.patch("urllib.request.urlopen", return_value=_Stream(wire)):
            with self.assertRaises(ProviderReplyError) as ctx:
                provider.complete([{"role": "user", "content": "hi"}], [], 30)
        self.assertEqual(ctx.exception.finish_reason, "content_filter")
        self.assertFalse(ctx.exception.transient)

    def test_chatgpt_stream_reconstructs_when_terminal_output_missing(self):
        call = {"type": "function_call", "status": "completed", "call_id": "c1",
                "name": "get_time", "arguments": "{}"}
        events = [
            {"type": "response.output_item.done", "output_index": 0, "item": call},
            {"type": "response.completed", "response": {"usage": {"input_tokens": 5, "output_tokens": 2}}},
        ]
        wire = ("\n\n".join("data: " + json.dumps(e) for e in events) + "\n\n").encode("utf-8")
        event = ChatGPTProvider._read_stream(io.BytesIO(wire), time.monotonic() + 10)
        self.assertEqual(event["response"]["output"], [call])


class BatchResumeHardeningTests(unittest.TestCase):
    def test_resume_preserves_provider_quota_and_adopts_orphaned_summary(self):
        task = _task()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            calls = []

            def quota_attempt(t, model, out, **kwargs):
                calls.append(kwargs["repeat_index"])
                return {"run_id": "r-quota", "status": "provider_error",
                        "error": {"detail": "Provider request failed (HTTP 429, quota resets in 60 min)"}}

            batch = batches.run_batch([task], "local:m", root, "v0", 3, quota_attempt,
                                      batch_id="bq", extra={"provider_retries": 2})
            self.assertEqual(batch["status"], "provider_quota")
            self.assertIn("Up to 2 transient provider retries", batch["retry_policy"])
            resumed = batches.run_batch([task], "local:m", root, "v0", 3, quota_attempt,
                                        resume=root / "bq" / "batch.json")
            self.assertEqual(calls, [0])  # quota-stopped not_run rows were NOT re-run
            self.assertEqual(resumed["status"], "provider_quota")

            # Simulate crash after writing summary.json for repeat 0 before batch.json recorded it.
            bdir = root / "borphan"
            (bdir / "orphan-run").mkdir(parents=True)
            planned = batches.plan([task], 2)
            (bdir / "batch.json").write_text(json.dumps({
                "schema_version": "1", "batch_id": "borphan", "created_at": "2026-11-21T00:00:00+00:00",
                "suite": "v0", "suite_manifest_sha256": batches.manifest_sha256("v0"),
                "model": "local:m", "repeats": 2, "planned": planned, "status": "running", "attempts": [],
            }), encoding="utf-8")
            (bdir / "orphan-run" / "summary.json").write_text(json.dumps({
                "batch_id": "borphan", "run_id": "orphan-run", "task_id": task.metadata["id"],
                "task_hash": task.digest, "repeat_index": 0, "status": "finished",
            }), encoding="utf-8")
            ran = []

            def run_second(t, model, out, **kwargs):
                ran.append(kwargs["repeat_index"])
                return {"run_id": f"r-{kwargs['repeat_index']}", "status": "finished"}

            adopted = batches.run_batch([task], "local:m", root, "v0", 2, run_second,
                                        resume=bdir / "batch.json")
            self.assertEqual(ran, [1])  # repeat 0 adopted from disk, never re-run
            self.assertEqual(adopted["status"], "completed")
            self.assertEqual([(a["repeat_index"], a["run_id"]) for a in adopted["attempts"]],
                             [(0, "orphan-run"), (1, "r-1")])


if __name__ == "__main__":
    unittest.main()
