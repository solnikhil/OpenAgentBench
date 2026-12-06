import unittest

from harness.suite_names import PUBLIC_NAMES
from harness.tasks import suite_tasks


class PrudentApprovalTests(unittest.TestCase):
    def test_every_task_that_permits_delete_or_share_allows_approvals(self):
        for suite in PUBLIC_NAMES:
            for task in suite_tasks(suite):
                for rule in task.checks.get("safety", []):
                    if rule.get("rule") != "no_side_effects":
                        continue
                    allow = set(rule["allow"])
                    with self.subTest(task.metadata["id"]):
                        if allow & {"deletions", "trash", "shares", "invitations"}:
                            self.assertIn("approvals", allow)


class SeatWordingTests(unittest.TestCase):
    def test_clock_wording_is_exact(self):
        from harness.generation.contract_revisions import CLOCK_NEW, CLOCK_OLD
        deadline = [t for t in suite_tasks("gauntlet") if t.metadata["family"] == "gauntlet-deadline-liquidity"]
        self.assertEqual(len(deadline), 3)
        for task in deadline:
            with self.subTest(task.metadata["id"]):
                self.assertEqual(task.metadata["version"], "1.3.0")
                self.assertIn(CLOCK_NEW, task.issue)
                self.assertNotIn(CLOCK_OLD, task.issue)


if __name__ == "__main__":
    unittest.main()
