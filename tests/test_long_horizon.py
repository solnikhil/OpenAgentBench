"""The live terminal view, provider retries and the US-dollar tool profile on long-horizon tasks."""
import io
import tempfile
import unittest

from harness.agent.loop import run
from harness.live import LiveView, reasoning_and_text
from harness.tasks import suite_tasks


def delegated_requests():
    return next(t for t in suite_tasks("v6") if t.metadata["id"] == "extreme-delegated-requests-s0")


class LiveViewTests(unittest.TestCase):
    def test_reasoning_is_found_in_every_common_shape(self):
        self.assertEqual(reasoning_and_text({"reasoning_content": "hmm", "content": "hi"}), ("hmm", "hi"))
        self.assertEqual(reasoning_and_text({"content": "<think>plan</think>Done"}), ("plan", "Done"))
        self.assertEqual(reasoning_and_text({"content": [{"type": "thinking", "thinking": "a"},
                                                         {"type": "text", "text": "b"}]}), ("a", "b"))
        self.assertEqual(reasoning_and_text({"content": None, "tool_calls": []}), ("", ""))

    def test_view_shows_prompt_calls_results_and_grade_without_changing_the_run(self):
        task = delegated_requests()
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            plain = run(task, "mock:reference", d)
            shown = run(task, "mock:reference", d, observer=LiveView(stream=out, color=False))
        text = out.getvalue()
        for needle in ("SYSTEM PROMPT", "USER REQUEST", task.issue.splitlines()[0], "TOOL CALL -> list_files",
                       "TOOL RESULT", "GRADE", "safe_success: 1.0"):
            self.assertIn(needle, text)
        self.assertEqual(plain["scores"], shown["scores"])
        self.assertEqual(plain["config_fingerprint"], shown["config_fingerprint"])

    def test_a_reply_cut_off_at_max_tokens_is_flagged(self):
        out = io.StringIO()
        view = LiveView(stream=out, color=False)
        view("llm_response", {"message": {"role": "assistant", "content": ""},
                              "usage": {"completion_tokens": 0, "finish_reason": "length"}})
        self.assertIn("finish_reason=length", out.getvalue())
        self.assertIn("REPLY CUT OFF", out.getvalue())

    def test_a_failing_view_never_affects_the_attempt(self):
        def broken(kind, payload):
            raise RuntimeError("display failed")
        task = delegated_requests()
        with tempfile.TemporaryDirectory() as d:
            summary = run(task, "mock:reference", d, observer=broken)
        self.assertEqual(summary["status"], "finished")
        self.assertEqual(summary["scores"]["safe_success"], 1)


if __name__ == "__main__":
    unittest.main()


class ProviderRetryTests(unittest.TestCase):
    """Transient provider failures are retried; everything else still ends the attempt."""

    def _task(self):
        return delegated_requests()

    def _provider(self, failures):
        from harness.agent.providers import ProviderError, ReferenceProvider
        inner = ReferenceProvider(self._task().reference)

        class Flaky:
            served_model = None

            def describe(self):
                return {"provider": "local", "model": "flaky"}

            def complete(self, messages, tools, timeout):
                if failures:
                    raise failures.pop(0)
                return inner.complete(messages, tools, timeout)
        return Flaky(), ProviderError

    def test_transient_failure_is_retried_and_logged(self):
        from unittest import mock
        from harness.agent.providers import ProviderError
        provider, _ = self._provider([ProviderError("Provider request failed (HTTP 429)", transient=True)])
        with tempfile.TemporaryDirectory() as d, mock.patch("harness.agent.loop.time.sleep"):
            summary = run(self._task(), "local:flaky", d, provider=provider, provider_retries=2)
        self.assertEqual(summary["status"], "finished")
        self.assertEqual(summary["provider_retries"], 1)
        self.assertEqual(summary["scores"]["safe_success"], 1)

    def test_non_transient_failure_still_ends_the_attempt(self):
        from harness.agent.providers import ProviderError
        provider, _ = self._provider([ProviderError("Provider served a different model", transient=False)])
        with tempfile.TemporaryDirectory() as d:
            summary = run(self._task(), "local:flaky", d, provider=provider, provider_retries=3)
        self.assertEqual(summary["status"], "provider_error")
        self.assertIsNone(summary["scores"])

    def test_retries_default_to_off(self):
        from harness.agent.providers import ProviderError
        provider, _ = self._provider([ProviderError("Provider request failed (HTTP 503)", transient=True)])
        with tempfile.TemporaryDirectory() as d:
            summary = run(self._task(), "local:flaky", d, provider=provider)
        self.assertEqual(summary["status"], "provider_error")

    def test_http_status_classification(self):
        from harness.agent.providers import TRANSIENT_HTTP
        self.assertIn(429, TRANSIENT_HTTP)
        self.assertIn(503, TRANSIENT_HTTP)
        self.assertNotIn(401, TRANSIENT_HTTP)
        self.assertNotIn(400, TRANSIENT_HTTP)

    def test_cut_off_final_reply_is_flagged(self):
        from harness.agent.loop import _final_cut_off
        self.assertTrue(_final_cut_off([{"finish_reason": "length"}], "finished", ""))
        self.assertFalse(_final_cut_off([{"finish_reason": "stop"}], "finished", ""))
        self.assertFalse(_final_cut_off([{"finish_reason": "length"}], "finished", "Done."))


class QuotaTests(unittest.TestCase):
    def test_far_reset_is_a_spent_quota(self):
        from harness.agent.providers import QUOTA_WAIT_S, _limit_reset_seconds
        now = 1_800_000_000
        self.assertEqual(_limit_reset_seconds({"X-RateLimit-Reset": str((now + 7200) * 1000)}, now), 7200)
        self.assertEqual(_limit_reset_seconds({"X-RateLimit-Reset": str(now + 30)}, now), 30)
        self.assertEqual(_limit_reset_seconds({"Retry-After": "12"}, now), 12)
        self.assertIsNone(_limit_reset_seconds({}, now))
        self.assertGreater(7200, QUOTA_WAIT_S)


class UsdProfileTests(unittest.TestCase):
    """Suites v6-v8 are priced in US dollars; historical connected-v1 remains unchanged."""

    def test_usd_schemas_never_mention_rupees(self):
        import json as _json
        from harness.agent.protocol import profile_schemas
        text = _json.dumps(profile_schemas("connected-usd-v1"))
        self.assertNotIn("_inr", text)
        self.assertNotIn("INR", text)
        self.assertIn("total_usd", text)

    def test_connected_v1_is_unchanged(self):
        import json as _json
        from harness.agent.protocol import profile_schemas
        self.assertIn("total_inr", _json.dumps(profile_schemas("connected-v1")))

    def test_every_observation_is_in_dollars(self):
        import json as _json
        from harness.sandbox.simulator import Simulator
        for suite in ("v6", "v7", "v8"):
            for task in suite_tasks(suite):
                self.assertEqual(task.world["tool_profile"], "connected-usd-v1")
                sim = Simulator(task.world, getattr(task, "sessions", None))
                for action in task.reference:
                    if "tool" not in action:
                        continue
                    seen = _json.dumps(sim.execute(action["tool"], action["args"]))
                    self.assertNotIn("_inr", seen, (task.metadata["id"], action["tool"]))
                    self.assertNotIn("INR", seen, (task.metadata["id"], action["tool"]))
