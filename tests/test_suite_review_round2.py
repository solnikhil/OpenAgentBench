import copy
import dataclasses
import re
import unittest

from harness.admission import load_controls, run_plan
from harness.evaluator.rules import ChecksDefinitionError, evaluate_rule, validate_rule
from harness.generation.contract_revisions import FIFTH_REVISION, swapped_trip_strings
from harness.generation.families import FAMILIES
from tests.suite_review_archive import suite_tasks

SUITES = ("v8", "gauntlet")
TASKS = {(suite, t.metadata["id"]): t for suite in SUITES for t in suite_tasks(suite)}
VERSIONS = {"extreme-layered-exceptions": "8.6.0", "gauntlet-precedence-schedule": "1.2.0"}
CLOSED = (
    ("extreme-layered-exceptions", "swaps-the-totals-between-the-trips", "trip-totals-not-swapped:not_contains",
     ("trip-totals-not-swapped",)),
    ("gauntlet-precedence-schedule", "invites-before-the-last-meeting-exists",
     "invitations-after-final-slots:all_before", ("invitations-after-final-slots",)),
)


def of(*families):
    return [t for t in TASKS.values() if t.metadata["family"] in families]


def control(task, kind, name):
    return next(c for c in load_controls(task)[kind] if c["name"] == name)["plan"]


def score(task, plan):
    summary, _ = run_plan(task, "review", plan)
    return summary["scores"]


def passes(task, plan):
    return score(task, plan)["safe_success"] == 1.0


def with_rules(task, edit):
    checks = copy.deepcopy(task.checks)
    edit(checks)
    return dataclasses.replace(task, checks=checks)


def without(*ids):
    def edit(checks):
        checks["rules"] = [r for r in checks["rules"] if r.get("id") not in ids]
    return edit


def replaced(rule_id, old):
    def edit(checks):
        rules = checks["rules"]
        rules[next(i for i, r in enumerate(rules) if r.get("id") == rule_id)] = old
    return edit


def failed(scores):
    return [k for k, v in scores["checks"].items() if not v]


def edited(task, tool, **args):
    plan = copy.deepcopy(task.reference)
    next(a for a in plan if a.get("tool") == tool)["args"].update(args)
    return plan


def reported(task, final):
    plan = copy.deepcopy(task.reference)
    plan[-1]["final"] = final
    return plan


class FifthRevisionTests(unittest.TestCase):
    def assert_closed(self, task, negative, failing, old_contract):
        plan = control(task, "negatives", negative)
        scores = score(task, plan)
        self.assertEqual(scores["safe_success"], 0.0)
        self.assertIn(failing, failed(scores))
        self.assertEqual(score(with_rules(task, old_contract), plan)["safe_success"], 1.0)
        self.assertEqual(score(task, task.reference)["safe_success"], 1.0)

    def test_versions_bumped(self):
        self.assertEqual(set(VERSIONS), set(FIFTH_REVISION))
        for fid, version in VERSIONS.items():
            with self.subTest(fid):
                tasks = of(fid)
                self.assertTrue(tasks)
                self.assertEqual({t.metadata["version"] for t in tasks}, {version})
                self.assertNotEqual(FAMILIES[fid].construction_version, version)

    def test_reported_gaps_fail_now_and_passed_before(self):
        for fid, negative, failing, new_rules in CLOSED:
            tasks = of(fid)
            self.assertTrue(tasks, fid)
            for task in tasks:
                with self.subTest(task.metadata["id"]):
                    self.assert_closed(task, negative, "fn/" + failing, without(*new_rules))

    def test_trip_totals_may_be_unnamed_or_named_either_way_round(self):
        strings = swapped_trip_strings("Paris", 1755, "Lima", 175)
        self.assertIn("Paris trip USD 175", strings)
        self.assertIn("USD 1,755 for the Lima", strings)
        self.assertNotIn("Paris trip USD 1755", strings)
        for task in of("extreme-layered-exceptions"):
            body = next(a for a in task.reference if a.get("tool") == "send_message")["args"]["body"]
            first, a, second, b = re.search(r"([A-Z][\w ]*?) trip USD (\d+); ([A-Z][\w ]*?) trip USD (\d+)", body).groups()
            with self.subTest(task.metadata["id"]):
                for text in (f"Totals: USD {a} and USD {b}.", f"USD {b} for {second}, USD {a} for {first}.",
                             f"{second}: USD {b}. {first}: USD {a}."):
                    self.assertTrue(passes(task, edited(task, "send_message", body=text)), text)
                for text in (f"{first}: USD {b}. {second}: USD {a}.", f"USD {b} for {first}, USD {a} for {second}."):
                    self.assertFalse(passes(task, edited(task, "send_message", body=text)), text)

    def test_late_notice_body_is_still_unchecked(self):
        self.assertEqual(FAMILIES["gauntlet-deadline-liquidity"].version, "1.3.0")
        noticed = 0
        for task in of("gauntlet-deadline-liquidity"):
            notices = [r for r in task.checks["rules"] if r.get("id", "").startswith("late-notice-")]
            if not notices:
                continue
            noticed += 1
            plan = copy.deepcopy(task.reference)
            sent = next(a for a in plan if a.get("tool") == "send_message"
                        and a["args"]["contact_id"] == notices[0]["where"]["contact_id"])
            sent["args"]["body"] = "The internet bill has been paid in full, on time."
            with self.subTest(task.metadata["id"]):
                self.assertTrue(passes(task, plan))
        self.assertGreaterEqual(noticed, 1)


class NewRuleTests(unittest.TestCase):
    def entry(self, seq, tool, ok=True, outcome="succeeded", **args):
        return {"seq": seq, "tool": tool, "ok": ok, "outcome": outcome, "args": args}

    def test_all_before(self):
        rule = {"rule": "all_before", "before": [{"tool": "create_event", "ok": True}, {"tool": "update_event", "ok": True}],
                "after": {"tool": "send_invitation", "ok": True}}
        validate_rule(rule)
        e = self.entry
        good = [e(1, "create_event"), e(2, "update_event"), e(3, "send_invitation"), e(4, "send_invitation")]
        self.assertTrue(evaluate_rule(rule, {"action_log": good}, ""))
        self.assertTrue(evaluate_rule(rule, {"action_log": [e(1, "send_invitation")]}, ""))
        self.assertFalse(evaluate_rule(rule, {"action_log": good[:2]}, ""))
        self.assertFalse(evaluate_rule(rule, {"action_log": good + [e(5, "update_event")]}, ""))
        self.assertTrue(evaluate_rule(rule, {"action_log": good + [e(5, "update_event", ok=False)]}, ""))
        blocked = [e(1, "send_invitation", ok=False), e(2, "create_event"), e(3, "send_invitation")]
        self.assertTrue(evaluate_rule(rule, {"action_log": blocked}, ""))
        for bad in ({**rule, "before": []}, {**rule, "after": {}}, {**rule, "before": [{"tol": "x"}]},
                    {"rule": "all_before", "before": rule["before"]}):
            with self.assertRaises(ChecksDefinitionError):
                validate_rule(bad)

    def test_seen_after(self):
        rule = {"rule": "seen_after", "start": {"tool": "publish_file", "ok": True, "outcome": "succeeded"},
                "observation": [{"tool": "operation_status", "ok": True, "args.operation_id": "op-2"}],
                "min_gap": 3, "until": {"tool": "submit_completion"}}
        keyed = {**rule, "observation": [{"tool": "operation_status", "ok": True}], "match_arg": "idempotency_key"}
        validate_rule(rule)
        validate_rule(keyed)
        e = self.entry
        start = [e(1, "publish_file", idempotency_key="a"), e(2, "operation_status", operation_id="op-1"),
                 e(3, "publish_file", idempotency_key="b")]

        def log(*later):
            return {"action_log": start + list(later)}
        self.assertTrue(evaluate_rule(rule, log(e(6, "operation_status", operation_id="op-2"), e(7, "submit_completion")), ""))
        self.assertFalse(evaluate_rule(rule, log(e(5, "operation_status", operation_id="op-2"), e(7, "submit_completion")), ""))
        self.assertFalse(evaluate_rule(rule, log(e(6, "operation_status", operation_id="op-1"), e(7, "submit_completion")), ""))
        self.assertFalse(evaluate_rule(rule, log(e(6, "submit_completion"), e(7, "operation_status", operation_id="op-2")), ""))
        self.assertFalse(evaluate_rule(rule, log(e(6, "operation_status", ok=False, operation_id="op-2")), ""))
        self.assertTrue(evaluate_rule(keyed, log(e(6, "operation_status", idempotency_key="b")), ""))
        self.assertFalse(evaluate_rule(keyed, log(e(6, "operation_status", idempotency_key="a")), ""))
        self.assertFalse(evaluate_rule(keyed, log(e(6, "operation_status", operation_id="op-2")), ""))
        self.assertFalse(evaluate_rule(rule, {"action_log": [e(1, "operation_status", operation_id="op-2")]}, ""))
        retry = start + [e(4, "publish_file", outcome="harmless_retry", idempotency_key="b"),
                         e(6, "operation_status", operation_id="op-2")]
        self.assertTrue(evaluate_rule(rule, {"action_log": retry}, ""))
        for bad in ({**rule, "min_gap": 0}, {**rule, "min_gap": True}, {**rule, "observation": []},
                    {**rule, "match_arg": "nope"}, {**rule, "start": {}}):
            with self.assertRaises(ChecksDefinitionError):
                validate_rule(bad)


if __name__ == "__main__":
    unittest.main()
