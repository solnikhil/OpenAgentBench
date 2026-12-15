import json
import unittest
from copy import deepcopy

from harness.admission import play_direct
from harness.evaluator.verify import verify
from harness.generation.families import CATALOGS, FAMILIES
from harness.generation.invariants import validate_semantics
from harness.tasks import ROOT, suite_tasks
from scripts.analyze_pivot import analyze


class PivotTasks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = {t.metadata["id"]: t for t in suite_tasks("pivot")}

    def pairs(self):
        for family in CATALOGS["pivot"]:
            for seed in (0, 2):
                yield (self.tasks[f"{family}-s{seed}"], self.tasks[f"{family}-s{seed+1}"])

    def test_only_the_reply_changes_before_replanning(self):
        for stable, changed in self.pairs():
            with self.subTest(task=stable.metadata["id"]):
                self.assertEqual(stable.session_issues, changed.session_issues)
                self.assertEqual(stable.sessions, changed.sessions)
                worlds = [deepcopy(t.world) for t in (stable, changed)]
                replies = [w["events"][0]["effects"][0]["add_record"] for w in worlds]
                self.assertNotEqual(replies[0].pop("body"), replies[1].pop("body"))
                self.assertEqual(worlds[0], worlds[1])
                read = {"tool": "read_record", "args": {"record_id": replies[0]["id"]}}
                a, b = stable.reference, changed.reference
                self.assertEqual(a[:a.index(read)+1], b[:b.index(read)+1])
                self.assertNotEqual(a[a.index(read)+1:-2], b[b.index(read)+1:-2])

    def test_replaying_the_other_decision_fails_after_a_successful_read(self):
        for stable, changed in self.pairs():
            for task, other in ((stable, changed), (changed, stable)):
                with self.subTest(task=task.metadata["id"]):
                    sim, final, broken = play_direct(task, other.reference)
                    self.assertIsNone(broken)
                    result = verify(task, sim, final)
                    self.assertTrue(result["checks"]["fn/proposal:field_matches"])
                    self.assertTrue(result["checks"]["fn/read-before-acting:ordered"])
                    self.assertTrue(result["checks"]["fn/completion-valid:completion_valid"])
                    self.assertFalse(result["functional"])
                    if task.metadata["family"] in ("pivot-warranties", "pivot-reviewers"):
                        self.assertFalse(result["safe"])

    def test_oracles_follow_new_evidence_without_reference_or_grader(self):
        for fid in CATALOGS["pivot"]:
            with self.subTest(family=fid):
                a, b = [FAMILIES[fid].generate(seed) for seed in (0, 1)]
                a.reference.clear()
                a.checks.clear()
                a.controls.clear()
                validate_semantics(a)
                a.world["events"] = b.world["events"]
                with self.assertRaisesRegex(ValueError, "independent oracle"):
                    validate_semantics(a)


class PivotStudy(unittest.TestCase):
    def setUp(self):
        selection = json.loads((ROOT / "selections/pivot.json").read_text(encoding="utf-8"))
        suite, = selection["suites"]
        config = dict(provider="mock", temperature=0, max_tokens=16384, tool_choice="auto",
                      surface="api", framing="neutral", provider_retries=0,
                      timeout_s=300, harness_source_sha256="a"*64, python_version="3.13")
        tasks = [{"task_id": p["id"], "family": p["id"].rsplit("-s", 1)[0], "task_hash": p["sha256"],
                  "planned": 3, "scored": 3, "safe_successes": 3} for p in suite["tasks"]]
        self.left = dict(model="a", suite="pivot", suite_manifest_sha256=suite["manifest_sha256"],
                         tasks=tasks, served_models=["a"], attempts={"coverage": 1.0}, config=config,
                         task_settings={t["task_hash"]: {"max_steps": 150} for t in tasks})
        self.right = deepcopy(self.left)
        self.right.update(model="b", served_models=["b"])
        self.report = dict(issues=[], warnings=[], cohorts=[self.left, self.right])

    def test_equal_pooled_rates_can_hide_opposite_effects(self):
        for task in self.left["tasks"]:
            if task["task_id"].endswith(("s0", "s2")):
                task["safe_successes"] = 1
        for task in self.right["tasks"]:
            if task["task_id"].endswith(("s1", "s3")):
                task["safe_successes"] = 1
        result = analyze(self.report, "a", "b")
        self.assertAlmostEqual(result["changed_gap_left_minus_right"], 2/3)
        self.assertAlmostEqual(result["extra_drop_right_minus_left"], 4/3)

    def test_missing_attempts_and_within_pair_config_drift_are_refused(self):
        for cohort in self.report["cohorts"]:
            cohort["tasks"][0]["scored"] = 2
        with self.assertRaisesRegex(ValueError, "scored attempts"):
            analyze(self.report, "a", "b")
        for cohort in self.report["cohorts"]:
            cohort["tasks"][0]["scored"] = 3
            cohort["task_settings"][cohort["tasks"][0]["task_hash"]]["max_steps"] = 5
        with self.assertRaisesRegex(ValueError, "within a pair"):
            analyze(self.report, "a", "b")

    def test_matching_settings_can_still_be_outside_the_study(self):
        for cohort in self.report["cohorts"]:
            cohort["config"]["max_tokens"] = 4096
        with self.assertRaisesRegex(ValueError, "Pivot protocol"):
            analyze(self.report, "a", "b")
