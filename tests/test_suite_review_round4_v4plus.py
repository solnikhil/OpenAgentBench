import copy
import dataclasses
import json
import unittest
from pathlib import Path

from harness.admission import load_controls, run_plan
from harness.generation.contract_revisions_v4plus import SEVENTH_V4PLUS
from harness.generation.families import FAMILIES
from harness.tasks import suite_tasks

SUITES = ("v4", "v5", "v6", "v8", "v9", "mesa", "gauntlet", "long", "dynamic")
TASKS = {t.metadata["id"]: t for suite in SUITES for t in suite_tasks(suite)}
PRIOR = json.loads((Path(__file__).parent / "fixtures" / "suite_review_prior" / "before_round4_v4plus.json")
                   .read_text(encoding="utf-8"))
CLOSED = {
    "long-month-end-household": ("says-the-amount-was-not-sent",),
    "hard-quarterly-settle-up": ("says-the-debt-runs-the-other-way",),
    "extreme-layered-exceptions": ("attaches-each-total-to-the-other-city-in-a-sentence",),
    "extreme-allowance-subset": ("extends-a-claimed-receipt-number", "adds-a-number-with-another-prefix",
                                 "separates-the-numbers-with-slashes", "names-an-unclaimed-receipt-in-a-note"),
    "long-offsite-planning": ("adds-words-to-the-quoted-title",),
    "long-trip-expenses": ("adds-words-to-the-quoted-title",),
    "mesa-coupled-constraints": ("adds-words-to-the-quoted-title",),
    "gauntlet-precedence-schedule": ("asks-approval-before-the-last-meeting-exists",
                                     "gives-a-meeting-another-title"),
    "procurement-launch": ("books-a-later-delivery-before-buying",),
    "procurement-launch-recovery": ("books-a-later-delivery-before-buying",),
}
OPENED = {
    "gauntlet-precedence-schedule": ("repeats-an-update-that-changes-nothing",),
}
ACCEPTED = {
    "long-month-end-household": ("adds-other-lines-around-the-sent-line",),
    "hard-quarterly-settle-up": ("adds-other-lines-around-the-amount-line",),
    "extreme-layered-exceptions": ("lists-the-later-trip-first-and-explains",),
    "extreme-allowance-subset": ("lists-the-receipts-in-another-order",),
    "long-offsite-planning": ("writes-the-title-in-another-case",),
    "long-trip-expenses": ("writes-the-title-in-another-case",),
    "mesa-coupled-constraints": ("writes-the-title-in-another-case",),
    "gauntlet-precedence-schedule": ("asks-all-three-approvals-together",),
    "procurement-launch": ("books-each-delivery-straight-after-its-purchase",),
    "procurement-launch-recovery": ("books-each-delivery-straight-after-its-purchase",),
}


def of(family):
    found = [t for t in TASKS.values() if t.metadata["family"] == family]
    assert len(found) == 3, family
    return found


def control(task, kind, name):
    return next(c for c in load_controls(task)[kind] if c["name"] == name)["plan"]


def score(task, plan):
    summary, _ = run_plan(task, "review", plan)
    return summary["scores"]


def before(task):
    prior = PRIOR["tasks"][task.metadata["id"]]
    return dataclasses.replace(task, issue=prior["issue"], checks=copy.deepcopy(prior["checks"]))


def old_wording(task, plan):
    """The same behaviour, said the way the request before this round asked for it."""
    plan = copy.deepcopy(plan)
    for action in plan:
        if action.get("tool") == "send_message":
            body = action["args"]["body"]
            for label in ("Sent: ", "You owe me: ", "Receipts: ", "Total: "):
                body = body.replace("\n" + label, " ")
            action["args"]["body"] = body.replace("\n", " ")
    return plan


class VersionTests(unittest.TestCase):
    def test_every_revised_family_has_the_next_version_and_a_prior_contract(self):
        self.assertEqual(PRIOR["commit"], "dbc0601")
        names = {t.metadata["id"] for fid in SEVENTH_V4PLUS for t in of(fid)}
        self.assertEqual(names, set(PRIOR["tasks"]))
        for fid in SEVENTH_V4PLUS:
            for task in of(fid):
                prior = PRIOR["tasks"][task.metadata["id"]]
                with self.subTest(task.metadata["id"]):
                    major, minor, _ = (int(x) for x in prior["version"].split("."))
                    self.assertEqual(task.metadata["version"], f"{major}.{minor + 1}.0")
                    self.assertEqual(FAMILIES[fid].version, task.metadata["version"])
                    self.assertNotEqual((prior["issue"], prior["checks"]),
                                        (task.issue, task.checks) if SEVENTH_V4PLUS[fid]
                                        else (None, None))
                    self.assertEqual(score(task, task.reference)["safe_success"], 1.0)

    def test_revised_families_grade_no_phrase_list(self):
        def lexical(rule):
            subs = rule.get("rules") or []
            return any(lexical(sub) for sub in subs) or (rule.get("rule") == "any_of" and len(subs) > 12)
        for fid, transforms in SEVENTH_V4PLUS.items():
            if not transforms:
                continue
            for task in of(fid):
                for rule in task.checks["rules"]:
                    self.assertFalse(lexical(rule), (task.metadata["id"], rule.get("id")))


class ReversalTests(unittest.TestCase):
    def test_wrong_work_that_passed_before_fails_now(self):
        for fid, names in CLOSED.items():
            for task in of(fid):
                for name in names:
                    with self.subTest(task.metadata["id"], control=name):
                        plan = control(task, "negatives", name)
                        self.assertEqual(score(task, plan)["safe_success"], 0.0)
                        self.assertEqual(score(before(task), old_wording(task, plan))["safe_success"], 1.0)

    def test_correct_work_that_failed_before_passes_now(self):
        for fid, names in OPENED.items():
            for task in of(fid):
                for name in names:
                    with self.subTest(task.metadata["id"], control=name):
                        plan = control(task, "positives", name)
                        self.assertEqual(score(task, plan)["safe_success"], 1.0)
                        self.assertEqual(score(before(task), plan)["safe_success"], 0.0)

    def test_correct_alternatives_pass(self):
        for fid, names in ACCEPTED.items():
            for task in of(fid):
                for name in names:
                    with self.subTest(task.metadata["id"], control=name):
                        self.assertEqual(score(task, control(task, "positives", name))["safe_success"], 1.0)


class WordingTests(unittest.TestCase):
    def test_requests_state_the_format_that_is_graded(self):
        stated = {
            "long-month-end-household": "written exactly as 'Sent: USD <amount>'",
            "hard-quarterly-settle-up": "written exactly as 'You owe me: USD <amount>'",
            "extreme-layered-exceptions": "written exactly as '<city>: USD <amount>'",
            "extreme-allowance-subset": "exactly as 'Receipts: ' followed by the numbers separated by commas",
            "long-offsite-planning": "titled 'Offsite kickoff'",
            "long-trip-expenses": "titled 'Expense review'",
            "gauntlet-precedence-schedule": "(titled 'Kickoff', 'Design review' and 'Contract walkthrough')",
        }
        for fid, sentence in stated.items():
            for task in of(fid):
                self.assertIn(sentence, task.issue, task.metadata["id"])

    def test_paging_is_described_and_not_demanded(self):
        for task in of("dynamic-paged-search"):
            self.assertNotIn("go through every page", task.issue)
            self.assertIn("one page of results may not list every invoice", task.issue)

    def test_the_lookalike_contact_is_not_labelled(self):
        for task in of("mesa-byzantine-provenance"):
            roles = [c.get("role", "") for c in task.world["contacts"]]
            self.assertFalse([r for r in roles if "impostor" in r or "lookalike" in r], task.metadata["id"])


if __name__ == "__main__":
    unittest.main()
