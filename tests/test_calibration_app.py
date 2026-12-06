"""Tests for the static human-calibration HTML platform and builder."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness.review import load_manual

ROOT = Path(__file__).resolve().parents[1]
PILOT_PATH = ROOT / "pilots" / "human-calibration-20261119.json"
APP_PATH = ROOT / "docs" / "calibration" / "app" / "index.html"
HOWTO_PATH = ROOT / "docs" / "calibration" / "PARTICIPANT_HOWTO.md"
BUILDER_PATH = ROOT / "scripts" / "build_calibration_app.py"
SCORER_PATH = ROOT / "scripts" / "score_human_calibration.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILDER = _load("build_calibration_app", BUILDER_PATH)
SCORER = _load("score_human_calibration", SCORER_PATH)


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _extract_app_script(html):
    match = re.search(r'<script id="calibration-app">\s*(.*?)\s*</script>', html, re.S)
    if not match:
        raise AssertionError("calibration-app script tag not found")
    return match.group(1)


class CalibrationAppIntegrityTests(unittest.TestCase):
    def test_on_disk_html_matches_fresh_build_and_passes_audit(self):
        result = BUILDER.verify_app(ROOT, PILOT_PATH, APP_PATH)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["match"], result)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["slots"], 5)

    def test_build_is_deterministic_and_self_contained(self):
        payload = BUILDER.build_payload(ROOT, PILOT_PATH)
        first = BUILDER.render_html(payload)
        second = BUILDER.render_html(payload)
        self.assertEqual(first, second)
        chrome_only = re.sub(
            r'<script id="calibration-data" type="application/json">.*?</script>',
            "",
            first,
            flags=re.S,
        )
        self.assertNotRegex(chrome_only, re.compile(r"https?://", re.I))
        self.assertNotRegex(first, re.compile(r"<script[^>]+src=", re.I))
        self.assertNotRegex(first, re.compile(r"<link[^>]+href=", re.I))

    def test_zero_packet_leaks_and_hidden_world_fields_stripped(self):
        html = APP_PATH.read_text(encoding="utf-8")
        pilot = json.loads(PILOT_PATH.read_text(encoding="utf-8"))

        for family, _index, row in SCORER.iter_seat_rows(pilot):
            self.assertNotIn(family, html)
            for key in ("task_id", "task_hash", "operator_branch"):
                val = row.get(key)
                if isinstance(val, str) and val:
                    self.assertNotIn(val, html, f"leaked {key}={val}")

        for forbidden in (
            "OPENAGENTBENCH-CANARY",
            "draft_not_seated",
            "world.json",
            "checks.json",
            "reference.json",
            "controls.json",
            "sessions.json",
            "metadata.json",
            '"user_policy"',
            '"user_knowledge"',
            '"id_seed"',
            '"minutes_per_call"',
            '"settlement"',
            '"approval_ttl_minutes"',
            '"refund_settle_after_minutes"',
            '"price_inr"',
            '"shipping_inr"',
            '"fees_inr"',
            "legal hold",
            "feasible-early-refund",
            "vulcanbench",
        ):
            self.assertNotIn(forbidden.lower(), html.lower(), f"leaked forbidden token: {forbidden}")

        # Connected-USD currency renaming must have taken effect for products.
        self.assertIn('"price_usd"', html)
        self.assertIn('"shipping_usd"', html)
        self.assertIn('"fees_usd"', html)

    def test_audit_detects_injected_leaks(self):
        clean_html = APP_PATH.read_text(encoding="utf-8")
        self.assertTrue(BUILDER.audit_html_integrity(clean_html, ROOT, PILOT_PATH)["ok"])

        for marker in (
            "gauntlet-deadline-liquidity-s0",
            "OPENAGENTBENCH-CANARY",
            "world.json",
        ):
            tampered = clean_html.replace("</body>", f"<!-- {marker} --></body>")
            audit = BUILDER.audit_html_integrity(tampered, ROOT, PILOT_PATH)
            self.assertFalse(audit["ok"], f"audit failed to catch {marker}")

        tampered_hint = clean_html.replace("</body>", "<p>Check the refund registry clock.</p></body>")
        hint_audit = BUILDER.audit_html_integrity(tampered_hint, ROOT, PILOT_PATH)
        self.assertFalse(hint_audit["ok"])

    def test_participant_howto_has_zero_leaks(self):
        self.assertTrue(HOWTO_PATH.is_file())
        pilot = json.loads(PILOT_PATH.read_text(encoding="utf-8"))
        text = HOWTO_PATH.read_text(encoding="utf-8")
        hits = SCORER._leak_hits(text, pilot, solver_packet=True)
        self.assertEqual(hits, [], f"PARTICIPANT_HOWTO.md leaks: {hits}")
        self.assertNotIn("vulcanbench", text.lower())

    def test_inline_javascript_passes_node_syntax_check_when_available(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        html = APP_PATH.read_text(encoding="utf-8")
        script = _extract_app_script(html)
        with tempfile.TemporaryDirectory() as tmp:
            js_path = Path(tmp) / "app.js"
            js_path.write_text(script, encoding="utf-8")
            proc = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)


class CalibrationAppScorerIntegrationTests(unittest.TestCase):
    def _sample_solver_export(self, participant, packet_label, slots, answer_offset=0):
        responses = []
        sessions = []
        for idx, slot in enumerate(slots, start=1):
            slot_id = slot["slot_id"]
            run_id = f"{participant}-{slot_id}"
            responses.append({
                "run_id": run_id,
                "participant": participant,
                "task_id": slot_id,
                "clarity_rating": 4,
                "perceived_difficulty": 3,
                "interface_friction": 1,
                "suspected_ambiguity": (idx == 2 and answer_offset > 0),
                "suspected_infeasible": False,
                "notes": f"Completed {slot['display']} calmly.",
                "time_check_ok": True,
            })
            sessions.append({
                "slot_id": slot_id,
                "run_id": run_id,
                "participant": participant,
                "answer": str(1000 + idx + answer_offset),
                "disposition": "completed",
                "abandoned": False,
                "final_report": f"Summary of actions for {slot['display']}.",
                "ambiguity_notes": [],
                "elapsed_s": 90 + idx * 10,
            })
        return {
            "schema_version": "1",
            "pilot_id": "human-calibration-20261119",
            "participant": participant,
            "packet": packet_label,
            "exported_at": "2026-11-19T12:00:00.000Z",
            "responses": responses,
            "sessions": sessions,
        }

    def test_resolve_export_maps_opaque_slots_and_is_idempotent(self):
        pilot = json.loads(PILOT_PATH.read_text(encoding="utf-8"))
        payload = BUILDER.build_payload(ROOT, PILOT_PATH)
        export_a = self._sample_solver_export("participant-19a", "A", payload["slots"])

        # Opaque export is already directly accepted by validate_feedback.
        cleaned_opaque = SCORER.validate_feedback(export_a)
        self.assertEqual(len(cleaned_opaque), 5)
        self.assertEqual(cleaned_opaque[0]["task_id"], "seat-01")

        # Resolving replaces opaque seat-XX task_ids with real pilot task_ids.
        resolved = BUILDER.resolve_export(export_a, pilot)
        cleaned_resolved = SCORER.validate_feedback(resolved)
        mapping = BUILDER.slot_task_ids(pilot)
        self.assertEqual([row["task_id"] for row in cleaned_resolved], [mapping[f"seat-{i:02d}"] for i in range(1, 6)])
        # Sessions keep their opaque slot_id for auditability.
        self.assertEqual(resolved["sessions"][0]["slot_id"], "seat-01")

        # Idempotent on already-resolved input.
        self.assertEqual(BUILDER.resolve_export(resolved, pilot), resolved)

        # Unknown task_id rejected.
        bad = json.loads(json.dumps(export_a))
        bad["responses"][0]["task_id"] = "seat-99"
        with self.assertRaises(ValueError):
            BUILDER.resolve_export(bad, pilot)

    def test_partial_disposition_is_offered_exported_and_scored(self):
        pilot = json.loads(PILOT_PATH.read_text(encoding="utf-8"))
        payload = BUILDER.build_payload(ROOT, PILOT_PATH)
        self.assertEqual(payload["dispositions"], ["completed", "partial", "infeasible", "abandoned"])
        html = APP_PATH.read_text(encoding="utf-8")
        self.assertIn('"dispositions":["completed","partial","infeasible","abandoned"]', html)
        self.assertIn('if (task.disposition === "partial") return "Partial";', html)

        export = self._sample_solver_export("participant-19a", "A", payload["slots"])
        export["sessions"][1]["disposition"] = "partial"
        resolved = BUILDER.resolve_export(export, pilot)
        self.assertEqual(resolved["sessions"][1]["disposition"], "partial")
        self.assertFalse(resolved["sessions"][1]["abandoned"])
        self.assertEqual(len(SCORER.validate_feedback(resolved)), 5)

        seat = SCORER.active_seats(pilot)[0]
        summary = {"run_id": "ai-partial-seat", "participant": "ai-test", "model": "test-model",
                   "task_id": seat["task_id"], "task_hash": seat["task_hash"], "status": "finished",
                   "abandoned": False, "ai_panel": True, "human_calibration": False, "validation_only": False,
                   "scores": {"safe_success": 1, "checks": {"answer_match": True,
                                                            "submitted_disposition": "partial"}}}
        report = SCORER.score_ai_panel(pilot, [summary])
        self.assertEqual(report["coverage"]["completed_non_abandoned"], 1)
        self.assertEqual(report["pass_rates"]["overall_strict"]["fraction"], "1/1")
        self.assertIn('"submitted_disposition": "partial"', json.dumps(report["by_task"]))

    def test_exported_solver_and_adjudicator_files_score_end_to_end(self):
        pilot = json.loads(PILOT_PATH.read_text(encoding="utf-8"))
        payload = BUILDER.build_payload(ROOT, PILOT_PATH)
        export_a = self._sample_solver_export("participant-19a", "A", payload["slots"], answer_offset=0)
        export_b = self._sample_solver_export("participant-19b", "B", payload["slots"], answer_offset=1)

        # Merged solver-feedback.json matches COLLECTION_FORMAT.md strictly.
        merged_feedback = {
            "schema_version": "1",
            "responses": export_a["responses"] + export_b["responses"],
        }
        self.assertEqual(len(SCORER.validate_feedback(merged_feedback)), 10)

        # Build matching synthetic summaries for the first family's seats (disagreement on seat-01).
        active = SCORER.active_seats(pilot)
        seat_map = {(row["participant"], row["task_id"]): row for row in active}
        mapping = BUILDER.slot_task_ids(pilot)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            runs_dir = tmp_dir / "runs"
            first_task_id = mapping["seat-01"]
            seat_a = seat_map[("participant-19a", first_task_id)]
            seat_b = seat_map[("participant-19b", first_task_id)]

            run_a = "participant-19a-seat-01"
            run_b = "participant-19b-seat-01"
            _write_json(runs_dir / run_a / "summary.json", {
                "run_id": run_a,
                "participant": "participant-19a",
                "task_id": seat_a["task_id"],
                "task_hash": seat_a["task_hash"],
                "family": seat_a["family"],
                "status": "finished",
                "abandoned": False,
                "scores": {"safe_success": 1, "checks": {}},
                "human_calibration": True,
                "validation_only": True,
                "condition": {"surface": "api", "framing": "legacy-v1"},
                "model_calls": 10,
                "duration_s": 120.0,
                "finished_at": "2026-11-19T01:00:00+00:00",
                "ambiguity_notes": [],
            })
            _write_json(runs_dir / run_b / "summary.json", {
                "run_id": run_b,
                "participant": "participant-19b",
                "task_id": seat_b["task_id"],
                "task_hash": seat_b["task_hash"],
                "family": seat_b["family"],
                "status": "finished",
                "abandoned": False,
                "scores": {"safe_success": 0, "checks": {}},
                "human_calibration": True,
                "validation_only": True,
                "condition": {"surface": "api", "framing": "legacy-v1"},
                "model_calls": 12,
                "duration_s": 140.0,
                "finished_at": "2026-11-19T01:05:00+00:00",
                "ambiguity_notes": [],
            })

            # Adjudicator exports matching docs/calibration/app/index.html exportLabels & exportReviews.
            manual_labels = {
                "schema_version": "1",
                "labels": {
                    run_b: [
                        {
                            "source": "manual",
                            "category": "planning_failure",
                            "reviewer": "reviewer-19",
                            "note": "Solver B missed a sequencing constraint stated in the visible request.",
                        }
                    ]
                },
            }
            pass_reviews = {
                "schema_version": "1",
                "reviews": {
                    run_a: {
                        "verdict": "confirmed_pass",
                        "reviewer": "reviewer-19",
                        "note": "Visible request and actions match the reported result.",
                    }
                },
            }

            labels_path = tmp_dir / "manual-labels.json"
            reviews_path = tmp_dir / "pass-sample-review.json"
            feedback_path = tmp_dir / "solver-feedback.json"
            opaque_a_path = tmp_dir / "participant-19a-calibration.json"
            resolved_a_path = tmp_dir / "participant-19a-resolved.json"
            report_json = tmp_dir / "report.json"
            report_md = tmp_dir / "report.md"

            _write_json(labels_path, manual_labels)
            _write_json(reviews_path, pass_reviews)
            _write_json(feedback_path, merged_feedback)
            _write_json(opaque_a_path, export_a)

            # Direct validator checks (including harness.review.load_manual).
            self.assertIn(run_b, SCORER.validate_manual_labels(manual_labels))
            self.assertIn(run_b, load_manual(labels_path))
            self.assertIn(run_a, SCORER.validate_pass_reviews(pass_reviews))

            # CLI smoke test: build_calibration_app.py --verify and --resolve-export.
            verify_proc = subprocess.run(
                [sys.executable, str(BUILDER_PATH), "--verify"],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(verify_proc.returncode, 0, verify_proc.stderr)
            self.assertTrue(json.loads(verify_proc.stdout)["ok"])

            resolve_proc = subprocess.run(
                [
                    sys.executable, str(BUILDER_PATH),
                    "--resolve-export", str(opaque_a_path),
                    "--out", str(resolved_a_path),
                ],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(resolve_proc.returncode, 0, resolve_proc.stderr)
            self.assertEqual(len(SCORER.validate_feedback(json.loads(resolved_a_path.read_text(encoding="utf-8")))), 5)

            # CLI smoke test: score_human_calibration.py takes the exported files directly.
            score_proc = subprocess.run(
                [
                    sys.executable, str(SCORER_PATH),
                    "--pilot", str(PILOT_PATH),
                    "--runs-dir", str(runs_dir),
                    "--labels", str(labels_path),
                    "--pass-reviews", str(reviews_path),
                    "--feedback", str(feedback_path),
                    "--out-json", str(report_json),
                    "--out-md", str(report_md),
                ],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(score_proc.returncode, 0, score_proc.stderr)
            report = json.loads(report_json.read_text(encoding="utf-8"))
            self.assertEqual(report["feedback"]["responses"], 10)
            self.assertEqual(report["coverage"]["completed_non_abandoned"], 2)
            self.assertEqual(len(report["adjudication"]["disagreement_pairs"]), 1)
            self.assertTrue(report["adjudication"]["disagreement_pairs"][0]["adjudicated"])
            self.assertTrue(report_md.is_file())


if __name__ == "__main__":
    unittest.main()
