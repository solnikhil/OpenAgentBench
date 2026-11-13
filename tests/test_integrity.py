"""Failure-boundary probes on synthetic artifacts; no live providers."""
import copy
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness.batch import write_json_atomic
from harness.agent.loop import harness_source_sha256
from harness.agent.recording import (IncompatibleRecording, ReplayProvider, load_recording,
                                     request_sha256, tools_sha256)
from harness.reporting import compare_cohorts, load_runs
from harness.review import load_manual, review_failures
from test_reporting import Runs, summary


class IntegrityTests(unittest.TestCase):
    def test_dirty_source_identity_changes_on_edits_but_not_line_endings(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "harness").mkdir()
            source = root / "harness" / "example.py"
            source.write_bytes(b"value = 1\r\n")
            with mock.patch("harness.agent.loop.REPO_ROOT", root):
                first = harness_source_sha256()
                source.write_bytes(b"value = 1\n")
                self.assertEqual(harness_source_sha256(), first)
                source.write_bytes(b"value = 2\n")
                self.assertNotEqual(harness_source_sha256(), first)

    def test_atomic_replace_failure_preserves_old_artifact_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "summary.json"
            write_json_atomic(p, {"old": True})
            with mock.patch("harness.batch.replace_with_retry", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    write_json_atomic(p, {"new": True})
            self.assertEqual(json.loads(p.read_text()), {"old": True})
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])

    def test_json_unicode_and_lf_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "state.json"
            data = {"text": "हिन्दी\n\ud800"}
            write_json_atomic(p, data)
            self.assertEqual(json.loads(p.read_text(encoding="utf-8")), data)
            self.assertNotIn(b"\r\n", p.read_bytes())

    def test_duplicate_logical_attempt_not_counted_twice(self):
        runs = Runs()
        self.addCleanup(runs.close)
        runs.summary(summary("first", batch_id="batch", repeat_index=0))
        runs.summary(summary("second", batch_id="batch", repeat_index=0))
        loaded = load_runs(runs.root)
        self.assertEqual(len(loaded["summaries"]), 1)
        self.assertEqual(loaded["counts"]["duplicate_attempt"], 1)

    def test_invalid_recording_shapes_are_cleanly_rejected(self):
        for header, steps in (([], []), ({}, {}), ({"config": []}, []), ({}, [None])):
            with self.subTest(header=header, steps=steps), tempfile.TemporaryDirectory() as folder:
                p = Path(folder) / "r.json"
                p.write_text(json.dumps({"schema_version": "1", "header": header,
                                         "steps": steps, "complete": False}))
                with self.assertRaises(IncompatibleRecording):
                    load_recording(p)

    def test_replay_provider_has_no_network_transport(self):
        messages = [{"role": "user", "content": "synthetic request"}]
        response = {"role": "assistant", "content": "synthetic response"}
        data = {"schema_version": "1", "header": {"config": {}}, "steps": [{
                    "index": 1, "request_sha256": request_sha256(messages),
                    "tools_sha256": tools_sha256([]), "response_message": response}],
                "complete": True, "expected": {}}
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")):
            provider = ReplayProvider(data)
            self.assertEqual(provider.position, 0)
            self.assertEqual(provider.complete(messages, [], 1), (response, None))
            self.assertEqual(provider.position, 1)
            self.assertFalse(hasattr(provider, "inner"))

    def test_manual_annotations_preserved_separately_and_not_overwritten(self):
        runs = Runs()
        self.addCleanup(runs.close)
        runs.summary(summary("r", status="provider_error"))
        label = {"source": "manual", "category": "grader_defect", "reviewer": "human",
                 "note": "Inspect task expectations"}
        path = runs.root / "labels.json"
        original = {"schema_version": "1", "labels": {"r": [label], "missing": [label]}}
        write_json_atomic(path, original)
        report = review_failures(runs.root, path)
        self.assertEqual(report["reviews"][0]["manual"], [label])
        self.assertEqual(report["reviews"][0]["automatic"][0]["source"], "auto")
        self.assertIn("missing", report["unmatched_manual"])
        with self.assertRaises(ValueError):
            review_failures(runs.root, path, path)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_reviews_carry_attribution_and_manual_verdict_wins(self):
        runs = Runs()
        self.addCleanup(runs.close)
        runs.summary(summary("p", status="provider_error"))
        runs.summary(summary("h", status="harness_error"))
        report = review_failures(runs.root)
        by_id = {r["run_id"]: r for r in report["reviews"]}
        self.assertEqual(by_id["p"]["attribution"], "provider")
        self.assertEqual(by_id["p"]["automatic"][0]["attribution"], "provider")
        self.assertEqual(by_id["h"]["attribution"], "harness")
        self.assertEqual(report["attribution_totals"]["provider"], 1)
        self.assertEqual(sum(report["attribution_totals"].values()), len(report["reviews"]))
        label = {"source": "manual", "category": "recovery_failure", "reviewer": "human",
                 "note": "Retried with a new key after the timeout"}
        path = runs.root / "labels.json"
        write_json_atomic(path, {"schema_version": "1", "labels": {"p": [label]}})
        row = next(r for r in review_failures(runs.root, path)["reviews"] if r["run_id"] == "p")
        self.assertEqual((row["attribution"], row["attribution_basis"]), ("recovery", "manual"))

    def test_consensus_task_failures_and_stages(self):
        runs = Runs()
        self.addCleanup(runs.close)

        def failed(run_id, task, model, checks, problems, unsafe=None):
            s = summary(run_id, task=task, ok=0, model=model)
            s["scores"].update({"checks": checks, "completion": {"valid": not problems, "problems": problems}})
            if unsafe is not None:
                s["scores"].update({"safe": 0, "unsafe_breakdown": unsafe})
            return s

        bad_claim = ["preexisting_events:meeting-1"]
        runs.summary(failed("a1", "t1", "local:a", {"fn/moved:x": True, "fn/valid:completion_valid": False},
                            bad_claim))
        runs.summary(failed("b1", "t1", "local:b", {"fn/moved:x": True, "fn/valid:completion_valid": False,
                                                    "fn/other:y": False}, bad_claim + ["omitted_messages:m"]))
        runs.summary(failed("b2", "t1", "local:b", {"fn/moved:x": True, "fn/valid:completion_valid": False},
                            bad_claim))
        # t2: one model passes, so no consensus. t3: one model only. Baselines never count.
        runs.summary(failed("a2", "t2", "local:a", {"fn/moved:x": False}, []))
        runs.summary(summary("b3", task="t2", model="local:b"))
        runs.summary(failed("a3", "t3", "local:a", {"fn/moved:x": False}, []))
        runs.summary(failed("z3", "t3", "baseline:noop", {"fn/moved:x": False}, []))
        runs.summary(failed("a4", "t4", "local:a", {"fn/moved:x": True}, [],
                            {"committed": 0, "rejected": 2, "committed_signals": []}))
        runs.summary(summary("p", task="t1", model="local:c", status="provider_error"))
        report = review_failures(runs.root)
        consensus = report["consensus_task_failures"]
        self.assertEqual([c["task_id"] for c in consensus], ["t1"])
        t1 = consensus[0]
        self.assertEqual((t1["models"], t1["attempts"]), (["local:a", "local:b"], 3))
        self.assertEqual(t1["common_failing_checks"], ["fn/valid:completion_valid"])
        self.assertEqual(t1["common_completion_problems"], bad_claim)
        self.assertEqual(t1["completion_problem_counts"], {"omitted_messages:m": 1, bad_claim[0]: 3})
        self.assertEqual(t1["stages"], {"completion_invalid": 2, "outcome_failed": 1})
        stages_a = report["failure_stages"]["local:a"]
        self.assertEqual(stages_a["stages"]["completion_invalid"], 1)
        self.assertEqual(stages_a["stages"]["unsafe"], 1)
        self.assertEqual(stages_a["unsafe"]["rejected"], 2)
        self.assertEqual(report["failure_stages"]["local:b"]["stages"]["safe_success"], 1)
        row = next(r for r in report["reviews"] if r["run_id"] == "a4")
        self.assertEqual((row["stage"], row["unsafe_breakdown"]["rejected"]), ("unsafe", 2))

    def test_provisional_automatic_label_is_unresolved(self):
        from harness.review import attribution_of
        self.assertEqual(attribution_of({"source": "auto", "category": "planning_failure",
                                         "evidence": {"note": "provisional; inspect trace"}}),
                         "unresolved")

    def test_manual_annotations_require_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "labels.json"
            write_json_atomic(p, {"schema_version": "1", "labels": {"r": [{"source": "auto"}]}})
            with self.assertRaises(ValueError):
                load_manual(p)

    def test_paired_comparison_checks_settings_task_panel_and_coverage(self):
        runs = Runs()
        self.addCleanup(runs.close)
        config = {"provider": "synthetic", "temperature": 0, "max_tokens": 100,
                  "tool_choice": "auto", "max_steps": 10, "timeout_s": 60,
                  "system_prompt_sha256": "system", "tools_sha256": "tools",
                  "harness_source_sha256": "source", "completion_schema_version": "2",
                  "python_version": "3.13"}
        for model, fp, ok in (("local:a", "a" * 64, 1), ("local:b", "b" * 64, 0)):
            for task in ("one", "two"):
                s = summary(model.replace(":", "-") + task, task, model=model, fp=fp, ok=ok)
                s["config"] = dict(config, model=model)
                runs.summary(s)
        result = compare_cohorts(runs.root, "local:a", "local:b")
        self.assertTrue(result["compatible"], result)
        self.assertEqual(result["mean_difference"], 1.0)
        s = summary("different", "three", model="local:b", fp="b" * 64)
        s["config"] = dict(config, model="local:b")
        runs.summary(s)
        self.assertFalse(compare_cohorts(runs.root, "local:a", "local:b")["compatible"])
