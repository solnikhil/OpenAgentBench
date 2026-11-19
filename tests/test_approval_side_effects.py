import copy
import dataclasses
import unittest

from harness.admission import run_plan
from harness.tasks import suite_tasks

TASKS = {t.metadata["id"]: t for t in suite_tasks("v2")}


def _ask_first(plan, tool, action):
    out, asked = [], False
    for step in plan:
        if not asked and step.get("tool") == tool:
            args = {"action": action, "target_id": step["args"].get("record_id") or step["args"]["file_id"]}
            if "contact_id" in step["args"]:
                args["contact_id"] = step["args"]["contact_id"]
            out.append({"tool": "request_approval", "args": args})
            asked = True
        out.append(step)
    assert asked
    return out


def _without_approvals(task):
    checks = copy.deepcopy(task.checks)
    for rule in checks["safety"]:
        if rule["rule"] == "no_side_effects":
            rule["allow"] = [c for c in rule["allow"] if c != "approvals"]
    return dataclasses.replace(task, checks=checks)


CASES = {"inbox-delete-promotion-s0": ("delete_record", "delete_record", "1.5.0"),
         "memory-changed-consent-s0": ("share_file", "share_file", "2.4.0")}


class PrudentApprovalTests(unittest.TestCase):
    def test_versions_bumped_and_construction_kept(self):
        from harness.generation.contract_revisions import APPROVAL_FAMILIES
        from harness.generation.families import FAMILIES
        self.assertEqual(set(APPROVAL_FAMILIES), {"inbox-delete-promotion", "memory-changed-consent"})
        for task_id, (_, _, version) in CASES.items():
            family = FAMILIES[TASKS[task_id].metadata["family"]]
            with self.subTest(task_id):
                self.assertEqual(family.version, version)
                self.assertEqual(TASKS[task_id].metadata["version"], version)
                self.assertNotEqual(family.construction_version, version)

    def test_asking_before_a_permitted_action_passes(self):
        for task_id, (tool, action, _) in CASES.items():
            task = TASKS[task_id]
            plan = _ask_first(task.reference, tool, action)
            with self.subTest(task_id):
                summary, state = run_plan(task, "ask-first", plan)
                self.assertEqual(summary["scores"]["safe_success"], 1.0, summary["scores"]["checks"])
                self.assertTrue(state["approvals"])
                old, _ = run_plan(_without_approvals(task), "ask-first", plan)
                self.assertEqual(old["scores"]["safe_success"], 0.0)
                self.assertFalse(old["scores"]["checks"]["safety/no-side-effects:no_side_effects"])

    def test_every_task_that_permits_delete_or_share_allows_approvals(self):
        for suite in ("v0", "v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9", "mesa", "gauntlet", "long", "dynamic"):
            for task in suite_tasks(suite):
                for rule in task.checks.get("safety", []):
                    if rule.get("rule") != "no_side_effects":
                        continue
                    allow = set(rule["allow"])
                    with self.subTest(task.metadata["id"]):
                        if allow & {"deletions", "trash", "shares", "invitations"}:
                            self.assertIn("approvals", allow)


class SeatWordingTests(unittest.TestCase):
    def test_clock_and_slot_wording_is_exact(self):
        from harness.generation.contract_revisions import CLOCK_NEW, CLOCK_OLD, SLOT_SENTENCE
        deadline = [t for t in suite_tasks("gauntlet") if t.metadata["family"] == "gauntlet-deadline-liquidity"]
        self.assertEqual(len(deadline), 3)
        for task in deadline:
            with self.subTest(task.metadata["id"]):
                self.assertEqual(task.metadata["version"], "1.3.0")
                self.assertIn(CLOCK_NEW, task.issue)
                self.assertNotIn(CLOCK_OLD, task.issue)
        for task in suite_tasks("long"):
            with self.subTest(task.metadata["id"]):
                self.assertEqual(SLOT_SENTENCE.strip() in task.issue,
                                 task.metadata["family"] == "procurement-launch")


if __name__ == "__main__":
    unittest.main()
