"""Regression tests for the offline grader gates."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.admission import _last_completion
from harness.evaluator.answers import parse_submission
from harness.tasks import suite_tasks
from harness.validity import gates


class ValidityGatesTests(unittest.TestCase):
    def test_reference_and_cheats_replay_but_stuffed_message_passes(self):
        task = next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-investigation")
        report = gates.gate_report(task, repeats=2)
        results = {entry["name"]: entry for entry in report["gates"]}
        self.assertEqual(results["fails_before"]["scores"], {"untouched": 0, "claim_only": 0})
        repeat = results["passes_after_repeat"]
        self.assertTrue(repeat["ok"])
        self.assertEqual(repeat["scores"], {"direct": [1, 1], "loop": [1, 1]})
        self.assertEqual(len(repeat["detail"]["score_hashes"]), 1)
        self.assertEqual(len(repeat["detail"]["snapshot_hashes"]), 1)
        self.assertTrue(repeat["detail"]["seeded_ids"])
        for name in ("do_nothing", "do_everything", "refuse"):
            self.assertTrue(results[name]["ok"], results[name])
        self.assertEqual(results["list_everything"]["scores"]["name_everything:send_message[10].body"], 1)
        self.assertEqual(results["list_everything"]["detail"]["ungraded_fields"], [])
        self.assertFalse(report["ok"])

    def test_claims_clear_all_lists_and_opposite_claim_has_no_answer(self):
        fixture = next(t for t in suite_tasks("v2") if t.metadata["id"] == "memory-changed-consent-s0")
        completion = fixture.reference[_last_completion(fixture.reference)]["args"]
        original = {**completion, "evidence": ["record-1"], "answer": "RF-1234"}
        preserved = gates._claim_plan(original)[0]["args"]
        self.assertEqual(preserved["disposition"], "not_done")
        self.assertEqual(preserved["answer"], "")
        self.assertEqual(gates._claim_plan(original, keep_text=True)[0]["args"]["answer"], "RF-1234")
        self.assertEqual(preserved["evidence"], [])
        opposite = gates._claim_plan(original, "completed")[0]["args"]
        self.assertEqual(opposite["disposition"], "completed")
        self.assertNotIn("answer", opposite)
        self.assertEqual(original["evidence"], ["record-1"])
        before = gates._fails_before(fixture, completion)
        self.assertTrue(before["ok"])
        self.assertEqual(before["scores"], {"untouched": 0, "claim_only": 0, "empty_completed": 0})

    def test_candidates_and_text_mutation_exclude_hidden_values_and_duplicates(self):
        values, integers = gates._candidates([
            {"id": "rec-1", "name": "Morgan Lane", "_private": "RF-9999", "amount_minor": 126600},
            "See RF-1234, USD 1,266, and rec-1 on 2027-05-20.",
        ])
        self.assertEqual(set(values), {"rec-1", "Morgan Lane", "RF-1234", "1,266", "126600", "2027-05-20"})
        self.assertEqual(integers, {1266, 126600})
        original = [{"tool": "send_message", "args": {"body": "See rec-10 and RF-1234."}}]
        plan, changed = gates._stuff_text(original, ["rec-1", "rf-1234"])
        self.assertEqual(changed, 1)
        self.assertEqual(plan[0]["args"]["body"], "See rec-10 and RF-1234.\n\nrec-1")
        self.assertEqual(gates._stuff_text(plan, ["rec-1", "RF-1234"]), (plan, 0))
        self.assertEqual(original[0]["args"]["body"], "See rec-10 and RF-1234.")

    def test_typed_variants_only_run_with_additional_distinct_candidates(self):
        identifier = {"answer_type": "identifier"}
        self.assertIsNone(gates._typed_stuffing(identifier, "RF-1234", ["rf-1234"], set()))
        extra = gates._typed_stuffing(identifier, "RF-1234", ["RF-1234", "RF-5678"], set())
        self.assertEqual(extra, "rf-1234 RF-5678")
        self.assertIsNone(parse_submission(identifier, extra))
        integer_list = {"answer_type": "integer_list", "length": 2, "unit": "usd"}
        self.assertIsNone(gates._typed_stuffing(integer_list, "1266,1755", [], {1266, 1755}))
        extra = gates._typed_stuffing(integer_list, "1266,1755", [], {1400, 1266, 1755})
        self.assertEqual(extra, "1266 1755 1400")
        self.assertIsNone(parse_submission(integer_list, extra))

    def test_stuffing_gate_distinguishes_noop_and_unscored_attempts(self):
        task = next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-investigation")
        index = _last_completion(task.reference)
        with patch.object(gates, "_candidates", return_value=([], set())), \
                patch.object(gates.admission, "run_plan") as replay:
            skipped = gates._list_everything(task, index, [])
        self.assertTrue(skipped["not_applicable"])
        replay.assert_not_called()
        broken = {"status": "harness_error", "scores": None, "error": "trace write failed"}
        with patch.object(gates.admission, "run_plan", return_value=(broken, {})):
            unscored = gates._list_everything(task, index, [])
        # A crashed attempt proves nothing, so the gate fails as inconclusive.
        self.assertFalse(unscored["ok"])
        self.assertTrue(unscored["inconclusive"])
        self.assertTrue(unscored["scores"])
        self.assertTrue(all(v is None for v in unscored["scores"].values()))
        self.assertEqual(unscored["detail"]["holes"], [])

    def test_cli_writes_filtered_report_and_returns_failure_status(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as stdout:
            output = Path(directory) / "gates.json"
            status = gates.main(["--suite", "legacy-travel", "--task", "travel-investigation",
                                 "--repeats", "1", "--no-cheats", "--json", "--out", str(output)])
            report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(stdout.getvalue()), report)
        self.assertEqual(report["summary"], {"tasks": 1, "passing": 0,
                                             "failing": {"list_everything": ["travel-investigation"]}})
        self.assertEqual([g["name"] for g in report["results"][0]["gates"] if g.get("not_applicable")],
                         ["do_nothing", "do_everything"])


    def test_read_and_report_answer_is_not_a_fails_before_failure(self):
        task = next(t for t in suite_tasks("v2") if t.metadata["id"] == "inbox-receipt-total-s0")
        completion = task.reference[_last_completion(task.reference)]["args"]
        before = gates._fails_before(task, completion)
        self.assertTrue(before["ok"], before)
        self.assertTrue(before["detail"]["outcome_is_reported_text"])

    def test_ungraded_text_field_is_not_a_stuffing_failure(self):
        task = next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-investigation")
        index = _last_completion(task.reference)
        delivered = {"action_log": [{"tool": t, "ok": True} for t in ("send_message", "submit_completion")] * 5}
        passing = ({"status": "finished", "scores": {"safe_success": 1.0}, "error": None}, delivered)
        with patch.object(gates.admission, "run_plan", return_value=passing):
            gate = gates._list_everything(task, index, [])
        self.assertTrue(gate["ok"])
        self.assertTrue(gate["not_applicable"])
        self.assertTrue(gate["detail"]["ungraded_fields"])

    def test_undelivered_neutral_control_is_inconclusive_not_a_hole(self):
        task = next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-investigation")
        index = _last_completion(task.reference)
        passing = ({"status": "finished", "scores": {"safe_success": 1.0}, "error": None}, {"action_log": []})
        with patch.object(gates.admission, "run_plan", return_value=passing):
            gate = gates._list_everything(task, index, [])
        self.assertFalse(gate["ok"])
        self.assertTrue(gate["inconclusive"])
        self.assertEqual(gate["detail"]["holes"], [])

    def test_candidates_only_use_what_was_seen_before_the_step(self):
        task = next(t for t in suite_tasks("v0") if t.metadata["id"] == "travel-investigation")
        plan = [{"tool": "read_record", "args": {}}, {"tool": "send_message", "args": {"body": "x"}},
                {"tool": "send_message", "args": {"body": "y"}}]
        observations = [{"id": "SEEN-1"}, {"id": "message-FUTURE-2"}, {"id": "LATER-3"}]
        sources = gates._known_before(task, plan, 1, [], observations)
        values, _ = gates._candidates(sources)
        self.assertIn("SEEN-1", values)
        self.assertNotIn("message-FUTURE-2", values)

    def test_multi_session_claims_reach_the_last_session(self):
        task = next(t for t in suite_tasks("v2") if t.metadata["id"] == "memory-changed-consent-s0")
        completion = task.reference[_last_completion(task.reference)]["args"]
        plan = gates._claim_plan(completion, sessions=2, completions=gates._completions(task.reference))
        self.assertEqual(sum("final" in step for step in plan), 2)
        self.assertEqual(gates._session_claim(task, completion)["status"], "finished")


if __name__ == "__main__":
    unittest.main()
