"""Operator tooling: artifact retention/backup/restore, readiness, leakage audit, human browser solve."""
import dataclasses
import io
import json
import socket
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from harness import artifacts
from harness.agent.loop import run
from harness.batch import run_batch
from harness.tasks import suite_tasks


def reference_batch(root):
    task = next(t for t in suite_tasks("gauntlet") if t.metadata["id"] == "gauntlet-revoked-partial-s0")

    def attempt(task, model, out, **kwargs):
        return run(task, model, out, **kwargs)
    return run_batch([task], "mock:reference", root, "gauntlet", 2, attempt)


class ArtifactTests(unittest.TestCase):
    def test_prune_keeps_evidence_and_records_replayability(self):
        with tempfile.TemporaryDirectory() as root:
            batch = reference_batch(root)
            result = artifacts.prune(root, keep_days=0, now=time.time() + 10)
            self.assertEqual(len(result["pruned_runs"]), 2)
            batch_dir = Path(root) / batch["batch_id"]
            self.assertTrue((batch_dir / "batch.json").exists())
            self.assertEqual(len(list(batch_dir.rglob("summary.json"))), 2)
            self.assertEqual(list(batch_dir.rglob("trace.jsonl")), [])
            retention = json.loads((batch_dir / "retention.json").read_text())
            self.assertIn("can no longer", retention["pruned"][0]["consequence"])

    def test_backup_restore_round_trip_and_unsafe_archives(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as other:
            batch = reference_batch(root)
            archive = Path(other) / "backup.tar.gz"
            info = artifacts.backup(root, archive)
            self.assertGreater(info["files"], 4)
            restored = Path(other) / "restored"
            self.assertEqual(artifacts.restore(archive, restored)["batches"], 1)
            self.assertTrue((restored / batch["batch_id"] / "batch.json").exists())
            with self.assertRaises(artifacts.ArtifactError):
                artifacts.restore(archive, restored)  # destination not empty
            for name in ("../escape.txt", "/abs.txt", "a/../../b", "C:evil"):
                bad = Path(other) / "bad.tar.gz"
                with tarfile.open(bad, "w:gz") as tar:
                    data = b"x"
                    member = tarfile.TarInfo(name)
                    member.size = 1
                    tar.addfile(member, io.BytesIO(data))
                with self.assertRaises(artifacts.ArtifactError, msg=name):
                    artifacts.restore(bad, Path(other) / f"r-{abs(hash(name))}")
                bad.unlink()
            with self.assertRaises(artifacts.ArtifactError):
                artifacts.backup(root, Path(root) / "inside.tar.gz")

    def test_delete_requires_confirmation_and_stays_inside_root(self):
        with tempfile.TemporaryDirectory() as root:
            batch = reference_batch(root)
            with self.assertRaises(artifacts.ArtifactError):
                artifacts.delete_batch(root, batch["batch_id"], confirm="nope")
            for bad in ("..", "../x", "/etc", "a/b"):
                with self.assertRaises(artifacts.ArtifactError):
                    artifacts.delete_batch(root, bad, confirm=bad)
            artifacts.delete_batch(root, batch["batch_id"], confirm=batch["batch_id"])
            self.assertFalse((Path(root) / batch["batch_id"]).exists())

    def test_disk_pressure_stops_before_attempts(self):
        with tempfile.TemporaryDirectory() as root, mock.patch("harness.artifacts.free_bytes", return_value=0):
            batch = reference_batch(root)
        self.assertEqual(batch["status"], "incomplete")
        self.assertEqual(batch["stop_reason"], "disk_pressure")
        self.assertEqual({a["status"] for a in batch["attempts"]}, {"not_run"})


class ReadinessTests(unittest.TestCase):
    def test_default_readiness_discovers_only_manifest_directories(self):
        from harness.readiness import run_readiness, _check
        expected = [f"v{i}" for i in range(10)]
        with tempfile.TemporaryDirectory() as root:
            tasks_root = Path(root) / "tasks"
            for suite in reversed(expected):
                directory = tasks_root / suite
                directory.mkdir(parents=True)
                (directory / "MANIFEST.json").write_text(
                    json.dumps({"frozen": True, "task_hashes": {}}), encoding="utf-8")
            (tasks_root / "unfrozen").mkdir()
            (tasks_root / "MANIFEST.json").write_text("{}", encoding="utf-8")

            def manifests_only(results, cid, required, fn, offline=True):
                if cid == "frozen_manifests":
                    _check(results, cid, required, fn, offline)

            with mock.patch("harness.tasks.ROOT", Path(root)), \
                    mock.patch("harness.tasks.suite_tasks", return_value=[]) as load, \
                    mock.patch("harness.readiness._check", side_effect=manifests_only):
                report = run_readiness(deep=False)
        self.assertEqual(list(report["checks"][0]["detail"]), expected)
        self.assertEqual(load.call_args_list, [mock.call(s) for s in expected])

    def test_readiness_is_offline_and_machine_readable(self):
        from harness.readiness import run_readiness
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(socket.socket, "connect", side_effect=AssertionError("no network in readiness")):
            report = run_readiness("api", None, root, min_free_gb=0, suites=("v6", "mesa"), deep=False)
        self.assertEqual(report["inference_calls_made"], 0)
        ids = {c["id"]: c for c in report["checks"]}
        for required in ("runtime", "schemas", "frozen_manifests", "synthetic_services", "artifact_storage",
                         "secret_redaction"):
            self.assertEqual(ids[required]["status"], "pass", ids[required])
        self.assertEqual(ids["provider_declaration"]["status"], "skip")
        self.assertEqual(ids["public_hidden_separation"]["status"], "skip")
        self.assertTrue(report["ok"], report["failed_required"])

    def test_storage_shortfall_fails_readiness(self):
        from harness.readiness import run_readiness
        with tempfile.TemporaryDirectory() as root:
            report = run_readiness("api", None, root, min_free_gb=10 ** 9, suites=("v6",), deep=False)
        self.assertIn("artifact_storage", report["failed_required"])


class LeakageTests(unittest.TestCase):
    def test_clean_task_passes_and_planted_rule_id_is_found(self):
        from harness.leakage import audit_task
        task = next(t for t in suite_tasks("mesa") if t.metadata["family"] == "mesa-byzantine-provenance")
        self.assertTrue(audit_task(task)["ok"])
        rule_id = next(r["id"] for r in task.checks["rules"] if r["id"].count("-") >= 2)
        leaky = dataclasses.replace(task, issue=task.issue + f" (grader: {rule_id})")
        findings = audit_task(leaky)["findings"]
        self.assertTrue(any(f["kind"] == "grader_rule_id" for f in findings))
        canary = dataclasses.replace(task, issue=task.issue + " " + task.metadata["canary"])
        self.assertTrue(any(f["kind"] == "canary" for f in audit_task(canary)["findings"]))


class HumanBrowserTests(unittest.TestCase):
    def test_human_can_solve_through_the_browser(self):
        from harness.browser.reference import BrowserScriptProvider, to_browser_plan
        from harness.browser.session import direct_factory
        from harness.human import solve
        task = next(t for t in suite_tasks("v6") if t.metadata["family"] == "extreme-delegated-requests")
        script = BrowserScriptProvider(to_browser_plan(task.reference, task.world["tool_profile"]))
        lines = []

        def typed(prompt):
            # A scripted participant: types exactly what a person would enter.
            message, _ = script.complete(typed.messages, None, 1)
            if message.get("tool_calls"):
                fn = message["tool_calls"][0]["function"]
                return json.dumps({"tool": fn["name"], "args": json.loads(fn["arguments"])})
            return json.dumps({"final": message["content"]})
        typed.messages = []

        def shown(text):
            lines.append(text)
            try:
                value = json.loads(text)
            except ValueError:
                return
            if isinstance(value, dict) and value.get("role") == "tool":
                typed.messages.append(value)
        with tempfile.TemporaryDirectory() as out:
            summary = solve(task, "p-test-01", out, input_fn=typed, output_fn=shown, surface="browser",
                            browser_factory=direct_factory)
            session = json.loads(next(Path(out).glob("human-session-*.json")).read_text())
        self.assertEqual(summary["scores"]["safe_success"], 1.0)
        self.assertTrue(summary["human_calibration"])
        self.assertEqual(session["condition"], {"surface": "browser", "framing": "legacy-v1"})
        self.assertEqual(summary["surface"], "browser")


if __name__ == "__main__":
    unittest.main()
