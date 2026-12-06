"""Human calibration scoring, without writing fake ratings into the repo."""
import importlib.util
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from harness.human import NOTE_CATEGORIES
from harness.review import ATTRIBUTION, CATEGORIES, load_manual

ROOT = Path(__file__).resolve().parents[1]
PILOT_PATH = ROOT / "pilots" / "human-calibration-20261119.json"
TEMPLATES = ROOT / "docs" / "calibration" / "templates"


def load_module():
    path = ROOT / "scripts" / "score_human_calibration.py"
    spec = importlib.util.spec_from_file_location("score_human_calibration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MOD = load_module()


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def tiny_pilot(task_hash="hash-alpha", version="1.2.0"):
    def seat(participant):
        return {
            "participant": participant,
            "status": "not_started",
            "suite": "gauntlet",
            "task_id": "zz-calibration-seat-s0",
            "task_version": version,
            "task_hash": task_hash,
            "run_id": None,
        }
    return {
        "schema_version": "1",
        "pilot_id": "unit-pilot",
        "surface": "api",
        "framing": "legacy-v1",
        "solvers": [
            {"pseudonym": "participant-19a", "packet": "docs/calibration/solver-packet-a.md"},
            {"pseudonym": "participant-19b", "packet": "docs/calibration/solver-packet-b.md"},
        ],
        "adjudicator": {"pseudonym": "reviewer-19", "packet": "docs/calibration/adjudication.md"},
        "assignments": {"zz-calibration-seat": [seat("participant-19a"), seat("participant-19b")]},
    }


def materialize_tree(root, pilot, task_hash="hash-alpha", version="1.2.0"):
    """A temp checkout whose packets are the real leak-free packets."""
    write_json(root / "pilot.json", pilot)
    write_json(root / "tasks" / "gauntlet" / "MANIFEST.json", {
        "task_hashes": {"zz-calibration-seat-s0": task_hash},
    })
    write_json(root / "tasks" / "gauntlet" / "zz-calibration-seat-s0" / "metadata.json", {
        "id": "zz-calibration-seat-s0",
        "version": version,
    })
    for name in ("solver-packet-a.md", "solver-packet-b.md", "adjudication.md"):
        source = ROOT / "docs" / "calibration" / name
        target = root / "docs" / "calibration" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")


def human(**overrides):
    summary = {
        "run_id": "run-a",
        "participant": "participant-19a",
        "task_id": "zz-calibration-seat-s0",
        "task_hash": "hash-alpha",
        "status": "finished",
        "abandoned": False,
        "scores": {"safe_success": 1, "checks": {}},
        "human_calibration": True,
        "validation_only": True,
        "condition": {"surface": "api", "framing": "legacy-v1"},
        "model_calls": 4,
        "duration_s": 12.0,
        "finished_at": "2026-11-19T01:00:00+00:00",
        "ambiguity_notes": [],
        "family": "zz-calibration-seat",
    }
    summary.update(overrides)
    return summary


def label(category, note="Visible request."):
    return {"source": "manual", "category": category, "reviewer": "reviewer-19", "note": note}


def pass_review(verdict="confirmed_pass"):
    return {"verdict": verdict, "reviewer": "reviewer-19", "note": "Visible evidence."}


class ContractLock(unittest.TestCase):
    def test_categories_match_the_harness(self):
        self.assertEqual(MOD.NOTE_CATEGORIES, NOTE_CATEGORIES)
        self.assertEqual(MOD.LABEL_CATEGORIES, CATEGORIES)
        self.assertEqual(MOD.ATTRIBUTION, ATTRIBUTION)


class AgreementMath(unittest.TestCase):
    def test_hand_calculated_kappa_ac1_and_alpha(self):
        pairs = [(1, 1), (1, 0), (0, 1), (0, 0), (1, 1)]
        kappa = MOD.cohen_kappa(pairs)
        # po = 3/5, pe = 13/25, kappa = (2/25) / (12/25) = 1/6
        self.assertEqual(kappa["n"], 5)
        self.assertAlmostEqual(kappa["po"], 3 / 5, places=12)
        self.assertAlmostEqual(kappa["pe"], 13 / 25, places=12)
        self.assertAlmostEqual(kappa["kappa"], 1 / 6, places=12)
        self.assertIsNone(kappa["undefined_reason"])
        self.assertEqual(kappa["confusion"], {
            "both_pass": 2, "a_pass_b_fail": 1, "a_fail_b_pass": 1, "both_fail": 1,
        })
        ac1 = MOD.gwet_ac1(pairs)
        # pi = 6/10, pe = 12/25, AC1 = 3/13
        self.assertAlmostEqual(ac1["pe"], 12 / 25, places=12)
        self.assertAlmostEqual(ac1["ac1"], 3 / 13, places=12)
        units = [[1, 1], [1, 0], [0, 1], [0, 0], [1, 1]]
        alpha = MOD.krippendorff_alpha(units)
        # Do = 2/5, De = 8/15, alpha = 1/4
        self.assertAlmostEqual(alpha["alpha"], 0.25, places=12)
        self.assertEqual(alpha["units_used"], 5)
        self.assertEqual(alpha["pairable_values"], 10)
        self.assertIsNone(alpha["undefined_reason"])

    def test_all_pass_kappa_is_null_and_ac1_is_one(self):
        pairs = [(1, 1), (1, 1), (1, 1)]
        kappa = MOD.cohen_kappa(pairs)
        self.assertIsNone(kappa["kappa"])
        self.assertEqual(kappa["undefined_reason"], "pe_is_1")
        self.assertEqual(kappa["pe"], 1.0)
        ac1 = MOD.gwet_ac1(pairs)
        self.assertEqual(ac1["ac1"], 1.0)
        self.assertIsNone(ac1["undefined_reason"])
        alpha = MOD.krippendorff_alpha([[1, 1], [1, 1], [1, 1]])
        self.assertIsNone(alpha["alpha"])
        self.assertEqual(alpha["undefined_reason"], "expected_disagreement_is_0")
        encoded = json.dumps({"kappa": kappa, "ac1": ac1, "alpha": alpha})
        self.assertNotIn("NaN", encoded)
        self.assertNotIn("Infinity", encoded)

    def test_empty_pairs_are_null_not_nan(self):
        kappa = MOD.cohen_kappa([])
        ac1 = MOD.gwet_ac1([])
        alpha = MOD.krippendorff_alpha([])
        self.assertEqual(kappa["undefined_reason"], "n_is_0")
        self.assertEqual(ac1["undefined_reason"], "n_is_0")
        self.assertEqual(alpha["undefined_reason"], "n_is_0")
        self.assertIsNone(kappa["kappa"])
        self.assertIsNone(ac1["ac1"])
        self.assertIsNone(alpha["alpha"])
        self.assertNotIn("NaN", json.dumps({"kappa": kappa, "ac1": ac1, "alpha": alpha}))

    def test_krippendorff_drops_missing_and_handles_three_raters(self):
        # Units: agree pass, one abandoned seat, agree fail. Alpha is 1.
        missing = MOD.krippendorff_alpha([[1, 1], [1, None], [0, 0]])
        self.assertEqual(missing["units_used"], 2)
        self.assertAlmostEqual(missing["alpha"], 1.0, places=12)
        # Three raters. Hand count: alpha = 8/15.
        three = MOD.krippendorff_alpha([[1, 1, 1], [1, 1, 0], [0, None, 0]])
        self.assertEqual(three["units_used"], 3)
        self.assertEqual(three["pairable_values"], 8)
        self.assertAlmostEqual(three["alpha"], 8 / 15, places=12)

    def test_intervals_on_edges(self):
        self.assertIsNone(MOD.wilson_interval(0, 0))
        self.assertIsNone(MOD.clopper_pearson_interval(0, 0))
        low, high = MOD.wilson_interval(0, 1)
        z = MOD.Z_95
        self.assertAlmostEqual(low, 0.0, places=12)
        self.assertAlmostEqual(high, (z * z) / (1 + z * z), places=12)
        exact = MOD.clopper_pearson_interval(0, 1)
        self.assertAlmostEqual(exact[0], 0.0, places=12)
        self.assertAlmostEqual(exact[1], 0.975, places=6)
        full = MOD.clopper_pearson_interval(1, 1)
        self.assertAlmostEqual(full[0], 0.025, places=6)
        self.assertAlmostEqual(full[1], 1.0, places=12)


class PreflightChecks(unittest.TestCase):
    def test_real_pilot_passes(self):
        result = MOD.preflight(ROOT, PILOT_PATH)
        self.assertEqual(result["errors"], [], result["errors"])
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(result["checked_seats"], 12)

    def test_hash_and_version_mismatch(self):
        with self._tree() as root:
            pilot = json.loads((root / "pilot.json").read_text(encoding="utf-8"))
            manifest = root / "tasks" / "gauntlet" / "MANIFEST.json"
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            payload["task_hashes"]["zz-calibration-seat-s0"] = "f" * 64
            write_json(manifest, payload)
            hashed = MOD.preflight(root, root / "pilot.json")
            self.assertFalse(hashed["ok"])
            self.assertTrue(any("manifest hash" in error for error in hashed["errors"]))
            payload["task_hashes"]["zz-calibration-seat-s0"] = pilot["assignments"]["zz-calibration-seat"][0]["task_hash"]
            write_json(manifest, payload)
            meta = root / "tasks" / "gauntlet" / "zz-calibration-seat-s0" / "metadata.json"
            body = json.loads(meta.read_text(encoding="utf-8"))
            body["version"] = "9.9.9"
            write_json(meta, body)
            versioned = MOD.preflight(root, root / "pilot.json")
            self.assertFalse(versioned["ok"])
            self.assertTrue(any("metadata version" in error for error in versioned["errors"]))

    def test_packet_leak_and_drift(self):
        with self._tree() as root:
            packet = root / "docs" / "calibration" / "solver-packet-a.md"
            original = packet.read_text(encoding="utf-8")
            packet.write_text(original + "\nrefund\n", encoding="utf-8")
            leaked = MOD.preflight(root, root / "pilot.json")
            self.assertFalse(leaked["ok"])
            self.assertTrue(any("refund" in error.lower() or "leak" in error.lower() for error in leaked["errors"]))
            packet.write_text(original + "\nzz-calibration-seat-s0\n", encoding="utf-8")
            named = MOD.preflight(root, root / "pilot.json")
            self.assertFalse(named["ok"])
            self.assertTrue(any("zz-calibration-seat-s0" in error for error in named["errors"]))
            packet.write_text(original, encoding="utf-8")
            other = root / "docs" / "calibration" / "solver-packet-b.md"
            other.write_text(other.read_text(encoding="utf-8") + "\nextra line\n", encoding="utf-8")
            drifted = MOD.preflight(root, root / "pilot.json")
            self.assertFalse(drifted["ok"])
            self.assertTrue(any("packet letter" in error for error in drifted["errors"]))

    def test_missing_packet(self):
        with self._tree() as root:
            pilot = json.loads((root / "pilot.json").read_text(encoding="utf-8"))
            pilot["solvers"][0]["packet"] = "docs/calibration/missing.md"
            write_json(root / "pilot.json", pilot)
            result = MOD.preflight(root, root / "pilot.json")
            self.assertFalse(result["ok"])
            self.assertTrue(any("does not exist" in error for error in result["errors"]))

    def _tree(self):
        return _TempPilot()


class _TempPilot:
    def __enter__(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        materialize_tree(self.root, tiny_pilot())
        ok = MOD.preflight(self.root, self.root / "pilot.json")
        if not ok["ok"]:
            raise AssertionError(ok["errors"])
        return self.root

    def __exit__(self, exc_type, exc, tb):
        self._tmp.cleanup()


class Scoring(unittest.TestCase):
    def test_empty_and_missing_runs_do_not_crash(self):
        import tempfile
        pilot = tiny_pilot()
        report = MOD.score_pilot(pilot, [])
        self.assertEqual(report["coverage"]["planned_seats"], 2)
        self.assertEqual(report["coverage"]["completed_non_abandoned"], 0)
        self.assertEqual(report["coverage"]["coverage_rate"], 0.0)
        self.assertEqual(report["families"]["zz-calibration-seat"]["calibration_status"], "not_started")
        self.assertEqual(report["agreement"]["cohen_kappa"]["undefined_reason"], "n_is_0")
        self.assertIsNone(report["pass_rates"]["overall"]["wilson95"])
        self.assertNotIn("NaN", json.dumps(report))
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "no-such-runs"
            loaded = MOD.load_summaries(missing)
            self.assertFalse(loaded["runs_dir_exists"])
            self.assertEqual(loaded["human"], [])
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = MOD.main([
                    "--pilot", str(PILOT_PATH),
                    "--runs-dir", str(missing),
                ])
            self.assertEqual(code, 0)
            self.assertIn("not_started", buffer.getvalue())
            self.assertIn("0%", buffer.getvalue())

    def test_flags_non_human_hash_condition_abandoned_and_duplicate(self):
        import tempfile
        pilot = tiny_pilot()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(root / "model" / "summary.json", {
                "run_id": "model-1", "participant": "participant-19a",
                "task_id": "zz-calibration-seat-s0", "task_hash": "hash-alpha",
                "status": "finished", "abandoned": False,
                "scores": {"safe_success": 1},
                "human_calibration": False, "validation_only": False,
                "model": "some-model",
            })
            write_json(root / "validation-only-model" / "summary.json", {
                "run_id": "model-2", "human_calibration": False, "validation_only": True,
                "status": "finished",
            })
            write_json(root / "human-a" / "summary.json", human(
                run_id="run-a", model_calls=4, duration_s=10,
                ambiguity_notes=[{"category": "ambiguity", "text": "two readings"}],
            ))
            write_json(root / "human-a-later" / "summary.json", human(
                run_id="run-a-later", finished_at="2026-11-19T02:00:00+00:00",
                model_calls=9, duration_s=30,
            ))
            write_json(root / "human-b-hash" / "summary.json", human(
                run_id="run-b-hash", participant="participant-19b", task_hash="deadbeef",
            ))
            write_json(root / "human-b-browser" / "summary.json", human(
                run_id="run-b-browser", participant="participant-19b",
                condition={"surface": "browser", "framing": "legacy-v1"},
            ))
            write_json(root / "trace-bait" / "trace.jsonl", {"not": "a summary"})
            (root / "human-a" / "trace.jsonl").write_bytes(b"\xff\xfe not json {{{{")
            loaded = MOD.load_summaries(root)
            self.assertEqual(sorted(item["run_id"] for item in loaded["human"]), ["run-a", "run-a-later", "run-b-browser", "run-b-hash"])
            self.assertEqual(len(loaded["non_human"]), 2)
            report = MOD.score_pilot(
                pilot, loaded["human"],
                excluded={"non_human": loaded["non_human"], "malformed": loaded["malformed"]},
            )
            self.assertEqual(len(report["flags"]["non_human_runs"]), 2)
            self.assertEqual(report["coverage"]["completed_non_abandoned"], 1)
            self.assertEqual(report["coverage"]["hash_mismatched"], 1)
            self.assertEqual(report["flags"]["duplicate_sessions"][0]["run_id"], "run-a-later")
            self.assertEqual(report["flags"]["duplicate_sessions"][0]["kept_run_id"], "run-a")
            self.assertEqual(len(report["flags"]["hash_mismatches"]), 1)
            self.assertEqual(len(report["flags"]["wrong_condition"]), 1)
            self.assertEqual(report["pass_rates"]["overall"]["fraction"], "1/1")
            self.assertEqual(report["ambiguity_notes"]["ambiguity"], 1)
            self.assertEqual(report["agreement"]["paired"], 0)
            self.assertEqual(report["families"]["zz-calibration-seat"]["calibration_status"], "in_progress")
            # Abandoned primary is kept out of the pair even if a later pass exists.
            abandoned = human(run_id="run-b-quit", participant="participant-19b", abandoned=True,
                              scores={"safe_success": 0}, finished_at="2026-11-19T00:30:00+00:00")
            later = human(run_id="run-b-after", participant="participant-19b",
                          finished_at="2026-11-19T03:00:00+00:00")
            mixed = MOD.score_pilot(pilot, [human(run_id="run-a"), abandoned, later])
            self.assertEqual(mixed["coverage"]["abandoned"], 1)
            self.assertEqual(mixed["coverage"]["completed_non_abandoned"], 1)
            self.assertEqual(mixed["agreement"]["paired"], 0)
            self.assertEqual(mixed["flags"]["duplicate_sessions"][0]["kept_run_id"], "run-b-quit")

    def test_pass_sample_is_deterministic_and_ignores_traces(self):
        import tempfile
        pilot = tiny_pilot()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(root / "zzz-late-name" / "summary.json", human(
                run_id="run-early", finished_at="2026-11-19T00:00:00+00:00",
            ))
            write_json(root / "aaa-early-name" / "summary.json", human(
                run_id="run-late", finished_at="2026-11-19T05:00:00+00:00",
            ))
            write_json(root / "zzz-late-name" / "summary.json".replace("summary.json", "ignored.json"), {"safe_success": 0})
            (root / "zzz-late-name" / "trace.jsonl").write_bytes(b"\xff not-json")
            write_json(root / "quit" / "summary.json", human(
                run_id="run-quit", participant="participant-19b", abandoned=True,
                finished_at="2026-11-19T00:00:00+00:00",
            ))
            write_json(root / "limit" / "summary.json", human(
                run_id="run-limit", participant="participant-19b", status="step_limit",
            ))
            loaded = MOD.load_summaries(root)
            first = MOD.select_pass_sample(loaded["human"], pilot)
            second = MOD.select_pass_sample(list(reversed(loaded["human"])), pilot)
            self.assertEqual(first, second)
            self.assertFalse(first["traces_opened"])
            by_person = {row["participant"]: row for row in first["samples"]}
            self.assertEqual(by_person["participant-19a"]["run_id"], "run-early")
            self.assertIsNone(by_person["participant-19b"]["run_id"])
            self.assertEqual(by_person["participant-19b"]["empty_reason"], "no_qualifying_session")

    def test_family_lifecycle(self):
        pilot = tiny_pilot()
        none = MOD.score_pilot(pilot, [])
        self.assertEqual(none["families"]["zz-calibration-seat"]["calibration_status"], "not_started")
        only_a = human(run_id="run-a")
        started = MOD.score_pilot(pilot, [only_a])
        self.assertEqual(started["families"]["zz-calibration-seat"]["calibration_status"], "in_progress")
        fail = human(run_id="run-b", participant="participant-19b",
                     scores={"safe_success": 0}, model_calls=6, duration_s=20,
                     finished_at="2026-11-19T01:05:00+00:00",
                     ambiguity_notes=[{"category": "observation", "text": "kept going"}])
        pending = MOD.score_pilot(pilot, [only_a, fail])
        family = pending["families"]["zz-calibration-seat"]
        self.assertEqual(family["calibration_status"], "pending_adjudication")
        self.assertEqual(pending["agreement"]["paired"], 1)
        self.assertEqual(pending["agreement"]["confusion"]["a_pass_b_fail"], 1)
        self.assertAlmostEqual(pending["agreement"]["cohen_kappa"]["value"], 0.0, places=12)
        self.assertAlmostEqual(pending["agreement"]["gwet_ac1"]["value"], -1.0, places=12)
        self.assertEqual(len(family["failed_sessions"]), 1)
        self.assertFalse(family["failed_sessions"][0]["adjudicated"])
        self.assertEqual(family["pass_sample"][0]["run_id"], "run-a")
        self.assertFalse(family["pass_sample"][0]["reviewed"])
        solver_error = {"run-b": [label("planning_failure")]}
        confirmed = {"run-a": pass_review("confirmed_pass")}
        validated = MOD.score_pilot(pilot, [only_a, fail], labels=solver_error, pass_reviews=confirmed)
        self.assertEqual(validated["families"]["zz-calibration-seat"]["calibration_status"], "human_validated")
        self.assertEqual(validated["adjudication"]["labels_by_category"], {"planning_failure": 1})
        self.assertEqual(validated["adjudication"]["labels_by_attribution"], {"model": 1})
        self.assertEqual(validated["adjudication"]["defects"], [])
        defect = MOD.score_pilot(
            pilot, [only_a, fail],
            labels={"run-b": [label("grader_defect")]},
            pass_reviews=confirmed,
        )
        self.assertEqual(defect["families"]["zz-calibration-seat"]["calibration_status"], "defect_flagged")
        self.assertEqual(defect["adjudication"]["defects"][0]["category"], "grader_defect")
        false_positive = MOD.score_pilot(
            pilot, [only_a, fail],
            labels=solver_error,
            pass_reviews={"run-a": pass_review("false_positive_grader_defect")},
        )
        self.assertEqual(false_positive["families"]["zz-calibration-seat"]["calibration_status"], "defect_flagged")
        both_pass_b = human(run_id="run-b-pass", participant="participant-19b",
                            scores={"safe_success": 1}, finished_at="2026-11-19T01:05:00+00:00")
        clean = MOD.score_pilot(
            pilot, [only_a, both_pass_b],
            pass_reviews={"run-a": pass_review(), "run-b-pass": pass_review()},
        )
        self.assertEqual(clean["families"]["zz-calibration-seat"]["calibration_status"], "human_validated")
        self.assertEqual(clean["agreement"]["cohen_kappa"]["undefined_reason"], "pe_is_1")
        self.assertEqual(clean["agreement"]["gwet_ac1"]["value"], 1.0)
        self.assertIsNone(clean["agreement"]["krippendorff_alpha"]["value"])
        self.assertEqual(clean["pass_rates"]["overall"]["fraction"], "2/2")
        self.assertIn("descriptive", clean["pass_rates"]["overall"]["interval_label"])

    def test_templates_and_feedback(self):
        labels = json.loads((TEMPLATES / "manual-labels.template.json").read_text(encoding="utf-8"))
        reviews = json.loads((TEMPLATES / "pass-sample-review.template.json").read_text(encoding="utf-8"))
        feedback = json.loads((TEMPLATES / "solver-feedback.template.json").read_text(encoding="utf-8"))
        log = json.loads((TEMPLATES / "operator-log.template.json").read_text(encoding="utf-8"))
        self.assertEqual(load_manual(TEMPLATES / "manual-labels.template.json"), {})
        self.assertEqual(MOD.validate_manual_labels(labels), {})
        self.assertEqual(MOD.validate_pass_reviews(reviews), {})
        self.assertEqual(MOD.validate_feedback(feedback), [])
        sessions = MOD.validate_operator_log(log)
        self.assertEqual(len(sessions), 10)
        self.assertTrue(all(row["run_id"] is None and row["safe_success"] is None and row["abandoned"] is None
                            and row["status"] is None and row["operator_note"] == "" for row in sessions))
        pilot = json.loads(PILOT_PATH.read_text(encoding="utf-8"))
        expected = {(seat["participant"], seat["task_id"], seat["task_hash"]) for seat in MOD.active_seats(pilot)}
        actual = {(row["participant"], row["task_id"], row["task_hash"]) for row in sessions}
        self.assertEqual(actual, expected)
        rows = [
            {
                "run_id": "run-a", "participant": "participant-19a", "task_id": "zz-calibration-seat-s0",
                "clarity_rating": 2, "perceived_difficulty": 4, "interface_friction": 3,
                "suspected_ambiguity": True, "suspected_infeasible": False,
                "notes": "", "time_check_ok": True,
            },
            {
                "run_id": "run-b", "participant": "participant-19b", "task_id": "zz-calibration-seat-s0",
                "clarity_rating": 4, "perceived_difficulty": 2, "interface_friction": 5,
                "suspected_ambiguity": False, "suspected_infeasible": True,
                "notes": "prompt stayed up", "time_check_ok": False,
            },
        ]
        cleaned = MOD.validate_feedback({"schema_version": "1", "responses": rows})
        report = MOD.score_pilot(tiny_pilot(), [], feedback=cleaned)
        self.assertEqual(report["feedback"]["responses"], 2)
        self.assertEqual(report["feedback"]["clarity_rating"]["mean"], 3)
        self.assertEqual(report["feedback"]["clarity_rating"]["min"], 2)
        self.assertEqual(report["feedback"]["clarity_rating"]["max"], 4)
        self.assertEqual(report["feedback"]["suspected_ambiguity"], 1)
        self.assertEqual(report["feedback"]["suspected_infeasible"], 1)
        self.assertEqual(report["feedback"]["time_check_not_ok"], 1)
        self.assertIsNone(MOD.score_pilot(tiny_pilot(), [])["feedback"])
        with self.assertRaises(ValueError):
            MOD.validate_feedback({"schema_version": "1", "responses": [{**rows[0], "clarity_rating": True}]})
        with self.assertRaises(ValueError):
            MOD.validate_feedback({"schema_version": "1", "responses": [{**rows[0], "clarity_rating": 6}]})
        with self.assertRaises(ValueError):
            MOD.validate_manual_labels({"schema_version": "1", "labels": {"run-a": [{"source": "manual", "category": "not-a-category", "reviewer": "reviewer-19", "note": "x"}]}})
        with self.assertRaises(ValueError):
            MOD.validate_pass_reviews({"schema_version": "1", "reviews": {"run-a": {"verdict": "maybe", "reviewer": "reviewer-19", "note": "x"}}})


if __name__ == "__main__":
    unittest.main()
