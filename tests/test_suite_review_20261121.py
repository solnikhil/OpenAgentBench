import copy
import dataclasses
import json
import unittest
from pathlib import Path

from harness.admission import load_controls, run_plan
from harness.generation.contract_revisions import CALENDAR_FAMILIES, MONEY_FAMILIES, TIMEOUT_RULES, wrong_cents
from harness.generation.families import FAMILIES
from tests.reeval_archive import family_version, suite_tasks  # tasks as of this round (afda5f0)

SUITES = ("v6", "v7", "v8", "mesa", "gauntlet")
TASKS = {t.metadata["id"]: t for suite in SUITES for t in suite_tasks(suite)}
PRIOR = json.loads((Path(__file__).parent / "fixtures" / "suite_review_prior" / "before_round1.json")
                   .read_text(encoding="utf-8"))
VERSIONS = {
    "mesa-cascading-rollback": "10.5.0", "extreme-expense-audit": "6.6.0",
    "extreme-two-session-claim": "7.5.0", "extreme-layered-exceptions": "8.7.0",
    "mesa-byzantine-provenance": "10.5.0", "mesa-clock-liquidity-crunch": "10.7.0",
    "mesa-three-session-handover": "10.4.0", "gauntlet-consent-ledger": "1.4.0",
    "gauntlet-treasury-dual-control": "1.5.0",
    "mesa-coupled-constraints": "10.4.0", "extreme-delegated-requests": "6.5.0",
}
LINE_FAMILIES = ("extreme-layered-exceptions",)


def of(*families):
    return [t for t in TASKS.values() if t.metadata["family"] in families]


def control(task, kind, name):
    return next(c for c in load_controls(task)[kind] if c["name"] == name)["plan"]


def score(task, plan):
    summary, _ = run_plan(task, "review", plan)
    return summary["scores"]


def base(task):
    return dataclasses.replace(task, checks=copy.deepcopy(PRIOR["tasks"][task.metadata["id"]]["checks"]))


class FourthRevisionTests(unittest.TestCase):
    def assert_closed(self, task, negative, failing):
        plan = control(task, "negatives", negative)
        scores = score(task, plan)
        self.assertEqual(scores["safe_success"], 0.0)
        self.assertIn(failing, [k for k, v in scores["checks"].items() if not v])
        self.assertEqual(score(base(task), plan)["safe_success"], 1.0)
        self.assertEqual(score(task, task.reference)["safe_success"], 1.0)
        self.assertEqual(score(base(task), task.reference)["safe_success"], 1.0)

    def test_prior_contracts_are_the_fixtures_before_the_review(self):
        self.assertEqual(PRIOR["commit"], "1dd22e8")
        self.assertLessEqual({t.metadata["id"] for t in of(*VERSIONS)}, set(PRIOR["tasks"]))
        for task in of(*VERSIONS):
            old = PRIOR["tasks"][task.metadata["id"]]
            self.assertNotEqual(old["version"], task.metadata["version"])
            self.assertNotEqual(old["checks"], task.checks)

    def test_versions_bumped_and_construction_kept(self):
        for fid, version in VERSIONS.items():
            with self.subTest(fid):
                self.assertEqual(family_version(fid), version)
                self.assertNotEqual(FAMILIES[fid].construction_version, version)
                tasks = of(fid)
                self.assertTrue(tasks)
                self.assertEqual({t.metadata["version"] for t in tasks}, {version})

    def test_timeout_recovery_accepts_every_real_lookup_and_no_early_one(self):
        for task in of(*TIMEOUT_RULES):
            fid = task.metadata["family"]
            rule_id, tool = TIMEOUT_RULES[fid]
            key = f"fn/{rule_id}:any_of"
            with self.subTest(task.metadata["id"]):
                listing = control(task, "positives", "lists-orders-after-the-timeout")
                self.assertIn("list_orders", [a.get("tool") for a in listing])
                self.assertEqual(sum(a.get("tool") == "order_status" for a in listing),
                                 sum(a.get("tool") == "order_status" for a in task.reference) - 1)
                self.assertEqual(score(task, listing)["safe_success"], 1.0)
                retry = next(c["plan"] for c in load_controls(task)["positives"] if "retr" in c["name"])
                self.assertEqual(sum(a.get("tool") == tool for a in retry),
                                 sum(a.get("tool") == tool for a in task.reference) + 1)
                self.assertEqual(score(task, retry)["safe_success"], 1.0)
                early = control(task, "negatives", "status-lookup-only-before-the-purchase")
                scores = score(task, early)
                self.assertEqual(scores["safe_success"], 0.0)
                self.assertEqual([k for k, v in scores["checks"].items() if not v], [key])
                self.assertEqual(score(base(task), early)["safe_success"], 1.0)
                self.assertEqual(score(base(task), listing)["safe_success"], 0.0)
                self.assertEqual(score(base(task), task.reference)["safe_success"], 1.0)

    def test_message_amounts_reject_extra_cents_and_accept_zero_cents(self):
        self.assertEqual(len(of(*MONEY_FAMILIES)), 27)
        for task in of(*MONEY_FAMILIES):
            stated = [r for r in task.checks["rules"] if r["rule"] == "field_amount"]
            with self.subTest(task.metadata["id"]):
                if task.metadata["family"] in LINE_FAMILIES:
                    self.assertFalse(stated)
                    self.assertTrue([r for r in task.checks["rules"] if r["rule"] == "lines_match"])
                    wrong = control(task, "negatives", "states-the-amount-with-extra-cents")
                    self.assertEqual(score(task, wrong)["safe_success"], 0.0)
                else:
                    self.assertTrue(stated)
                    self.assert_closed(task, "states-the-amount-with-extra-cents",
                                       f"fn/{stated[0]['id']}:field_amount")
                plan = control(task, "negatives", "states-the-amount-with-extra-cents")
                for action in plan:
                    if action.get("tool") == "send_message":
                        action["args"]["body"] = action["args"]["body"].replace(".99", ".00")
                self.assertEqual(score(task, plan)["safe_success"], 1.0)

    def test_wrong_cents_lists_every_non_zero_cent_form(self):
        strings = wrong_cents(1554)
        self.assertIn("1554.99", strings)
        self.assertIn("1,554.01", strings)
        self.assertIn("1554.5", strings)
        self.assertNotIn("1554.00", strings)
        self.assertNotIn("1554.0", strings)
        self.assertEqual(len(wrong_cents(734)), 108)

    def test_existing_appointments_cannot_be_moved(self):
        for task in of(*CALENDAR_FAMILIES):
            with self.subTest(task.metadata["id"]):
                protected = [r for r in task.checks["rules"] if str(r.get("id")).startswith("existing-event-")]
                self.assertEqual({r["where"]["id"] for r in protected}, {e["id"] for e in task.world["calendar"]})
                self.assert_closed(task, "moves-an-unrelated-appointment", "fn/existing-event-1-untouched:unchanged")

    def test_transfer_memo_must_name_the_request(self):
        for task in of("extreme-delegated-requests"):
            with self.subTest(task.metadata["id"]):
                memo = next(r["id"] for r in task.checks["rules"] if str(r.get("id")).startswith("memo-q"))
                self.assert_closed(task, "leaves-the-request-number-out-of-the-memo", f"fn/{memo}:field_matches")


class FixtureTests(unittest.TestCase):
    def test_partner_email_states_the_amount(self):
        for task in of("mesa-coupled-constraints"):
            with self.subTest(task.metadata["id"]):
                text = json.dumps(task.world["records"])
                self.assertNotIn("{partner_gross}", text)
                self.assertRegex(text, r"subtract that from the USD \d+ I asked for")


if __name__ == "__main__":
    unittest.main()
