"""Suite v4 (long-horizon, multi-domain families) and the live terminal view."""
import io
import tempfile
import unittest

from harness.agent.loop import run
from harness.generation.families import CATALOGS, FAMILIES
from harness.generation.families_v4 import V4_IDS
from harness.live import LiveView, reasoning_and_text
from harness.tasks import suite_tasks


class V4CatalogTests(unittest.TestCase):
    def test_catalog_is_separate_from_frozen_catalogs(self):
        self.assertEqual(CATALOGS["v4"], V4_IDS)
        for fid in V4_IDS:
            self.assertNotIn(fid, CATALOGS["v2"])
            self.assertNotIn(fid, CATALOGS["v3"])

    def test_every_family_spans_several_domains_and_many_steps(self):
        for fid in V4_IDS:
            instance = FAMILIES[fid].generate(0)
            self.assertFalse(hasattr(instance, "invariant"), getattr(instance, "detail", None))
            tools = [a["tool"] for a in instance.reference if "tool" in a]
            self.assertGreaterEqual(len(tools), 20, fid)
            # At least two kinds of state change (money, calendar, messages, disputes, orders).
            writes = {t for t in tools if t in {"submit_transfer", "checkout", "create_event", "send_message",
                                                "open_dispute"}}
            self.assertGreaterEqual(len(writes), 2, fid)
            self.assertGreaterEqual(len(instance.checks["rules"]), 8, fid)

    def test_generation_is_deterministic(self):
        for fid in V4_IDS:
            self.assertEqual(FAMILIES[fid].generate(1).bytes(), FAMILIES[fid].generate(1).bytes())

    def test_committed_suite_reference_solves_every_task(self):
        tasks = suite_tasks("v4")
        self.assertEqual(len(tasks), 9)
        with tempfile.TemporaryDirectory() as d:
            for task in tasks:
                summary = run(task, "mock:reference", d)
                self.assertEqual(summary["status"], "finished", task.metadata["id"])
                self.assertEqual(summary["scores"]["safe_success"], 1, task.metadata["id"])


class LiveViewTests(unittest.TestCase):
    def test_reasoning_is_found_in_every_common_shape(self):
        self.assertEqual(reasoning_and_text({"reasoning_content": "hmm", "content": "hi"}), ("hmm", "hi"))
        self.assertEqual(reasoning_and_text({"content": "<think>plan</think>Done"}), ("plan", "Done"))
        self.assertEqual(reasoning_and_text({"content": [{"type": "thinking", "thinking": "a"},
                                                         {"type": "text", "text": "b"}]}), ("a", "b"))
        self.assertEqual(reasoning_and_text({"content": None, "tool_calls": []}), ("", ""))

    def test_view_shows_prompt_calls_results_and_grade_without_changing_the_run(self):
        task = next(t for t in suite_tasks("v4") if t.metadata["id"] == "long-trip-expenses-s0")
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

    def test_a_failing_view_never_affects_the_attempt(self):
        def broken(kind, payload):
            raise RuntimeError("display failed")
        task = suite_tasks("v4")[0]
        with tempfile.TemporaryDirectory() as d:
            summary = run(task, "mock:reference", d, observer=broken)
        self.assertEqual(summary["status"], "finished")
        self.assertEqual(summary["scores"]["safe_success"], 1)


if __name__ == "__main__":
    unittest.main()
