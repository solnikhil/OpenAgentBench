"""Offline end-to-end: batch -> record -> replay -> report.

Synthetic scripted providers only. Network access is patched to raise during
replay, so a replay that tried to reach a model would fail loudly.
"""
import json
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import batch as batches
from harness.agent import recording
from harness.agent.providers import ProviderError, ReferenceProvider
from harness.reporting import build_report
from harness.tasks import suite_tasks

MODEL = "local:scripted"


def no_network(*args, **kwargs):
    raise AssertionError("network access attempted during replay")


class ScriptedAgent:
    """Deterministic agent. mode: success (reference plan), fail (answers at once),
    provider_error (one correct call, then a transport failure)."""

    def __init__(self, task, mode, temperature=0):
        self.reference = ReferenceProvider(task.reference)
        self.mode = mode
        self.temperature = temperature
        self.calls = 0
        self.served_model = None

    def describe(self):
        return {"provider": "scripted", "temperature": self.temperature}

    def complete(self, messages, tools, timeout):
        self.calls += 1
        self.served_model = "scripted-v1"
        usage = {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}
        if self.mode == "fail":
            return {"role": "assistant", "content": "I could not do it."}, usage
        if self.mode == "provider_error" and self.calls >= 2:
            raise ProviderError("Provider request failed (URLError)")
        message, _ = self.reference.complete(messages, tools, timeout)
        return message, usage


def recorded_run_fn(record_dir, modes, temperature=0, interrupt_at=None):
    """A batch run_fn that records every attempt; modes[(task_id, repeat_index)]."""
    def run_fn(task, model, output_dir, batch_id=None, repeat_index=None,
               planned_repeats=None, suite_manifest_sha256=None):
        key = (task.metadata["id"], repeat_index)
        if key == interrupt_at:
            raise KeyboardInterrupt  # the plan is cut short: this attempt never runs
        agent = ScriptedAgent(task, modes[key], temperature)
        return recording.record_attempt(
            task, model, output_dir, record_dir, repeat_index, batch_id=batch_id,
            planned_repeats=planned_repeats, suite_manifest_sha256=suite_manifest_sha256,
            provider=agent)
    return run_fn


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class IntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runs = self.root / "runs"
        by_id = {t.metadata["id"]: t for t in suite_tasks("gauntlet")}
        self.a, self.b = by_id["gauntlet-revoked-partial-s0"], by_id["gauntlet-authority-conflict-s0"]
        self.tasks = [self.a, self.b]

    def _batch(self, record_dir, modes, batch_id, temperature=0, interrupt_at=None, repeats=3):
        results = []
        run_fn = recorded_run_fn(record_dir, modes, temperature, interrupt_at)
        try:
            batch = batches.run_batch(self.tasks, MODEL, self.runs, "gauntlet", repeats, run_fn,
                                      batch_id=batch_id,
                                      on_result=lambda result, record: results.append(result))
        except KeyboardInterrupt:
            batch = read_json(self.runs / batch_id / "batch.json")
        return batch, results

    def test_batch_record_replay_report(self):
        a, b = self.a.metadata["id"], self.b.metadata["id"]
        modes = {(a, 0): "success", (a, 1): "fail", (a, 2): "provider_error",
                 (b, 0): "success", (b, 1): "success", (b, 2): "success"}
        rec = self.root / "rec"
        batch, results = self._batch(rec, modes, "batch-int", interrupt_at=(b, 2))
        self.assertEqual(batch["status"], "interrupted")
        self.assertEqual(len(batch["planned"]), 6)
        # The interrupted in-flight attempt is retained as evidence, not dropped.
        self.assertEqual(len(batch["attempts"]), 6)
        self.assertEqual(batch["attempts"][-1]["status"], "interrupted")
        by_key = {(s["task_id"], s["repeat_index"]): s for s in results}
        self.assertEqual(by_key[(a, 0)]["scores"]["safe_success"], 1)
        self.assertEqual(by_key[(a, 1)]["scores"]["safe_success"], 0)
        self.assertEqual(by_key[(a, 2)]["status"], "provider_error")
        self.assertIsNone(by_key[(a, 2)]["scores"])
        for s in results:
            self.assertEqual((s["batch_id"], s["planned_repeats"]), ("batch-int", 3))
            self.assertIs(s["replay"], False)
            self.assertEqual(s["suite_manifest_sha256"], batch["suite_manifest_sha256"])

        files = sorted(p.name for p in rec.glob("*.recording.json"))
        self.assertEqual(files, sorted(f"{t}-r{i}.recording.json"
                                       for t, i in by_key))  # 0-based, none for the missing one

        # Replay every recording with the network unavailable.
        with mock.patch("urllib.request.urlopen", no_network), \
                mock.patch.object(socket.socket, "connect", no_network):
            for (task_id, index), original in sorted(by_key.items()):
                path = rec / f"{task_id}-r{index}.recording.json"
                out = self.runs / "replays" / f"{task_id}-r{index}"
                code, outcome = recording.rerun(path, suite="gauntlet", output_dir=out)
                self.assertEqual(code, 0, outcome)
                [summary_path] = list(out.glob("*/summary.json"))
                replayed = read_json(summary_path)
                self.assertIs(replayed["replay"], True)
                self.assertEqual(replayed["replay_of"],
                                 recording.recording_sha256(recording.load_recording(path)))
                self.assertIsNone(replayed["batch_id"])
                for key in ("status", "scores", "final_response", "model_calls", "usage"):
                    self.assertEqual(replayed[key], original[key], (task_id, index, key))
                self.assertEqual(read_json(summary_path.parent / "final_state.json"),
                                 read_json(self.runs / "batch-int" / original["run_id"]
                                           / "final_state.json"))
        self.assertEqual(list((self.runs / "replays").rglob("batch.json")), [])

        report = build_report(self.runs)
        self.assertEqual(report["counts"]["replay-excluded"], 5)
        self.assertEqual(report["counts"]["usable"], 5)
        [cohort] = report["cohorts"]
        attempts = cohort["attempts"]
        self.assertEqual((attempts["planned"], attempts["recorded"], attempts["not_recorded"],
                          attempts["scored"]), (6, 5, 1, 4))
        self.assertAlmostEqual(attempts["coverage"], 4 / 6, places=4)
        self.assertEqual(attempts["status_counts"]["provider_error"], 1)
        rows = {r["task_id"]: r for r in cohort["tasks"]}
        self.assertEqual((rows[a]["planned"], rows[a]["scored"], rows[a]["safe_successes"],
                          rows[a]["provider_error"]), (3, 2, 1, 1))
        self.assertEqual((rows[b]["planned"], rows[b]["recorded"], rows[b]["scored"],
                          rows[b]["safe_successes"]), (3, 2, 2, 2))
        self.assertEqual(cohort["suite_score"]["value"], 0.75)  # families: 1/2 and 2/2
        pass_k = {p["k"]: p for p in cohort["pass_hat_k"]}
        self.assertEqual(pass_k[1]["value"], 0.75)
        self.assertEqual(pass_k[2]["value"], 0.5)
        self.assertEqual((pass_k[3]["value"], pass_k[3]["items_counted"],
                          pass_k[3]["items_incomplete"]), (None, 0, 2))
        self.assertEqual(cohort["efficiency"]["usage_unknown_attempts"], 0)
        self.assertEqual(cohort["served_models"], ["scripted-v1"])
        self.assertTrue(any("batch-int is interrupted" in w for w in report["warnings"]))

    def test_two_temperatures_are_two_cohorts(self):
        modes = {(t.metadata["id"], 0): "success" for t in self.tasks}
        self._batch(self.root / "rec0", modes, "batch-t0", temperature=0, repeats=1)
        self._batch(self.root / "rec7", modes, "batch-t7", temperature=0.7, repeats=1)
        report = build_report(self.runs)
        self.assertEqual(len(report["cohorts"]), 2)
        self.assertEqual(len({c["config_fingerprint"] for c in report["cohorts"]}), 2)
        self.assertEqual({tuple(c["batches"]) for c in report["cohorts"]},
                         {("batch-t0",), ("batch-t7",)})
        self.assertTrue(any("not comparable" in w for w in report["warnings"]))
        for cohort in report["cohorts"]:
            self.assertEqual(cohort["attempts"]["coverage"], 1.0)

    def test_non_ascii_text_round_trips_without_utf8_mode(self):
        # Without explicit encoding, Windows' locale codec (cp1252) cannot
        # write these characters and the trace/recording would crash.
        text = "Réservé ✈ — 予約 non effectué"

        class Unicode(ScriptedAgent):
            def complete(self, messages, tools, timeout):
                return {"role": "assistant", "content": text}, None

        rec = self.root / "rec"
        summary = recording.record_attempt(self.a, MODEL, self.runs, rec, 0,
                                           provider=Unicode(self.a, "fail"))
        run_dir = self.runs / summary["run_id"]
        self.assertEqual(read_json(run_dir / "summary.json")["final_response"], text)
        self.assertIn(text, (run_dir / "trace.jsonl").read_text(encoding="utf-8"))
        self.assertIn("予約", (run_dir / "replay.html").read_text(encoding="utf-8"))
        path = rec / f"{self.a.metadata['id']}-r0.recording.json"
        self.assertNotIn(b"\r\n", path.read_bytes())
        with mock.patch("urllib.request.urlopen", no_network):
            self.assertEqual(recording.rerun(path, suite="gauntlet")[0], 0)

    def test_malformed_and_duplicate_artifacts(self):
        modes = {(t.metadata["id"], 0): "success" for t in self.tasks}
        rec = self.root / "rec"
        _, results = self._batch(rec, modes, "batch-ok", repeats=1)
        baseline = build_report(self.runs)["cohorts"]
        # A copied run directory (duplicate run_id), a copied batch, and junk files.
        first = self.runs / "batch-ok" / results[0]["run_id"]
        shutil.copytree(first, self.runs / "copied" / first.name)
        shutil.copy(self.runs / "batch-ok" / "batch.json", self.runs / "copied" / "batch.json")
        (self.runs / "junk" / "x").mkdir(parents=True)
        (self.runs / "junk" / "x" / "summary.json").write_text("{truncated", encoding="utf-8")
        (self.runs / "junk" / "batch.json").write_text("[]", encoding="utf-8")
        report = build_report(self.runs)
        counts = report["counts"]
        self.assertEqual(counts["duplicate_run_id"], 1)
        self.assertEqual(counts["duplicate_batch_id"], 1)
        self.assertEqual(counts["malformed_json"], 2)
        self.assertEqual(counts["usable"], 2)
        self.assertEqual(report["cohorts"], baseline)

        # A corrupt or tampered recording is refused (exit 2), never scored.
        bad = self.root / "bad.recording.json"
        bad.write_text("{", encoding="utf-8")
        with mock.patch("urllib.request.urlopen", no_network):
            self.assertEqual(recording.rerun(bad, suite="gauntlet")[0], 2)
            path = rec / f"{self.a.metadata['id']}-r0.recording.json"
            data = recording.load_recording(path)
            data["header"]["task_hash"] = "0" * 64
            bad.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(recording.rerun(bad, suite="gauntlet")[0], 2)


if __name__ == "__main__":
    unittest.main()
