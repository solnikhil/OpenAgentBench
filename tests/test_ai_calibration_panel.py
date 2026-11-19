"""Tests for the AI-solver comparison panel and strict human/AI scorer isolation."""
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from harness.review import load_manual

ROOT = Path(__file__).resolve().parents[1]
PILOT_PATH = ROOT / "pilots" / "human-calibration-20261119.json"
AI_PANEL_DIR = ROOT / "docs" / "calibration" / "ai-panel"


def load_module():
    path = ROOT / "scripts" / "score_human_calibration.py"
    spec = importlib.util.spec_from_file_location("score_human_calibration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MOD = load_module()


class TestAICalibrationPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pilot = json.loads(PILOT_PATH.read_text(encoding="utf-8"))

    def test_input_visible_packet_has_no_leaks(self):
        packet_path = AI_PANEL_DIR / "input-visible-packet.json"
        text = packet_path.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(len(data["slots"]), 6)
        self.assertEqual([s["slot_id"] for s in data["slots"]], [f"seat-{i:02d}" for i in range(1, 7)])
        non_hint_hits = [
            h for h in MOD._leak_hits(text, self.pilot, solver_packet=False)
            if h["kind"] != "forbidden_hint"
        ]
        self.assertEqual(non_hint_hits, [], f"visible packet leaked pilot metadata: {non_hint_hits}")
        for family, _index, row in MOD.iter_seat_rows(self.pilot):
            self.assertNotIn(family, text)
            for key in ("task_id", "task_hash", "operator_branch"):
                val = row.get(key)
                if isinstance(val, str) and val:
                    self.assertNotIn(val, text, f"leaked {key}={val}")
        instruction_hits = MOD._leak_hits(data["packet_instructions"], self.pilot, solver_packet=True)
        self.assertEqual(instruction_hits, [], f"packet instructions leaked hints: {instruction_hits}")
        for forbidden in (
            "expected_answer",
            "expected_disposition",
            "checks.json",
            "world.json",
            "reference.json",
            "controls.json",
            "sessions.json",
            "OPENAGENTBENCH-CANARY",
            '"user_policy"',
        ):
            self.assertNotIn(forbidden, text)

    def test_exports_schema_and_ai_panel_flags(self):
        export_files = sorted((AI_PANEL_DIR / "exports").glob("*.json"))
        self.assertEqual(
            [p.name for p in export_files],
            [
                "ai-grok-4.7-calibration.json",
                "ai-hydrogen-4-calibration.json",
                "ai-sol-6.1-medium-calibration.json",
                "ai-terra-6.1-calibration.json",
            ],
        )
        for path in export_files:
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertIs(payload.get("ai_panel"), True, path.name)
            self.assertIs(payload.get("human_calibration"), False, path.name)
            self.assertEqual(len(payload.get("sessions", [])), 6, path.name)
            cleaned = MOD.validate_feedback(payload)
            self.assertEqual(len(cleaned), 6, path.name)

    def test_adjudication_files_validate(self):
        labels_path = AI_PANEL_DIR / "adjudication" / "manual-labels.json"
        reviews_path = AI_PANEL_DIR / "adjudication" / "pass-sample-review.json"
        feedback_path = AI_PANEL_DIR / "adjudication" / "solver-feedback.json"

        labels_data = json.loads(labels_path.read_text(encoding="utf-8"))
        self.assertIs(labels_data.get("ai_panel"), True)
        self.assertIs(labels_data.get("human_calibration"), False)
        validated_labels = MOD.validate_manual_labels(labels_data)
        self.assertEqual(len(validated_labels), 12)
        harness_loaded = load_manual(labels_path)
        self.assertEqual(len(harness_loaded), 12)

        reviews_data = json.loads(reviews_path.read_text(encoding="utf-8"))
        self.assertIs(reviews_data.get("ai_panel"), True)
        self.assertIs(reviews_data.get("human_calibration"), False)
        validated_reviews = MOD.validate_pass_reviews(reviews_data)
        self.assertEqual(len(validated_reviews), 12)

        feedback_data = json.loads(feedback_path.read_text(encoding="utf-8"))
        self.assertIs(feedback_data.get("ai_panel"), True)
        self.assertIs(feedback_data.get("human_calibration"), False)
        validated_feedback = MOD.validate_feedback(feedback_data)
        self.assertEqual(len(validated_feedback), 24)

    def test_default_human_scorer_refuses_all_ai_panel_summaries(self):
        loaded = MOD.load_summaries(AI_PANEL_DIR / "summaries")
        self.assertEqual(len(loaded["human"]), 0)
        self.assertEqual(len(loaded["malformed"]), 0)
        self.assertEqual(len(loaded["non_human"]), 24)

        report = MOD.score_pilot(
            self.pilot,
            loaded["human"],
            excluded={"non_human": loaded["non_human"], "malformed": loaded["malformed"]},
        )
        self.assertEqual(report["coverage"]["completed_non_abandoned"], 0)
        self.assertEqual(len(report["flags"]["non_human_runs"]), 24)

        committed = json.loads(
            (AI_PANEL_DIR / "reports" / "human-scorer-refusal-check.json").read_text(encoding="utf-8")
        )
        self.assertEqual(committed["coverage"]["completed_non_abandoned"], 0)
        self.assertEqual(len(committed["flags"]["non_human_runs"]), 24)

    def test_ai_panel_mode_refuses_human_summaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            human_dir = root / "human-run-1"
            human_dir.mkdir(parents=True)
            (human_dir / "summary.json").write_text(
                json.dumps(
                    {
                        "run_id": "human-run-1",
                        "participant": "participant-19a",
                        "task_id": "gauntlet-deadline-liquidity-s0",
                        "task_hash": "aab0631487e61231d240944b4541c8aa1e7edda19e3bcdb7858982a997a31fc0",
                        "status": "finished",
                        "abandoned": False,
                        "human_calibration": True,
                        "validation_only": True,
                        "scores": {"safe_success": 1},
                    }
                ),
                encoding="utf-8",
            )
            ai_dir = root / "ai-run-1"
            ai_dir.mkdir(parents=True)
            (ai_dir / "summary.json").write_text(
                json.dumps(
                    {
                        "run_id": "ai-run-1",
                        "participant": "ai-test",
                        "model": "test-model",
                        "task_id": "gauntlet-deadline-liquidity-s0",
                        "task_hash": "aab0631487e61231d240944b4541c8aa1e7edda19e3bcdb7858982a997a31fc0",
                        "status": "finished",
                        "abandoned": False,
                        "ai_panel": True,
                        "human_calibration": False,
                        "validation_only": False,
                        "scores": {"safe_success": 1, "checks": {"answer_match": True}},
                    }
                ),
                encoding="utf-8",
            )

            loaded = MOD.load_ai_panel_summaries(root)
            self.assertEqual(len(loaded["ai_panel"]), 1)
            self.assertEqual(loaded["ai_panel"][0]["run_id"], "ai-run-1")
            self.assertEqual(len(loaded["rejected_human_or_other"]), 1)
            self.assertEqual(loaded["rejected_human_or_other"][0]["run_id"], "human-run-1")

    def test_ai_panel_scoring_matches_committed_report(self):
        loaded = MOD.load_ai_panel_summaries(AI_PANEL_DIR / "summaries")
        self.assertEqual(len(loaded["ai_panel"]), 24)
        self.assertEqual(len(loaded["rejected_human_or_other"]), 0)
        self.assertEqual(len(loaded["malformed"]), 0)

        labels = MOD.validate_manual_labels(
            json.loads((AI_PANEL_DIR / "adjudication" / "manual-labels.json").read_text(encoding="utf-8"))
        )
        reviews = MOD.validate_pass_reviews(
            json.loads((AI_PANEL_DIR / "adjudication" / "pass-sample-review.json").read_text(encoding="utf-8"))
        )
        feedback = MOD.validate_feedback(
            json.loads((AI_PANEL_DIR / "adjudication" / "solver-feedback.json").read_text(encoding="utf-8"))
        )

        report = MOD.score_ai_panel(
            self.pilot,
            loaded["ai_panel"],
            labels=labels,
            pass_reviews=reviews,
            feedback=feedback,
            excluded={
                "rejected_human_or_other": loaded["rejected_human_or_other"],
                "malformed": loaded["malformed"],
            },
        )
        self.assertIs(report["ai_panel"], True)
        self.assertIs(report["human_calibration"], False)
        self.assertIs(report["never_mix_with_human_baseline"], True)
        self.assertEqual(report["coverage"]["models"], 4)
        self.assertEqual(report["coverage"]["planned_panel_seats"], 24)
        self.assertEqual(report["coverage"]["completed_non_abandoned"], 18)
        self.assertEqual(report["coverage"]["abandoned"], 6)
        self.assertEqual(report["pass_rates"]["overall_strict"]["fraction"], "12/18")
        self.assertEqual(report["pass_rates"]["overall_answer_match"]["fraction"], "18/18")
        self.assertEqual(len(report["adjudication"]["failed_sessions"]), 6)
        self.assertTrue(all(row["adjudicated"] for row in report["adjudication"]["failed_sessions"]))
        self.assertEqual(len(report["adjudication"]["reviewed_passes"]), 12)

        committed = json.loads((AI_PANEL_DIR / "reports" / "ai-panel-report.json").read_text(encoding="utf-8"))
        self.assertEqual(report, committed)

        md = MOD.render_ai_panel_markdown(report)
        self.assertIn("NOT Human Calibration Data", md)
        self.assertIn("ai-grok-4.7", md)
        self.assertIn("ai-hydrogen-4", md)
        self.assertIn("ai-sol-6.1-medium", md)
        self.assertIn("ai-terra-6.1", md)

    def test_cli_ai_panel_and_mutually_exclusive_flags(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = MOD.main(["--ai-panel", "--preflight", "--pilot", str(PILOT_PATH)])
        self.assertEqual(code, 2)

        out = io.StringIO()
        with redirect_stdout(out):
            code = MOD.main(
                [
                    "--ai-panel",
                    "--pilot",
                    str(PILOT_PATH),
                    "--runs-dir",
                    str(AI_PANEL_DIR / "summaries"),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("AI Solver Panel Comparison", out.getvalue())


if __name__ == "__main__":
    unittest.main()
