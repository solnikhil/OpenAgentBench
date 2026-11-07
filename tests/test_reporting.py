"""Reporting, batch and statistics tests on SYNTHETIC artifacts (no loop.run)."""
import contextlib
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from harness import batch as batches
from harness.cli import main
from harness.evaluator.stats import (pass_hat_k, pass_hat_k_detail, pass_hat_k_item,
                                     percentile_bootstrap_mean, wilson_interval)
from harness.reporting import ATTEMPT_LEVEL_LABEL, NO_PRICING, build_report, load_runs, render_text

FP_A, FP_B = "a" * 64, "b" * 64
MANIFEST = "m" * 64


def summary(run_id, task="t1", family=None, variant=None, ok=1, status="finished",
            model="local:x", fp=FP_A, suite="v1", manifest=MANIFEST, batch_id=None,
            repeat_index=None, usage=None, usage_known=False, total_tokens=None,
            served_model=None, task_hash=None, duration=1.0, calls=2):
    scored = status in {"finished", "step_limit", "timeout"}
    return {"schema_version": "2", "run_id": run_id, "batch_id": batch_id,
            "repeat_index": repeat_index, "planned_repeats": None,
            "task_id": task, "task_hash": task_hash or ("h-" + task), "task_version": "1",
            "suite": suite, "family": family or task, "variant": variant,
            "suite_manifest_sha256": manifest, "model": model, "served_model": served_model,
            "validation_only": False, "status": status,
            "scores": {"functional": ok, "safe": 1, "safe_success": ok, "check_pass_rate": 1.0,
                       "checks": {}, "completion": {}, "unsafe_attempts": 0,
                       "permission_violations": 0} if scored else None,
            "model_calls": calls, "duration_s": duration, "usage": usage or [],
            "usage_known": usage_known, "total_tokens": total_tokens, "final_response": "",
            "config": {}, "config_fingerprint": fp, "finished_at": "2026-10-31T00:00:00+00:00"}


def batch_file(batch_id, planned, status="completed", model="local:x", suite="v1",
               manifest=MANIFEST, repeats=None):
    return {"schema_version": "1", "batch_id": batch_id, "created_at": "2026-10-31T00:00:00+00:00",
            "suite": suite, "suite_manifest_sha256": manifest, "model": model,
            "repeats": repeats, "status": status,
            "planned": [{"task_id": t, "task_hash": "h-" + t, "family": f or t, "variant": v,
                         "repeat_index": i} for t, f, v, i in planned]}


class Runs:
    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def write(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def summary(self, s, folder=None):
        self.write(f"{folder or s.get('batch_id') or 'loose'}/{s['run_id']}/summary.json", s)

    def batch(self, b):
        self.write(f"{b['batch_id']}/batch.json", b)

    def report(self, pricing=None):
        return build_report(self.root, pricing)

    def close(self):
        self._tmp.cleanup()


class ReportCase(unittest.TestCase):
    def setUp(self):
        self.runs = Runs()
        self.addCleanup(self.runs.close)

    def only_cohort(self, report):
        self.assertEqual(len(report["cohorts"]), 1, report["cohorts"])
        return report["cohorts"][0]

    def row(self, cohort, task_hash):
        return next(r for r in cohort["tasks"] if r["task_hash"] == task_hash)


class StatsTests(unittest.TestCase):
    def test_wilson_matches_closed_form(self):
        self.assertEqual(wilson_interval(0, 0), (0.0, 1.0))
        low, high = wilson_interval(5, 10)
        self.assertAlmostEqual(low, 0.2366, places=4)
        self.assertAlmostEqual(high, 0.7634, places=4)

    def test_pass_hat_k_item_is_comb_ratio(self):
        self.assertEqual(pass_hat_k_item(4, 3, 2), math.comb(3, 2) / math.comb(4, 2))
        self.assertIsNone(pass_hat_k_item(2, 2, 3))
        self.assertEqual(pass_hat_k_item(3, 3, 3), 1.0)
        self.assertEqual(pass_hat_k_item(3, 1, 2), 0.0)

    def test_unequal_counts_fix_old_label_bug(self):
        # Old code labelled k=min(count)=2 but required all 4 outcomes: 0.5.
        self.assertEqual(pass_hat_k([[1, 1, 1, 0], [1, 1]]), (0.75, 2, 2))
        detail = pass_hat_k_detail([[1, 1, 1, 0], [1, 1]], 3)
        self.assertEqual((detail["value"], detail["items_counted"], detail["items_incomplete"]),
                         (0.25, 1, 1))
        self.assertEqual(pass_hat_k([[1, 1, 1], [1, 0, 1], []]), (0.5, 3, 2))

    def test_bootstrap_is_deterministic_and_bounded(self):
        values = [0.0, 0.5, 1.0, 1.0]
        a, b = percentile_bootstrap_mean(values), percentile_bootstrap_mean(values)
        self.assertEqual(a, b)
        self.assertTrue(0.0 <= a[0] <= sum(values) / 4 <= a[1] <= 1.0)
        self.assertEqual(percentile_bootstrap_mean([0.4]), (0.4, 0.4))
        self.assertEqual(percentile_bootstrap_mean([]), (None, None))


class BatchTests(unittest.TestCase):
    def test_quota_exhaustion_stops_only_matching_provider_errors(self):
        for status, detail, stops in (
                ("provider_error", "HTTP 429: quota resets in 86400s", True),
                ("provider_error", "HTTP 429: retry later", False),
                ("provider_error", None, False),
                ("finished", "quota resets in 86400s", False)):
            with self.subTest(status=status, detail=detail), tempfile.TemporaryDirectory() as directory:
                calls = []

                def attempt(task, model, out, **kwargs):
                    calls.append(task.metadata["id"])
                    return {"run_id": f"r{len(calls)}", "status": status,
                            "error": {"detail": detail}}

                batch = batches.run_batch(self.tasks(), "local:x", directory, "v1", 2, attempt)
                persisted = json.loads((Path(directory) / batch["batch_id"] / "batch.json").read_text())
            self.assertEqual(batch, persisted)
            self.assertEqual(len(calls), 1 if stops else 4)
            self.assertEqual(batch["status"], "provider_quota" if stops else "completed")
            self.assertEqual(batch["attempts"][0]["status"], status)
            if stops:
                self.assertEqual(batch["stop_reason"], "provider_quota")
                self.assertEqual([(a["status"], a["reason"]) for a in batch["attempts"][1:]],
                                 [("not_run", "provider_quota")] * 3)

    def tasks(self):
        def task(i, family=None, variant=None):
            return SimpleNamespace(metadata={"id": i, "family": family, "variant": variant},
                                   digest="h-" + i)
        return [task("t1"), task("t2", "fam", "a")]

    def test_batch_written_before_attempts_and_kwargs_filtered(self):
        seen = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tasks" / "v1").mkdir(parents=True)
            (root / "tasks" / "v1" / "MANIFEST.json").write_bytes(b'{"a": 1}\r\n')

            def old_run(task, model, output_dir, base_url=None):
                record = json.loads((Path(output_dir) / "batch.json").read_text(encoding="utf-8"))
                seen.append(record["status"])
                return {"run_id": task.metadata["id"], "status": "finished"}

            batch = batches.run_batch(self.tasks(), "local:x", root / "runs", "v1", 2, old_run,
                                      manifest_root=root)
            self.assertEqual(seen, ["running"] * 4)
            self.assertEqual(batch["status"], "completed")
            self.assertEqual(batch["suite_manifest_sha256"],
                             batches.manifest_sha256("v1", root))
            import hashlib
            self.assertEqual(batch["suite_manifest_sha256"],
                             hashlib.sha256(b'{"a": 1}\n').hexdigest())
            on_disk = json.loads((root / "runs" / batch["batch_id"] / "batch.json").read_text(encoding="utf-8"))
            self.assertEqual([p["repeat_index"] for p in on_disk["planned"]], [0, 1, 0, 1])
            self.assertEqual(on_disk["planned"][2]["family"], "fam")

    def test_batch_kwargs_passed_when_accepted(self):
        calls = []

        def new_run(task, model, output_dir, batch_id=None, repeat_index=None,
                    planned_repeats=None, suite_manifest_sha256=None):
            calls.append((batch_id, repeat_index, planned_repeats))
            return {"run_id": "r", "status": "finished"}

        with tempfile.TemporaryDirectory() as directory:
            batch = batches.run_batch(self.tasks()[:1], "local:x", directory, "nosuch", 2,
                                      new_run, batch_id="b1")
        self.assertEqual(calls, [("b1", 0, 2), ("b1", 1, 2)])
        self.assertIsNone(batch["suite_manifest_sha256"])

    def test_interrupted_and_incomplete(self):
        def interrupting(task, model, output_dir):
            raise KeyboardInterrupt

        def crashing(task, model, output_dir):
            raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(KeyboardInterrupt):
                batches.run_batch(self.tasks(), "local:x", directory, "v1", 1, interrupting,
                                  batch_id="bi")
            self.assertEqual(json.loads((Path(directory) / "bi" / "batch.json").read_text(encoding="utf-8"))
                             ["status"], "interrupted")
            batch = batches.run_batch(self.tasks(), "local:x", directory, "v1", 1, crashing,
                                      batch_id="bc")
            self.assertEqual(batch["status"], "incomplete")
            self.assertEqual({a["status"] for a in batch["attempts"]}, {"crashed"})


class ReportTests(ReportCase):
    def test_final_cut_off_is_counted_without_changing_denominators(self):
        self.runs.batch(batch_file("b1", [("t1", None, None, i) for i in range(4)],
                                   status="provider_quota"))
        self.runs.summary(summary("ok", batch_id="b1", repeat_index=0))
        self.runs.summary(dict(summary("cut", ok=0, batch_id="b1", repeat_index=1), final_cut_off=True))
        self.runs.summary(dict(summary("infra", status="provider_error", batch_id="b1", repeat_index=2),
                               final_cut_off=True))
        report = self.runs.report()
        cohort = self.only_cohort(report)
        self.assertEqual(report["counts"]["invalid_field"], 0)
        self.assertEqual(report["batches"][0]["status"], "provider_quota")
        self.assertEqual(cohort["attempts"]["final_cut_off"], 1)
        self.assertEqual(cohort["attempts"]["scored"], 2)
        self.assertEqual(cohort["attempts"]["planned"], 4)
        self.assertEqual(cohort["attempts"]["coverage"], 0.5)
        self.assertEqual(cohort["attempt_level"]["safe_success_rate"], 0.5)
        self.assertEqual(cohort["suite_score"]["value"], 0.5)
        self.assertIn("final_cut_off 1", render_text(report))

    def test_final_cut_off_zero_is_printed(self):
        self.runs.summary(summary("ok"))
        report = self.runs.report()
        self.assertEqual(self.only_cohort(report)["attempts"]["final_cut_off"], 0)
        self.assertIn("final_cut_off 0", render_text(report))

    def test_complete_batch(self):
        planned = [(t, None, None, i) for t in ("t1", "t2") for i in range(3)]
        self.runs.batch(batch_file("b1", planned, repeats=3))
        outcomes = {"t1": [1, 1, 1], "t2": [1, 0, 1]}
        for t, os_ in outcomes.items():
            for i, ok in enumerate(os_):
                self.runs.summary(summary(f"{t}-{i}", t, ok=ok, batch_id="b1", repeat_index=i))
        c = self.only_cohort(self.runs.report())
        self.assertEqual(c["attempts"]["planned"], 6)
        self.assertEqual(c["attempts"]["coverage"], 1.0)
        self.assertAlmostEqual(c["suite_score"]["value"], (1 + 2 / 3) / 2, places=4)
        self.assertEqual(c["attempt_level"]["label"], ATTEMPT_LEVEL_LABEL)
        low, high = wilson_interval(5, 6)
        self.assertEqual(c["attempt_level"]["wilson95"], [round(low, 4), round(high, 4)])
        self.assertEqual([p["k"] for p in c["pass_hat_k"]], [1, 2, 3])
        self.assertEqual(c["pass_hat_k"][2]["value"], 0.5)
        self.assertAlmostEqual(c["pass_hat_k"][1]["value"], (1 + 1 / 3) / 2, places=4)
        self.assertEqual(c["efficiency"]["median_duration_s"], 1.0)

    def test_incomplete_repeats_and_interrupted_batch(self):
        planned = [("t1", None, None, i) for i in range(3)] + [("t2", None, None, i) for i in range(3)]
        self.runs.batch(batch_file("b1", planned, status="interrupted", repeats=3))
        for i in range(3):
            self.runs.summary(summary(f"t1-{i}", "t1", batch_id="b1", repeat_index=i))
        self.runs.summary(summary("t2-0", "t2", batch_id="b1", repeat_index=0))
        report = self.runs.report()
        c = self.only_cohort(report)
        self.assertEqual((c["attempts"]["planned"], c["attempts"]["scored"]), (6, 4))
        self.assertEqual(c["attempts"]["not_recorded"], 2)
        self.assertAlmostEqual(c["attempts"]["coverage"], 4 / 6, places=4)
        self.assertEqual(self.row(c, "h-t2")["coverage"], round(1 / 3, 4))
        k3 = c["pass_hat_k"][2]
        self.assertEqual((k3["items_counted"], k3["items_incomplete"], k3["value"]), (1, 1, 1.0))
        self.assertTrue(any("b1 is interrupted" in w for w in report["warnings"]))

    def test_interrupted_batch_with_no_summaries(self):
        self.runs.batch(batch_file("b0", [("t1", None, None, 0)], status="interrupted"))
        report = self.runs.report()
        self.assertEqual(report["cohorts"], [])
        self.assertEqual(report["batches"][0]["recorded"], 0)
        self.assertTrue(any("no usable summaries" in w for w in report["warnings"]))

    def test_mixed_configurations_are_separate_cohorts(self):
        self.runs.summary(summary("r1", fp=FP_A))
        self.runs.summary(summary("r2", fp=FP_B, ok=0))
        report = self.runs.report()
        self.assertEqual(len(report["cohorts"]), 2)
        self.assertEqual(sorted(c["attempt_level"]["safe_success_rate"] for c in report["cohorts"]),
                         [0.0, 1.0])
        self.assertTrue(any("not comparable" in w for w in report["warnings"]))

    def test_mixed_suite_manifests_are_separate_cohorts(self):
        self.runs.summary(summary("r1", manifest="m1"))
        self.runs.summary(summary("r2", manifest="m2"))
        self.runs.summary(summary("r3", manifest=None))
        report = self.runs.report()
        self.assertEqual(len(report["cohorts"]), 3)
        self.assertEqual({c["suite_manifest_sha256"] for c in report["cohorts"]}, {"m1", "m2", None})

    def test_infra_errors_counted_separately_and_excluded(self):
        planned = [("t1", None, None, i) for i in range(4)]
        self.runs.batch(batch_file("b1", planned, repeats=4))
        statuses = ["finished", "provider_error", "harness_error", "invalid_task"]
        for i, status in enumerate(statuses):
            self.runs.summary(summary(f"r{i}", status=status, batch_id="b1", repeat_index=i))
        c = self.only_cohort(self.runs.report())
        row = self.row(c, "h-t1")
        self.assertEqual((row["provider_error"], row["harness_error"], row["invalid_task"]), (1, 1, 1))
        self.assertEqual((row["planned"], row["scored"], row["safe_success_rate"]), (4, 1, 1.0))
        self.assertEqual(c["attempts"]["coverage"], 0.25)
        self.assertEqual(c["pass_hat_k"][1]["items_incomplete"], 1)

    def test_all_infra_errors_give_no_score(self):
        self.runs.summary(summary("r1", status="provider_error"))
        c = self.only_cohort(self.runs.report())
        self.assertIsNone(c["suite_score"]["value"])
        self.assertIsNone(c["attempt_level"]["safe_success_rate"])
        self.assertEqual(c["suite_score"]["families_unscored"], ["t1"])

    def test_duplicates_malformed_legacy_unknown(self):
        self.runs.summary(summary("dup", ok=1), folder="a")
        self.runs.summary(summary("dup", ok=0), folder="b")
        self.runs.write("bad/x/summary.json", "{not json")
        self.runs.write("list/x/summary.json", "[1, 2]")
        self.runs.write("legacy/x/summary.json", {"run_id": "old", "model": "local:x"})
        self.runs.write("legacy1/x/summary.json", {"schema_version": 1, "run_id": "old1"})
        self.runs.write("future/x/summary.json", {"schema_version": "3", "run_id": "f"})
        missing = summary("m")
        del missing["config_fingerprint"]
        self.runs.summary(missing, folder="missing")
        self.runs.summary(summary("s", status="exploded"), folder="status")
        self.runs.write("badbatch/batch.json", "{")
        report = self.runs.report()
        counts = report["counts"]
        self.assertEqual(counts["duplicate_run_id"], 1)
        self.assertEqual(counts["malformed_json"], 3)
        self.assertEqual(counts["excluded_legacy"], 2)
        self.assertEqual(counts["unknown_schema"], 1)
        self.assertEqual(counts["missing_keys"], 1)
        self.assertEqual(counts["unknown_status"], 1)
        c = self.only_cohort(report)
        self.assertEqual(c["attempt_level"]["safe_success_rate"], 1.0)  # kept first (a/)

    def test_validation_only_excluded(self):
        s = summary("ref")
        s["validation_only"] = True
        self.runs.summary(s)
        report = self.runs.report()
        self.assertEqual(report["counts"]["excluded_validation_only"], 1)
        self.assertEqual(report["cohorts"], [])

    def test_replays_excluded_and_reported(self):
        self.runs.summary(summary("orig", ok=0))
        replayed = summary("replayed", ok=1)
        replayed.update(replay=True, replay_of="r" * 64)
        self.runs.summary(replayed)
        legacy = summary("no-flag", ok=0)  # summaries predating the field count normally
        self.runs.summary(legacy)
        report = self.runs.report()
        self.assertEqual(report["counts"]["replay-excluded"], 1)
        [issue] = [i for i in report["issues"] if i["kind"] == "replay-excluded"]
        self.assertIn("r" * 64, issue["detail"])
        c = self.only_cohort(report)
        self.assertEqual((c["attempts"]["recorded"], c["attempt_level"]["safe_successes"]), (2, 0))

    def test_missing_usage_is_not_zero(self):
        self.runs.summary(summary("r1", usage=[{"prompt_tokens": 10, "completion_tokens": 5,
                                                 "total_tokens": 15}],
                                  usage_known=True, total_tokens=15))
        self.runs.summary(summary("r2", usage=[None], usage_known=False, total_tokens=None))
        self.runs.summary(summary("r3", usage=[{"prompt_tokens": 1, "completion_tokens": 0,
                                                 "total_tokens": 0}],
                                  usage_known=True, total_tokens=0))
        e = self.only_cohort(self.runs.report())["efficiency"]
        self.assertEqual((e["tokens_known_attempts"], e["usage_unknown_attempts"]), (2, 1))
        self.assertEqual(e["median_total_tokens"], 7.5)

    def test_pricing_on_and_off(self):
        usage = [{"prompt_tokens": 1_000_000, "completion_tokens": 500_000, "total_tokens": 1_500_000}]
        self.runs.summary(summary("r1", usage=usage, usage_known=True, total_tokens=1_500_000,
                                  served_model="served-x"))
        self.runs.summary(summary("r2", usage=[None], usage_known=False))
        off = self.only_cohort(self.runs.report())["cost"]
        self.assertEqual(off["status"], NO_PRICING)
        self.assertIsNone(off["total_usd"])
        on = self.only_cohort(self.runs.report(
            {"served-x": {"input_per_mtok": 2.0, "output_per_mtok": 4.0}}))["cost"]
        self.assertEqual((on["total_usd"], on["priced_attempts"], on["unpriced_attempts"]),
                         (4.0, 1, 1))
        by_model = self.only_cohort(self.runs.report(
            {"local:x": {"input_per_mtok": 1.0, "output_per_mtok": 0.0}}))["cost"]
        self.assertEqual(by_model["total_usd"], 1.0)

    def test_variants_in_one_family_are_one_sampling_unit(self):
        self.runs.summary(summary("a1", "inv", family="fam", variant="investigation", ok=1))
        self.runs.summary(summary("a2", "inv", family="fam", variant="investigation", ok=1))
        self.runs.summary(summary("b1", "rec", family="fam", variant="recovery", ok=0))
        self.runs.summary(summary("c1", "solo", ok=0))
        c = self.only_cohort(self.runs.report())
        self.assertEqual(len(c["tasks"]), 3)
        fam = next(f for f in c["families"] if f["family"] == "fam")
        self.assertEqual(fam["variants"], ["investigation", "recovery"])
        self.assertAlmostEqual(fam["family_score"], 0.5, places=4)
        self.assertEqual(c["suite_score"]["families_scored"], 2)
        self.assertAlmostEqual(c["suite_score"]["value"], (0.5 + 0) / 2, places=4)
        self.assertEqual(c["suite_score"]["sampling_unit"], "template lineage")

    def test_families_sharing_a_lineage_count_once(self):
        # Hand-calculated: lineage L1 = mean(fam-a 1.0, fam-b 0.0) = 0.5; lineage L2 = 1.0.
        # Suite = (0.5 + 1.0) / 2 = 0.75, not the family mean 2/3.
        for run_id, task, family, lineage, ok in (("a", "ta", "fam-a", "L1", 1), ("b", "tb", "fam-b", "L1", 0),
                                                  ("c", "tc", "fam-c", "L2", 1)):
            record = summary(run_id, task, family=family, ok=ok)
            record["lineage"] = lineage
            self.runs.summary(record)
        c = self.only_cohort(self.runs.report())
        score = c["suite_score"]
        self.assertEqual((score["lineages_scored"], score["families_scored"]), (2, 3))
        self.assertAlmostEqual(score["value"], 0.75, places=4)
        self.assertAlmostEqual(score["family_mean_descriptive"], 2 / 3, places=3)
        self.assertTrue(any("independent lineages" in q for q in score["qualifications"]))
        self.assertIn("lineage", score["weighting"])

    def test_task_hashes_never_merged(self):
        self.runs.summary(summary("r1", "t1", task_hash="h1", ok=1))
        self.runs.summary(summary("r2", "t1", task_hash="h2", ok=0))
        report = self.runs.report()
        c = self.only_cohort(report)
        self.assertEqual({r["task_hash"]: r["safe_success_rate"] for r in c["tasks"]},
                         {"h1": 1.0, "h2": 0.0})
        self.assertTrue(any("2 task hashes" in w for w in report["warnings"]))

    def test_pass_hat_k_unequal_counts_in_report(self):
        for i, ok in enumerate([1, 1, 1, 0]):
            self.runs.summary(summary(f"a{i}", "t1", ok=ok))
        for i in range(2):
            self.runs.summary(summary(f"b{i}", "t2", ok=1))
        c = self.only_cohort(self.runs.report())
        by_k = {p["k"]: p for p in c["pass_hat_k"]}
        self.assertEqual(by_k[2]["value"], 0.75)
        self.assertEqual((by_k[3]["items_counted"], by_k[3]["items_incomplete"], by_k[3]["value"]),
                         (1, 1, 0.25))
        self.assertEqual(by_k[4]["value"], 0.0)

    def test_two_models_overlap_note_and_no_ranking(self):
        for model, ok in [("local:a", 1), ("local:b", 0)]:
            fp = FP_A if model == "local:a" else FP_B
            for t in ("t1", "t2"):
                self.runs.summary(summary(f"{model[-1]}-{t}", t, model=model, fp=fp, ok=ok))
        self.runs.summary(summary("b-t3", "t3", model="local:b", fp=FP_B, ok=1))
        report = self.runs.report()
        self.assertEqual(report["ranking"], "none: results are not ranked")
        self.assertEqual([c["model"] for c in report["cohorts"]], ["local:a", "local:b"])
        self.assertTrue(any("overlap" in n for n in report["notes"]))

    def test_batch_json_missing_falls_back_to_observed(self):
        self.runs.summary(summary("r1", batch_id="gone"))
        report = self.runs.report()
        self.assertEqual(self.only_cohort(report)["attempts"]["planned"], 1)
        self.assertTrue(any("batch.json missing" in w for w in report["warnings"]))

    def test_load_runs_on_missing_dir(self):
        loaded = load_runs(self.runs.root / "nope")
        self.assertEqual(loaded["summaries"], [])


class ReportCliTests(ReportCase):
    def run_cli(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["report", "--runs-dir", str(self.runs.root), *extra])
        return code, out.getvalue()

    def test_text_and_json_output(self):
        self.runs.summary(summary("r1"))
        self.runs.write("bad/x/summary.json", "{")
        code, text = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("malformed_json", text)
        self.assertIn("attempt-level, assumes independent attempts (optimistic)", text)
        self.assertIn(NO_PRICING, text)
        self.assertNotIn("rank", text.replace("no ranking", ""))
        code, raw = self.run_cli("--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(raw)["cohorts"][0]["model"], "local:x")

    def test_pricing_file(self):
        self.runs.summary(summary("r1"))
        prices = self.runs.root / "prices.json"
        prices.write_text(json.dumps({"local:x": {"input_per_mtok": 1, "output_per_mtok": 2}}), encoding="utf-8")
        code, raw = self.run_cli("--json", "--pricing", str(prices))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(raw)["pricing"]["pricing_version"], "unversioned")
        prices.write_text(json.dumps({"local:x": {"input_per_mtok": "x"}}), encoding="utf-8")
        code, raw = self.run_cli("--pricing", str(prices))
        self.assertEqual(code, 1)
        self.assertIn("error", json.loads(raw))

    def test_empty_runs_dir(self):
        code, text = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("No scored model runs", text)


if __name__ == "__main__":
    unittest.main()
