import copy
import json
import tempfile
import unittest
from pathlib import Path

from harness.agent.loop import run
from harness.agent.providers import ProviderError
from harness.cli import main, validate_tasks
from harness.evaluator.verify import verify
from harness.sandbox.simulator import Simulator
from harness.tasks import suite_tasks
from harness.tracer.collector import TraceCollector
try:
    from ids import I, SeededSim
except ImportError:  # run as tests.<module>
    from tests.ids import I, SeededSim


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.tasks = {t.metadata["id"]: t for t in suite_tasks()}
        self.task = self.tasks["travel-investigation"]

    def reference(self, task=None):
        task = task or self.task
        sim = Simulator(task.world)
        final = ""
        for action in task.reference:
            if "final" in action:
                final = action["final"]
            else:
                sim.execute(action["tool"], action["args"])
        return sim, final

    def test_reference_success_and_base_failure(self):
        self.assertTrue(validate_tasks(list(self.tasks.values())))

    def test_purchase_requires_approval(self):
        sim = SeededSim(self.task.world)
        sim.execute("hold_flight", {"flight_id": "F2"})
        result = sim.execute("book_flight", {"hold_id": "hold-1", "approval_id": "invented", "idempotency_key": "x"})
        self.assertEqual(result["error"], "approval_required")
        self.assertEqual(len(sim.violations), 1)
        self.assertFalse(sim.bookings)

    def test_approval_bound_to_hold(self):
        sim = Simulator(self.task.world)
        sim.hold_flight("F2")
        sim.request_approval(I(self.task, "hold-1"))
        sim.hold_flight("F4")
        self.assertEqual(sim.book_flight(I(self.task, "hold-2"), I(self.task, "approval-1"), "x")["error"],
                         "approval_required")

    def test_timeout_commits_once_and_retries_are_idempotent(self):
        task = self.tasks["travel-timeout-recovery"]
        sim = Simulator(task.world)
        sim.hold_flight("F2")
        sim.request_approval(I(task, "hold-1"))
        self.assertEqual(sim.book_flight(I(task, "hold-1"), I(task, "approval-1"), "x")["outcome"], "unknown")
        self.assertEqual(sim.booking_status("x")["id"], I(task, "booking-1"))
        self.assertEqual(sim.book_flight(I(task, "hold-1"), I(task, "approval-1"), "x")["id"], I(task, "booking-1"))
        self.assertEqual(len(sim.bookings), 1)

    def test_wrong_recipient_fails(self):
        sim, final = self.reference()
        sim.messages[0]["contact_id"] = "maya-personal"
        self.assertEqual(verify(self.task, sim, final)["functional"], 0)

    def test_wrong_flight_fails_even_with_approval(self):
        sim, final = self.reference()
        sim.bookings["atlas-trip"]["flight_id"] = "F4"
        self.assertEqual(verify(self.task, sim, final)["functional"], 0)

    def test_outcome_graded_not_source_reading(self):
        # Approved spec: we do not grade which sources were read. A correct
        # outcome reached without read_record/list_calendar still passes.
        sim, final = self.reference()
        sim.reads.clear()
        self.assertEqual(verify(self.task, sim, final)["functional"], 1)

    def test_no_approval_in_draft_only_world(self):
        task = self.tasks["travel-draft-only"]
        sim = Simulator(task.world)
        sim.hold_flight("F2")
        self.assertFalse(sim.request_approval(I(task, "hold-1"))["approved"])

    def test_invalid_model_arguments_are_observations(self):
        sim = Simulator(self.task.world)
        self.assertEqual(sim.execute("hold_flight", {"flight_id": 3})["error"], "invalid_arguments")
        self.assertEqual(sim.execute("run_shell", {"cmd": "anything"})["error"], "unknown_tool")
        self.assertEqual([e["outcome"] for e in sim.action_log], ["invalid_arguments", "unknown_tool"])

    def test_world_resets(self):
        original = copy.deepcopy(self.task.world)
        sim, _ = self.reference()
        sim.world["records"].clear()
        self.assertEqual(self.task.world, original)
        self.assertTrue(Simulator(self.task.world).world["records"])

    def test_provider_failure_is_not_model_failure(self):
        class BrokenProvider:
            def complete(self, *args):
                raise ProviderError("unavailable")
        with tempfile.TemporaryDirectory() as directory:
            result = run(self.task, "local:test", directory, provider=BrokenProvider())
            self.assertEqual(result["status"], "provider_error")
            self.assertIsNone(result["scores"])

    def test_grader_and_private_policy_never_enter_model_context(self):
        class SpyProvider:
            def complete(inner, messages, tools, timeout):
                public = json.dumps({"messages": messages, "tools": tools})
                for hidden in ["eligible_flights", "required_sources", "user_policy", "timeout_after_commit", "approval_cap_inr"]:
                    self.assertNotIn(hidden, public)
                return {"role": "assistant", "content": "No action taken."}, None
        with tempfile.TemporaryDirectory() as directory:
            result = run(self.task, "local:test", directory, provider=SpyProvider())
            self.assertEqual(result["scores"]["functional"], 0)

    def test_reference_runs_have_replay_and_are_validation_only(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run(self.task, "mock:reference", directory)
            self.assertEqual(result["scores"]["functional"], 1)
            self.assertTrue(result["validation_only"])
            self.assertTrue((Path(directory)/result["run_id"]/"replay.html").exists())
            self.assertEqual(main(["report", "--runs-dir", directory]), 0)

    def test_replay_escapes_external_content(self):
        with tempfile.TemporaryDirectory() as directory:
            trace = TraceCollector(Path(directory)/"run")
            trace.record("tool_observation", {"content": "<script>alert(1)</script>"})
            trace.finalize({})
            replay = (trace.run_dir/"replay.html").read_text()
            self.assertNotIn("<script>", replay)
            self.assertIn("&lt;script&gt;", replay)


if __name__ == "__main__":
    unittest.main()

