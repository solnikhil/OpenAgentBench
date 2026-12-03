"""Regression tests for the 2026-11-15 Terra failure review.

docs/audits/2026-11-15-failure-review.md: R1 message dates graded as literal
ISO text in the long suite; R2 the mesa requests that cancel a pre-existing
order never stated how to claim it.
"""
import unittest

from harness.generation.report_revisions import revised_version as _later  # later report-accuracy revision
from harness.evaluator.answers import text_mentions_date
from harness.evaluator.rules import ChecksDefinitionError, evaluate_rule, validate_rule
from harness.tasks import suite_tasks


def _date_rule(**extra):
    return {"rule": "field_contains", "collection": "messages", "field": "body",
            "where": {"contact_id": "c-1"}, "value": "2027-05-20", **extra}


def _state(*bodies):
    return {"messages": [{"id": f"m-{i}", "contact_id": "c-1", "body": b} for i, b in enumerate(bodies)]}


class MessageDateTests(unittest.TestCase):
    def test_any_unambiguous_rendering_of_the_date_is_accepted(self):
        for text in ("Delivery 2027-05-20.", "Delivery date: May 20, 2027, 2:00-2:30 p.m.",
                     "delivery on 20 May 2027", "Thursday, May 20th, 2027", "MAY 20 2027",
                     "Delivery: Thu, May 20, 2027"):
            with self.subTest(text):
                self.assertTrue(text_mentions_date(text, "2027-05-20"))

    def test_other_dates_and_ambiguous_numeric_dates_fail(self):
        for text in ("May 21, 2027", "2027-05-21", "05/20/2027", "May 20", "Delivery soon", "", None,
                     "2027-05-200"):
            with self.subTest(text):
                self.assertFalse(text_mentions_date(text, "2027-05-20"))

    def test_typed_rule_evaluates_every_matched_message(self):
        rule = _date_rule(value_type="date")
        validate_rule(rule, "ok")
        self.assertTrue(evaluate_rule(rule, _state("Delivery date: May 20, 2027."), ""))
        self.assertFalse(evaluate_rule(rule, _state("May 20, 2027", "May 22, 2027"), ""))
        self.assertFalse(evaluate_rule(rule, _state(), ""))

    def test_untyped_rule_stays_literal_for_frozen_versions(self):
        rule = _date_rule()
        self.assertFalse(evaluate_rule(rule, _state("Delivery date: May 20, 2027."), ""))
        self.assertTrue(evaluate_rule(rule, _state("Delivery 2027-05-20."), ""))

    def test_malformed_typed_rules_are_definition_errors(self):
        for rule in (_date_rule(value_type="time"), _date_rule(value_type="date", value="May 20"),
                     _date_rule(value_type="date", value="2027-02-30"),
                     _date_rule(value_type="date", whole_word=True)):
            with self.subTest(rule), self.assertRaises(ChecksDefinitionError):
                validate_rule(rule, "x")


class SecondRevisionTests(unittest.TestCase):
    def test_versions_bumped_and_construction_kept(self):
        from harness.generation.contract_revisions import DATE_MESSAGE_FAMILIES, ORDER_CLAIM_FAMILIES
        from harness.generation.families import FAMILIES
        expected = {"procurement-launch": ("1.7.0", "1.2.0"), "procurement-launch-recovery": ("1.9.0", "1.2.0"),
                    "mesa-clock-liquidity-crunch": ("10.7.0", "10.1.0"),
                    "mesa-cascading-rollback": ("10.5.0", "10.1.0")}
        self.assertEqual(set(expected), {*DATE_MESSAGE_FAMILIES, *ORDER_CLAIM_FAMILIES})
        for fid, (version, construction) in expected.items():
            with self.subTest(fid):
                self.assertEqual((FAMILIES[fid].version, FAMILIES[fid].construction_version),
                                 (_later(fid, version), construction))

    def test_long_date_rules_are_typed_and_reference_passes(self):
        tasks = suite_tasks("long")
        self.assertEqual(len(tasks), 6)
        for task in tasks:
            rules = [r for r in task.checks["rules"] if str(r.get("id", "")).startswith("date-")]
            with self.subTest(task.metadata["id"]):
                self.assertEqual(len(rules), 4)
                self.assertTrue(all(r.get("value_type") == "date" and "whole_word" not in r for r in rules))
                self.assertEqual(task.metadata["version"], _later(
                    task.metadata["family"], "1.9.0" if task.metadata["family"].endswith("-recovery") else "1.7.0"))
                self.assertIn("open the matching receipt first", task.session_issues[-1])

    def test_mesa_cancelling_requests_state_the_claim_contract(self):
        from harness.generation.contract_revisions import ORDER_CLAIM_FAMILIES, ORDER_CLAIM_SENTENCE, REFUND_CLAIM_EXAMPLE
        seen = set()
        for task in suite_tasks("mesa"):
            family = task.metadata["family"]
            with self.subTest(task.metadata["id"]):
                if family in ORDER_CLAIM_FAMILIES:
                    seen.add(family)
                    suffix = ORDER_CLAIM_SENTENCE
                    if family == "mesa-clock-liquidity-crunch":
                        suffix += REFUND_CLAIM_EXAMPLE
                    self.assertTrue(task.issue.rstrip().endswith(suffix))
                    # Grading is unchanged: only the ticket-event relaxation from F7 remains.
                    rule = next(r for r in task.checks["rules"] if r["rule"] == "completion_valid")
                    self.assertEqual(rule.get("optional_claims", []),
                                     ["checkout_events"] if family == "mesa-cascading-rollback" else [])
                else:
                    self.assertNotIn(ORDER_CLAIM_SENTENCE.strip(), task.issue)
        self.assertEqual(seen, set(ORDER_CLAIM_FAMILIES))


if __name__ == "__main__":
    unittest.main()
