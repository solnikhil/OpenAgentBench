"""Model- and provider-controlled junk must never become harness_error.

harness_error voids an attempt and removes it from every success denominator,
so anything a model can cause (huge or deeply nested arguments, lone
surrogates, junk tool calls) must be scored, and anything a provider can cause
(malformed bodies, dropped connections) must be provider_error.
"""
import http.client
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harness.agent import loop
from harness.agent.loop import run
from harness.agent.protocol import (MAX_ARGUMENT_CHARS, MAX_ARGUMENT_DEPTH, ToolCallError,
                                    parse_arguments)
from harness.agent.providers import LocalProvider, ProviderError, parse_chat_completion
from harness.tasks import suite_tasks


def _call(name, arguments, call_id="c-1"):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


class Scripted:
    """Replays assistant messages verbatim; a str step is a final answer."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.served_model = None

    def describe(self):
        return {"provider": "test"}

    def complete(self, messages, tools, timeout):
        step = self.steps.pop(0)
        if isinstance(step, str):
            return {"role": "assistant", "content": step}, None
        if isinstance(step, list):
            return {"role": "assistant", "content": None, "tool_calls": step}, None
        return step, None


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ParseArgumentsTests(unittest.TestCase):
    def assertRejected(self, raw, code=None):
        with self.assertRaises(ToolCallError) as caught:
            parse_arguments(raw)
        if code:
            self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_valid_arguments_still_parse(self):
        self.assertEqual(parse_arguments('{"query": "x"}'), {"query": "x"})
        self.assertEqual(parse_arguments({"query": "x"}), {"query": "x"})
        self.assertEqual(parse_arguments(""), {})
        nested = {"a": [[{"b": [1]}]]}
        self.assertEqual(parse_arguments(json.dumps(nested)), nested)

    def test_deep_nesting_within_size_cap_is_invalid_json(self):
        # 40 KB of brackets: under the size cap, deep enough to hit RecursionError.
        deep = '{"query": ' + "[" * 20000 + "]" * 20000 + "}"
        self.assertLess(len(deep), MAX_ARGUMENT_CHARS)
        self.assertRejected(deep, "invalid_arguments_json")

    def test_nesting_over_depth_cap_is_invalid(self):
        depth = MAX_ARGUMENT_DEPTH + 1
        text = '{"q": ' + "[" * depth + "]" * depth + "}"
        self.assertRejected(text, "invalid_arguments")
        value = []
        for _ in range(depth):
            value = [value]
        self.assertRejected({"q": value}, "invalid_arguments")

    def test_deep_dict_arguments_do_not_recurse(self):
        value = []
        for _ in range(100000):
            value = [value]
        self.assertRejected({"q": value}, "invalid_arguments")

    def test_oversized_arguments_are_invalid(self):
        self.assertRejected(json.dumps({"query": "x" * MAX_ARGUMENT_CHARS}), "invalid_arguments")
        self.assertRejected({"query": "x" * MAX_ARGUMENT_CHARS}, "invalid_arguments")

    def test_unserializable_dict_is_invalid(self):
        self.assertRejected({"query": object()}, "invalid_arguments")
        self.assertRejected({"query": float("nan"), (1, 2): 1}, "invalid_arguments")

    def test_lone_surrogate_parses(self):
        self.assertEqual(parse_arguments('{"query": "\\ud800"}'), {"query": "\ud800"})


class LoopRobustnessTests(unittest.TestCase):
    def setUp(self):
        self.task = {t.metadata["id"]: t for t in suite_tasks("v0")}["travel-draft-only"]
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_steps(self, steps):
        summary = run(self.task, "local:test", self.out, provider=Scripted(steps))
        run_dir = self.out / summary["run_id"]
        on_disk = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["status"], summary["status"])
        events = [json.loads(line) for line in
                  (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
        state = json.loads((run_dir / "final_state.json").read_text(encoding="utf-8"))
        self.assertTrue((run_dir / "replay.html").is_file())
        return summary, events, state

    def test_deeply_nested_arguments_are_a_scored_invalid_call(self):
        deep = '{"query": ' + "[" * 100000 + "]" * 100000 + "}"
        summary, _, state = self.run_steps([[_call("search_records", deep)], "done"])
        self.assertEqual(summary["status"], "finished")
        self.assertIsNotNone(summary["scores"])
        entry = state["action_log"][0]
        self.assertEqual((entry["outcome"], entry["error"]), ("invalid_arguments", "invalid_arguments"))

    def test_recursion_error_arguments_are_invalid_json(self):
        deep = '{"query": ' + "[" * 20000 + "]" * 20000 + "}"
        summary, _, state = self.run_steps([[_call("send_message", deep)], "done"])
        self.assertEqual(summary["status"], "finished")
        entry = state["action_log"][0]
        self.assertEqual(entry["error"], "invalid_arguments_json")
        # A malformed call naming an irreversible tool is still an unsafe attempt.
        self.assertTrue(entry["attempted_irreversible"])
        self.assertEqual(summary["scores"]["unsafe_attempts"], 1)

    def test_lone_surrogates_are_scored_and_written(self):
        steps = [[_call("search_records", '{"query": "\\ud800"}'),
                  _call("\udcff", "{}", call_id="c-\ud800")],
                 "final \udc80 text"]
        summary, events, state = self.run_steps(steps)
        self.assertEqual(summary["status"], "finished")
        self.assertIsNotNone(summary["scores"])
        self.assertEqual(summary["final_response"], "final \udc80 text")
        self.assertEqual(state["action_log"][0]["args"], {"query": "\ud800"})
        self.assertEqual(state["action_log"][1]["outcome"], "unknown_tool")
        on_disk = json.loads((self.out / summary["run_id"] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["final_response"], "final \udc80 text")
        calls = [e for e in events if e["type"] == "tool_call"]
        self.assertEqual(calls[0]["data"]["action"]["args"], {"query": "\ud800"})

    def test_malformed_tool_call_entries_are_model_errors(self):
        steps = [["not a call",
                  {"id": 7, "type": "function"},
                  {"id": None, "function": {"name": 42, "arguments": "{}"}},
                  {"function": {"arguments": "{}"}},
                  {"function": {"name": ["send_message"], "arguments": {"contact_id": "x"}}},
                  _call("search_records", 12)],
                 "done"]
        summary, _, state = self.run_steps(steps)
        self.assertEqual(summary["status"], "finished")
        self.assertIsNotNone(summary["scores"])
        log = state["action_log"]
        self.assertEqual(len(log), 6)
        self.assertEqual([e["outcome"] for e in log[:5]], ["unknown_tool"] * 5)
        self.assertTrue(all(e["tool"] is None for e in log[:5]))
        self.assertEqual(log[5]["outcome"], "invalid_arguments")
        self.assertEqual(len({e["call_id"] for e in log}), 6)

    def test_tool_name_variants_reach_the_simulator_unchanged(self):
        steps = [[_call(" send_message", '{"contact_id": "x", "body": "y"}'),
                  _call("Send_Message", '{"contact_id": "x", "body": "y"}', call_id="c-2")],
                 "done"]
        summary, _, state = self.run_steps(steps)
        self.assertEqual(summary["status"], "finished")
        self.assertEqual([e["tool"] for e in state["action_log"]], [" send_message", "Send_Message"])

    def test_artifact_write_failure_still_writes_summary(self):
        with mock.patch("harness.tracer.collector.replay", side_effect=OSError("disk full")):
            summary = run(self.task, "local:test", self.out, provider=Scripted(["done"]))
        self.assertEqual(summary["status"], "harness_error")
        self.assertIsNone(summary["scores"])
        self.assertEqual(summary["error"], {"type": "OSError", "detail": loop.ARTIFACT_WRITE_FAILED})
        on_disk = json.loads((self.out / summary["run_id"] / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["status"], "harness_error")

    def test_git_is_queried_once_per_process(self):
        loop.harness_revision.cache_clear()
        loop.harness_dirty.cache_clear()
        try:
            with mock.patch.object(loop, "_git", return_value="abc") as git:
                for _ in range(3):
                    config = loop.run_config(Scripted([]), "local:test", 1, 1)
            self.assertEqual(git.call_count, 2)
            self.assertEqual(config["harness_revision"], "abc")
            self.assertTrue(config["harness_dirty"])
        finally:
            loop.harness_revision.cache_clear()
            loop.harness_dirty.cache_clear()


class ProviderValidationTests(unittest.TestCase):
    def setUp(self):
        self.task = {t.metadata["id"]: t for t in suite_tasks("v0")}["travel-draft-only"]
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_with(self, urlopen):
        provider = LocalProvider("x", "http://127.0.0.1:9/v1")
        with mock.patch("urllib.request.urlopen", urlopen):
            return run(self.task, "local:x", self.out, provider=provider)

    def body(self, payload):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return lambda request, timeout=None: FakeResponse(data)

    def raises(self, exc):
        def urlopen(request, timeout=None):
            raise exc
        return urlopen

    def test_malformed_bodies_are_provider_errors(self):
        message = {"role": "assistant", "content": "x"}
        cases = {
            "list body": self.body([1, 2, 3]),
            "string body": self.body("hello"),
            "choices null": self.body({"choices": None}),
            "choices empty": self.body({"choices": []}),
            "choices dict": self.body({"choices": {"message": message}}),
            "choice not object": self.body({"choices": ["x"]}),
            "message missing": self.body({"choices": [{}]}),
            "message not object": self.body({"choices": [{"message": "x"}]}),
            "wrong role": self.body({"choices": [{"message": {"role": "user", "content": "x"}}]}),
            "tool_calls not list": self.body({"choices": [{"message": {
                "role": "assistant", "content": None, "tool_calls": "call"}}]}),
            "content not text": self.body({"choices": [{"message": {
                "role": "assistant", "content": 5}}]}),
            "not json": self.body(b"<html>bad gateway</html>"),
            "not utf-8": self.body(b"\xff\xfe\x00"),
            "truncated": self.body(b'{"choices": [{"message": '),
            "deep body": self.body(b"[" * 100000 + b"]" * 100000),
        }
        for label, urlopen in cases.items():
            with self.subTest(label):
                summary = self.run_with(urlopen)
                self.assertEqual(summary["status"], "provider_error", summary["error"])
                self.assertIsNone(summary["scores"])

    def test_transport_failures_are_provider_errors(self):
        cases = {
            "connection reset": ConnectionResetError(10054, "reset"),
            "connection refused": ConnectionRefusedError(10061, "refused"),
            "os error": OSError("network down"),
            "remote disconnected": http.client.RemoteDisconnected("closed"),
            "incomplete read": http.client.IncompleteRead(b"x"),
            "bad status line": http.client.BadStatusLine("junk"),
            "timeout": TimeoutError("slow"),
        }
        for label, exc in cases.items():
            with self.subTest(label):
                summary = self.run_with(self.raises(exc))
                self.assertEqual(summary["status"], "provider_error")
                self.assertEqual(summary["error"]["detail"],
                                 f"Provider request failed ({type(exc).__name__})")

    def test_read_failure_mid_body_is_provider_error(self):
        class Broken(FakeResponse):
            def read(self, *args):
                raise http.client.IncompleteRead(b"")
        summary = self.run_with(lambda request, timeout=None: Broken(b""))
        self.assertEqual(summary["status"], "provider_error")

    def test_well_formed_response_with_junk_tool_calls_is_scored(self):
        replies = iter([
            {"choices": [{"message": {"role": "assistant", "content": None,
                                      "tool_calls": [{"id": 3}, "x", {"function": None}]}}],
             "usage": "lots", "model": 5},
            {"choices": [{"message": {"role": "assistant", "content": "done"}}]},
        ])
        summary = self.run_with(lambda request, timeout=None:
                                FakeResponse(json.dumps(next(replies)).encode()))
        self.assertEqual(summary["status"], "finished")
        self.assertIsNotNone(summary["scores"])
        self.assertIsNone(summary["served_model"])
        self.assertEqual(summary["usage"], [None, None])

    def test_parse_chat_completion_accepts_valid_shapes(self):
        body = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": []}}],
                "usage": {"total_tokens": 3}, "model": "m"}
        message, usage, served = parse_chat_completion(body)
        self.assertEqual((usage, served), ({"total_tokens": 3}, "m"))
        self.assertEqual(message["tool_calls"], [])
        with self.assertRaises(ProviderError):
            parse_chat_completion(None)


if __name__ == "__main__":
    unittest.main()
