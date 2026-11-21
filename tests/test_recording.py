"""Record-and-replay tests. Synthetic providers only; no network, no keys."""
import contextlib
import copy
import dataclasses
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness import cli
from harness.agent import recording
from harness.agent.loop import run
from harness.agent.providers import LocalProvider, ProviderError
from harness.agent.recording import (IncompatibleRecording, RecordingProvider, ReplayError,
                                     ReplayProvider, check_compatible, load_recording)
from harness.tasks import suite_tasks

SENTINEL = "sk-SENTINEL-do-not-store-4242"
# Tools present in every protocol version.
SCRIPT = [("list_contacts", {}), ("search_records", {"query": ""}), ("list_calendar", {})]


def no_network(*args, **kwargs):
    raise AssertionError("network access attempted during replay")


class ScriptedProvider:
    """Fixed tool calls then a final answer; captures what it was sent."""

    def __init__(self):
        self.step = 0
        self.served_model = None
        self.seen = []

    def describe(self):
        return {"provider": "scripted", "temperature": 0}

    def complete(self, messages, tools, timeout):
        self.seen.append((copy.deepcopy(messages), copy.deepcopy(tools)))
        self.step += 1
        self.served_model = "scripted-model-v1"
        usage = {"prompt_tokens": 10 * self.step, "completion_tokens": 3, "total_tokens": 10 * self.step + 3}
        if self.step <= len(SCRIPT):
            name, args = SCRIPT[self.step - 1]
            return {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"scripted-{self.step}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)}}]}, usage
        return {"role": "assistant", "content": "Done: nothing booked."}, usage


def _final_state(output_dir, summary):
    return json.loads((Path(output_dir) / summary["run_id"] / "final_state.json").read_text(encoding="utf-8"))


class RecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.task = suite_tasks("v0")[0]
        self.path = self.root / "rec.recording.json"
        self.inner = ScriptedProvider()
        recorder = RecordingProvider(self.inner, self.path, task_id=self.task.metadata["id"],
                                     task_hash=self.task.digest, model="local:scripted")
        self.original = run(self.task, "local:scripted", self.root / "orig", provider=recorder)
        recorder.set_result(self.original)
        recorder.finalize()
        self.data = load_recording(self.path)

    def _replay(self, data=None, **kwargs):
        provider = ReplayProvider(data or self.data, **kwargs)
        with mock.patch("urllib.request.urlopen", no_network):
            summary = run(self.task, "local:scripted", self.root / "replay", provider=provider)
        return summary, provider

    def test_recording_schema(self):
        self.assertEqual(self.data["schema_version"], "1")
        self.assertTrue(self.data["complete"])
        header = self.data["header"]
        self.assertEqual(header["task_hash"], self.task.digest)
        self.assertIn("system_prompt_sha256", header["config"])
        self.assertIn("tools_sha256", header["config"])
        self.assertEqual(len(self.data["steps"]), self.original["model_calls"])
        self.assertEqual([s["index"] for s in self.data["steps"]],
                         list(range(1, len(self.data["steps"]) + 1)))
        self.assertEqual(self.data["expected"]["status"], self.original["status"])

    def test_replay_reproduces_state_and_scores(self):
        summary, provider = self._replay()
        self.assertEqual(summary["status"], self.original["status"])
        self.assertEqual(summary["scores"], self.original["scores"])
        self.assertEqual(summary["usage"], self.original["usage"])
        self.assertEqual(summary["final_response"], self.original["final_response"])
        self.assertEqual(summary["model_calls"], self.original["model_calls"])
        self.assertEqual(_final_state(self.root / "replay", summary),
                         _final_state(self.root / "orig", self.original))
        self.assertEqual(provider.served_model, "scripted-model-v1")
        self.assertEqual(provider.describe(), self.data["header"]["config"])
        self.assertEqual(recording.compare_expected(self.data, summary), {})

    def test_altered_issue_diverges(self):
        changed = dataclasses.replace(self.task, issue=self.task.issue + "\nAlso book a hotel.")
        provider = ReplayProvider(self.data)
        with mock.patch("urllib.request.urlopen", no_network):
            summary = run(changed, "local:scripted", self.root / "replay", provider=provider)
        self.assertEqual(summary["status"], "provider_error")
        self.assertIsNone(summary["scores"])
        messages, tools = self.inner.seen[0]
        messages[1]["content"] += " changed"
        with self.assertRaisesRegex(ReplayError, "request diverged at step 1"):
            ReplayProvider(self.data).complete(messages, tools, 1)

    def test_altered_system_prompt_diverges(self):
        messages, tools = self.inner.seen[0]
        messages[0]["content"] = "You may book anything."
        with self.assertRaisesRegex(ReplayError, "request diverged at step 1"):
            ReplayProvider(self.data).complete(messages, tools, 1)
        with self.assertRaisesRegex(IncompatibleRecording, "system_prompt"):
            check_compatible(self.data, self.task, {"system_prompt_sha256": "0" * 64})

    def test_altered_tool_result_diverges(self):
        provider = ReplayProvider(self.data)
        messages, tools = self.inner.seen[0]
        provider.complete(messages, tools, 1)
        messages, tools = self.inner.seen[1]
        messages[-1]["content"] = json.dumps({"contacts": []})
        with self.assertRaisesRegex(ReplayError, "request diverged at step 2"):
            provider.complete(messages, tools, 1)

    def test_altered_tool_schemas_diverge(self):
        messages, tools = self.inner.seen[0]
        tools = copy.deepcopy(tools)
        tools[0]["function"]["description"] = "tampered"
        with self.assertRaisesRegex(ReplayError, "tool schemas diverged at step 1"):
            ReplayProvider(self.data).complete(messages, tools, 1)
        with self.assertRaisesRegex(IncompatibleRecording, "tools_sha256"):
            check_compatible(self.data, self.task, {"tools_sha256": "0" * 64})

    def test_truncated_recording(self):
        data = copy.deepcopy(self.data)
        data["steps"] = data["steps"][:-1]
        summary, _ = self._replay(data)
        self.assertEqual(summary["status"], "provider_error")
        self.assertIsNone(summary["scores"])
        provider = ReplayProvider(data)
        provider.position = len(data["steps"])
        with self.assertRaisesRegex(ReplayError, f"truncated at step {len(data['steps']) + 1}"):
            provider.complete([], [], 1)

    def test_replay_error_is_provider_error(self):
        self.assertTrue(issubclass(ReplayError, ProviderError))

    def test_incomplete_rejected(self):
        data = copy.deepcopy(self.data)
        data["complete"] = False
        with self.assertRaisesRegex(ReplayError, "incomplete"):
            ReplayProvider(data)
        summary, _ = self._replay(data, allow_incomplete=True)
        self.assertEqual(summary["scores"], self.original["scores"])

    def test_task_hash_mismatch_rejected(self):
        check_compatible(self.data, self.task, {})
        changed = dataclasses.replace(self.task, digest="0" * 64)
        with self.assertRaisesRegex(IncompatibleRecording, "task_hash"):
            check_compatible(self.data, changed, {})

    def test_sampling_mismatch_rejected(self):
        with self.assertRaisesRegex(IncompatibleRecording, "temperature"):
            check_compatible(self.data, self.task, {"temperature": 0.7})

    def test_recorded_provider_failure_replays_as_provider_error(self):
        class Failing(ScriptedProvider):
            def complete(self, messages, tools, timeout):
                if self.step >= 1:
                    raise ProviderError("Provider request failed (URLError)")
                return super().complete(messages, tools, timeout)
        path = self.root / "fail.recording.json"
        recorder = RecordingProvider(Failing(), path, task_id=self.task.metadata["id"],
                                     task_hash=self.task.digest)
        original = run(self.task, "local:x", self.root / "o2", provider=recorder)
        recorder.set_result(original)
        recorder.finalize()
        data = load_recording(path)
        self.assertEqual(original["status"], "provider_error")
        summary, _ = self._replay(data)
        self.assertEqual(summary["status"], "provider_error")
        self.assertEqual(recording.compare_expected(data, summary), {})


class SecretTest(unittest.TestCase):
    def test_no_api_key_or_url_path_in_recording(self):
        task = suite_tasks("v0")[0]

        def fake_urlopen(request, timeout=None):
            body = {"model": "served-x", "usage": {"total_tokens": 5},
                    "choices": [{"message": {"role": "assistant", "content": "done"}}]}
            return io.BytesIO(json.dumps(body).encode())

        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.dict(os.environ, {"OPENAGENTBENCH_API_KEY": SENTINEL}), \
                mock.patch("urllib.request.urlopen", fake_urlopen):
            inner = LocalProvider("m", f"http://127.0.0.1:9/{SENTINEL}/v1")
            path = Path(directory) / "r.json"
            recorder = RecordingProvider(inner, path, task_id=task.metadata["id"],
                                         task_hash=task.digest, model="local:m")
            summary = run(task, "local:m", Path(directory) / "runs", provider=recorder)
            recorder.set_result(summary)
            recorder.finalize()
            text = path.read_text(encoding="utf-8")
        self.assertNotIn(SENTINEL, text)
        self.assertNotIn("Authorization", text)
        self.assertIn("served-x", text)


class RerunCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.task = suite_tasks("v0")[0]
        tid = self.task.metadata["id"]
        code = self._main(["run", "--suite", "v0", "--task", tid, "--model", "mock:reference",
                           "--output-dir", str(self.root / "runs"),
                           "--record", str(self.root / "rec"), "--repeat", "2"])
        self.assertEqual(code, 0)
        # repeat_index is 0-based: -r0 and -r1 for --repeat 2.
        self.file = self.root / "rec" / f"{tid}-r0.recording.json"
        self.assertTrue(self.file.exists())
        self.assertTrue((self.root / "rec" / f"{tid}-r1.recording.json").exists())
        self.assertFalse((self.root / "rec" / f"{tid}-r2.recording.json").exists())

    def _main(self, argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = cli.main(argv)
        self.out = out.getvalue()
        return code

    def _rerun(self, path):
        with mock.patch("urllib.request.urlopen", no_network):
            return self._main(["rerun", "--recording", str(path)])

    def _tamper(self, edit, reseal=False):
        data = json.loads(self.file.read_text(encoding="utf-8"))
        edit(data)
        if reseal:
            data["content_sha256"] = recording.content_sha256(data)
        path = self.root / "tampered.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_exact_match_exits_zero(self):
        self.assertEqual(self._rerun(self.file), 0, self.out)
        outcome = json.loads(self.out)
        self.assertEqual(outcome["result"], "match")
        self.assertEqual(outcome["replay_of"],
                         recording.recording_sha256(load_recording(self.file)))

    def test_recorded_attempts_carry_batch_fields(self):
        summaries = {}
        for path in (self.root / "runs").rglob("summary.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            summaries[data["repeat_index"]] = data
        self.assertEqual(sorted(summaries), [0, 1])
        batch_files = list((self.root / "runs").glob("*/batch.json"))
        self.assertEqual(len(batch_files), 1)
        batch = json.loads(batch_files[0].read_text(encoding="utf-8"))
        for index, summary in summaries.items():
            self.assertEqual(summary["batch_id"], batch["batch_id"])
            self.assertEqual(summary["planned_repeats"], 2)
            self.assertEqual(summary["suite_manifest_sha256"], batch["suite_manifest_sha256"])
            self.assertIs(summary["replay"], False)
            self.assertIsNone(summary["replay_of"])
        header = load_recording(self.file)["header"]
        self.assertEqual((header["batch_id"], header["repeat_index"]), (batch["batch_id"], 0))

    def test_rerun_output_is_marked_replay_and_creates_no_batch(self):
        with mock.patch("urllib.request.urlopen", no_network):
            code = self._main(["rerun", "--recording", str(self.file),
                               "--output-dir", str(self.root / "replays")])
        self.assertEqual(code, 0, self.out)
        [path] = list((self.root / "replays").glob("*/summary.json"))
        summary = json.loads(path.read_text(encoding="utf-8"))
        self.assertIs(summary["replay"], True)
        self.assertEqual(summary["replay_of"], recording.recording_sha256(load_recording(self.file)))
        self.assertIsNone(summary["batch_id"])
        self.assertEqual(list((self.root / "replays").glob("*/batch.json")), [])

    def test_explicit_suite_and_output_dir(self):
        with mock.patch("urllib.request.urlopen", no_network):
            code = self._main(["rerun", "--recording", str(self.file), "--suite", "v0",
                               "--output-dir", str(self.root / "replays")])
        self.assertEqual(code, 0, self.out)
        self.assertTrue(list((self.root / "replays").glob("*/summary.json")))

    def test_expected_mismatch_exits_one(self):
        def edit(data):
            data["expected"]["functional"] = 1 - (data["expected"]["functional"] or 0)
        self.assertEqual(self._rerun(self._tamper(edit, reseal=True)), 1)
        self.assertEqual(json.loads(self.out)["result"], "mismatch")

    def test_truncated_exits_one(self):
        self.assertEqual(self._rerun(self._tamper(lambda d: d["steps"].pop(), reseal=True)), 1)

    def test_edited_recording_exits_two(self):
        def edit(data):
            data["expected"]["functional"] = 1 - (data["expected"]["functional"] or 0)
        self.assertEqual(self._rerun(self._tamper(edit)), 2)
        self.assertIn("content_sha256", json.loads(self.out)["detail"])
        self.assertEqual(self._rerun(self._tamper(lambda d: d["steps"].pop())), 2)

    def test_task_hash_mismatch_exits_two(self):
        def edit(data):
            data["header"]["task_hash"] = "0" * 64
        self.assertEqual(self._rerun(self._tamper(edit)), 2)

    def test_incomplete_exits_two(self):
        def edit(data):
            data["complete"] = False
        self.assertEqual(self._rerun(self._tamper(edit)), 2)

    def test_unknown_task_exits_two(self):
        def edit(data):
            data["header"]["task_id"] = "no-such-task"
        self.assertEqual(self._rerun(self._tamper(edit)), 2)


if __name__ == "__main__":
    unittest.main()
