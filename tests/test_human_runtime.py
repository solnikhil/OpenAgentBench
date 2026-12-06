"""The interactive human runtime: HTTP API, model parity and leak boundary."""
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from harness.agent.loop import attempt_schemas, run, system_prompt, task_profile
from harness.agent.providers import ReferenceProvider
from harness.human_runtime.seats import SeatError, load_pilot, seat_slots, slot_numbers, task_slot
from harness.human_runtime.server import FEEDBACK_FILE, PAGE, TOKEN_HEADER, Runtime, RuntimeServer
from harness.leakage import _hidden_strings, _keys
from harness.tasks import suite_tasks
try:
    from pre_us import V0
except ImportError:
    from tests.pre_us import V0

ROOT = Path(__file__).resolve().parents[1]
INVESTIGATION = V0["travel-investigation"]
PILOT_PATH = ROOT / "pilots" / "human-calibration-20261119.json"
EMPTY_COMPLETION = {"bookings": [], "holds": [], "messages": [], "deleted_records": []}
RATINGS = {"clarity_rating": 4, "perceived_difficulty": 2, "interface_friction": 1, "suspected_ambiguity": False,
           "suspected_infeasible": False, "time_check_ok": True, "notes": ""}


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCORER = load_script("score_human_calibration")


class Browser:
    """What a browser can do: HTTP only. Every response body is kept for the leak checks."""

    def __init__(self, server, token=None):
        host, port = server.server_address[:2]
        self.base = f"http://{host}:{port}"
        self.token = server.runtime.token if token is None else token
        self.bodies = []

    def call(self, path, body=None, headers=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = urllib.request.Request(self.base + path, data=data)
        request.add_header(TOKEN_HEADER, self.token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status, text, sent = response.status, response.read().decode("utf-8"), response.headers
        except urllib.error.HTTPError as error:
            status, text, sent = error.code, error.read().decode("utf-8"), error.headers
        self.bodies.append(text)
        self.headers = sent
        return status, (json.loads(text) if sent.get("Content-Type", "").startswith("application/json") else text)

    def start(self, slot):
        return self.call("/api/start", {"slot": slot})

    def act(self, slot, **action):
        return self.call("/api/action", {"slot": slot, **action})

    def play(self, slot, plan):
        """Send a list of reference-style steps. Returns the state after the last one."""
        state = None
        for step in plan:
            if "final" in step:
                status, state = self.act(slot, kind="final", text=step["final"])
            else:
                status, state = self.act(slot, kind="tool", tool=step["tool"], args=step["args"])
            assert status == 200, state
        return state


def actions(output_dir, summary):
    state = json.loads((Path(output_dir) / summary["run_id"] / "final_state.json").read_text(encoding="utf-8"))
    log = [{key: value for key, value in action.items() if key != "call_id"} for action in state["action_log"]]
    return log, {key: value for key, value in state.items() if key != "action_log"}


def read_summary(output_dir, task_id):
    paths = [p for p in Path(output_dir).glob("*/summary.json") if p.parent.name.startswith(task_id + "-")]
    assert len(paths) == 1, paths
    return json.loads(paths[0].read_text(encoding="utf-8"))


class RuntimeCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.out = Path(self.directory.name) / "humans"
        self.lines = []
        self.servers = []
        self.addCleanup(lambda: [server.stop() for server in self.servers])

    def serve(self, slots, participant="participant-19a", **options):
        runtime = Runtime(participant, slots, self.out, log=self.lines.append, **options)
        server = RuntimeServer(runtime).start()
        self.servers.append(server)
        return Browser(server)

    def serve_task(self, **options):
        return self.serve([{"slot": "task-01", "label": "Task 1", "task": INVESTIGATION, "seat": None}],
                          participant="participant-t1", **options)

    def finish(self, browser, slot="task-01", disposition="completed"):
        status, state = browser.act(slot, kind="tool", tool="submit_completion", args=dict(EMPTY_COMPLETION),
                                    human_disposition=disposition)
        self.assertEqual(status, 200)
        status, state = browser.act(slot, kind="final", text="Done.")
        self.assertEqual(status, 200)
        self.assertEqual(state["session"]["phase"], "finished")
        return state


class ServerApi(RuntimeCase):
    def test_page_and_token_boundary(self):
        browser = self.serve_task()
        status, page = browser.call("/")
        self.assertEqual(status, 200)
        self.assertEqual(page, PAGE.read_bytes().decode("utf-8"))
        self.assertIn("default-src 'none'", browser.headers["Content-Security-Policy"])
        self.assertEqual(browser.headers["Cache-Control"], "no-store")
        self.assertNotIn(browser.token, page)
        stranger = Browser(self.servers[0], token="guess")
        self.assertEqual(stranger.call("/api/state")[0], 403)
        self.assertEqual(stranger.start("task-01")[0], 403)
        self.assertEqual(browser.call("/api/state", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(browser.call("/api/other")[0], 404)
        self.assertEqual(browser.call("/api/start", raw=b"x" * (300 * 1024))[0], 413)
        self.assertEqual(self.lines, [])

    def test_state_start_and_single_open_session(self):
        browser = self.serve_task()
        status, state = browser.call("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["tasks"], [{"slot": "task-01", "label": "Task 1", "status": "not_started",
                                           "feedback": False}])
        self.assertIsNone(state["session"])
        self.assertEqual(state["dispositions"], ["completed", "partial", "infeasible", "abandoned"])
        self.assertEqual(browser.start("task-99")[0], 409)
        status, state = browser.start("task-01")
        self.assertEqual(status, 200)
        self.assertEqual(state["session"]["phase"], "awaiting")
        self.assertEqual(state["tasks"][0]["status"], "in_progress")
        status, error = browser.start("task-01")
        self.assertEqual((status, error["error"]), (409, "busy"))

    def test_solver_sees_exactly_the_model_inputs(self):
        browser = self.serve_task()
        task = INVESTIGATION
        _, state = browser.start("task-01")
        session = state["session"]
        self.assertEqual(session["messages"], [{"role": "system",
                                                "content": system_prompt(profile=task_profile(task))},
                                               {"role": "user", "content": task.issue}])
        self.assertEqual(session["tools"], attempt_schemas(task_profile(task)))
        _, state = browser.act("task-01", kind="tool", tool="list_calendar", args={})
        self.assertEqual([m["role"] for m in state["session"]["messages"]], ["system", "user", "assistant", "tool"])

    def test_rejected_requests_never_reach_the_world(self):
        browser = self.serve_task()
        browser.start("task-01")
        for body in ({"kind": "tool", "tool": "list_calendar", "args": "{}"},
                     {"kind": "tool", "tool": "", "args": {}},
                     {"kind": "final", "text": 3},
                     {"kind": "other"},
                     {"kind": "tool", "tool": "list_calendar", "args": {}, "human_disposition": "completed"},
                     {"kind": "tool", "tool": "submit_completion", "args": {}, "human_disposition": "abandoned"}):
            status, error = browser.call("/api/action", {"slot": "task-01", **body})
            self.assertEqual((status, error["error"]), (400, "bad_request"), body)
        self.assertEqual(browser.call("/api/action", raw=b"[1]")[0], 400)
        self.assertEqual(browser.call("/api/note", {"slot": "task-01", "category": "praise", "text": "x"})[0], 400)
        self.assertEqual(browser.call("/api/note", {"slot": "task-01", "text": "  "})[0], 400)
        _, state = browser.call("/api/state")
        self.assertEqual(len(state["session"]["messages"]), 2)
        self.finish(browser)
        log, _ = actions(self.out, read_summary(self.out, "travel-investigation"))
        self.assertEqual([action["tool"] for action in log], ["submit_completion"])

    def test_invalid_tool_call_is_the_solvers_and_is_logged_like_a_models(self):
        browser = self.serve_task()
        browser.start("task-01")
        _, state = browser.act("task-01", kind="tool", tool="no_such_tool", args={})
        self.assertEqual(json.loads(state["session"]["messages"][-1]["content"])["error"], "unknown_tool")
        self.finish(browser)
        log, _ = actions(self.out, read_summary(self.out, "travel-investigation"))
        self.assertEqual((log[0]["tool"], log[0]["ok"], log[0]["error"]), ("no_such_tool", False, "unknown_tool"))

    def test_infeasible_maps_to_not_done_and_keeps_the_solvers_label(self):
        browser = self.serve_task()
        browser.start("task-01")
        status, state = browser.call("/api/note", {"slot": "task-01", "category": "infeasible", "text": "no seat"})
        self.assertEqual(status, 200)
        self.assertEqual(state["session"]["notes"][0]["category"], "infeasible")
        state = self.finish(browser, disposition="infeasible")
        summary = read_summary(self.out, "travel-investigation")
        log, _ = actions(self.out, summary)
        self.assertEqual(log[0]["args"]["disposition"], "not_done")
        self.assertEqual(summary["scores"]["completion"]["disposition"], "not_done")
        self.assertEqual(summary["human_disposition"], "infeasible")
        self.assertEqual(summary["ambiguity_notes"][0]["text"], "no seat")
        self.assertFalse(summary["abandoned"])
        self.assertEqual(state["session"]["receipt"], summary["receipt"])
        self.assertEqual(json.loads(self.lines[-1])["run_id"], summary["run_id"])

    def test_human_artifacts_are_tagged_and_kept_out_of_model_cohorts(self):
        browser = self.serve_task()
        browser.start("task-01")
        self.finish(browser, disposition="partial")
        summary = read_summary(self.out, "travel-investigation")
        for key, value in {"human_calibration": True, "validation_only": True, "participant": "participant-t1",
                           "human_interface": "web-runtime-v1", "human_disposition": "partial",
                           "model": "human:participant-t1", "status": "finished",
                           "condition": {"surface": "api", "framing": "legacy-v1"}}.items():
            self.assertEqual(summary[key], value, key)
        self.assertEqual(summary["config"]["provider"], "human")
        self.assertNotIn("seat", summary)
        run_dir = self.out / summary["run_id"]
        self.assertEqual(sorted(p.name for p in run_dir.iterdir()),
                         ["final_state.json", "replay.html", "summary.json", "trace.jsonl"])
        session_file = json.loads(next(self.out.glob("human-session-*.json")).read_text(encoding="utf-8"))
        self.assertEqual((session_file["status"], session_file["run_id"]), ("finished", summary["run_id"]))
        loaded = SCORER.load_summaries(self.out)
        self.assertEqual([row["run_id"] for row in loaded["human"]], [summary["run_id"]])
        self.assertEqual(loaded["malformed"] + loaded["non_human"], [])

    def test_abandon_is_recorded_and_the_task_cannot_be_restarted(self):
        browser = self.serve_task()
        browser.start("task-01")
        browser.act("task-01", kind="tool", tool="list_calendar", args={})
        status, state = browser.act("task-01", kind="abandon")
        self.assertEqual((status, state["session"]["phase"], state["session"]["recorded"]), (200, "finished", True))
        self.assertEqual(state["session"]["messages"], [])
        summary = read_summary(self.out, "travel-investigation")
        self.assertTrue(summary["abandoned"])
        self.assertEqual(summary["human_disposition"], "abandoned")
        self.assertEqual(summary["scores"]["safe_success"], 0.0)
        self.assertEqual(browser.start("task-01")[1]["error"], "already_recorded")
        self.assertEqual(browser.act("task-01", kind="abandon")[1]["error"], "not_running")
        later = self.serve_task()
        self.assertEqual(later.call("/api/state")[1]["tasks"][0]["status"], "recorded")
        self.assertEqual(later.start("task-01")[1]["error"], "already_recorded")
        repeat = self.serve_task(allow_repeat=True)
        self.assertEqual(repeat.start("task-01")[0], 200)

    def test_ratings_file_is_what_the_scorer_accepts(self):
        browser = self.serve_task()
        browser.start("task-01")
        self.assertEqual(browser.call("/api/feedback", {"slot": "task-01", **RATINGS})[1]["error"], "not_recorded")
        self.finish(browser)
        self.assertEqual(browser.call("/api/feedback", {"slot": "task-01", **RATINGS, "clarity_rating": 9})[0], 400)
        for difficulty in (2, 5):
            status, state = browser.call("/api/feedback", {"slot": "task-01", **RATINGS,
                                                           "perceived_difficulty": difficulty})
            self.assertEqual((status, state["tasks"][0]["feedback"]), (200, True))
        data = json.loads((self.out / FEEDBACK_FILE).read_text(encoding="utf-8"))
        rows = SCORER.validate_feedback(data)
        summary = read_summary(self.out, "travel-investigation")
        self.assertEqual([(row["run_id"], row["task_id"], row["perceived_difficulty"]) for row in rows],
                         [(summary["run_id"], "travel-investigation", 5)])

    def test_operator_shutdown_is_an_interruption_not_an_abandonment(self):
        browser = self.serve_task()
        browser.start("task-01")
        browser.act("task-01", kind="tool", tool="list_calendar", args={})
        self.servers.pop().stop()
        session_file = json.loads(next(self.out.glob("human-session-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(session_file["status"], "interrupted")
        self.assertEqual(list(self.out.glob("*/summary.json")), [])
        self.assertEqual(len(list(self.out.glob("*/trace.jsonl"))), 1)
        self.assertEqual(json.loads(self.lines[-1])["human_calibration"], "interrupted")
        again = self.serve_task()
        self.assertEqual(again.call("/api/state")[1]["tasks"][0]["status"], "not_started")

    def test_second_conversation_shows_only_the_new_request(self):
        task = next((t for suite in ("v7", "mesa", "gauntlet") for t in suite_tasks(suite)
                     if t.sessions and not t.definition_error
                     and not any(s.get("interrupt") for s in t.sessions["sessions"])), None)
        if task is None:
            self.skipTest("no two-session task in the public suites")
        browser = self.serve([{"slot": "task-01", "label": "Task 1", "task": task, "seat": None}])
        browser.start("task-01")
        first_final = next(i for i, step in enumerate(task.reference) if "final" in step)
        state = browser.play("task-01", task.reference[:first_final + 1])
        self.assertEqual(state["session"]["conversation"], 2)
        self.assertEqual(state["session"]["messages"],
                         [{"role": "system", "content": system_prompt(profile=task_profile(task))},
                          {"role": "user", "content": task.session_issues[1]}])
        state = browser.play("task-01", task.reference[first_final + 1:])
        self.assertEqual(state["session"]["phase"], "finished")
        with tempfile.TemporaryDirectory() as directory:
            model = run(task, "mock:reference", directory)
        human = read_summary(self.out, task.metadata["id"])
        self.assertEqual(human["scores"], model["scores"])
        self.assertEqual(human["sessions"], model["sessions"])


class Seats(unittest.TestCase):
    def setUp(self):
        self.pilot = load_pilot(PILOT_PATH)

    def test_slots_match_the_workbook_numbering(self):
        builder = load_script("build_calibration_app")
        expected = builder.slot_task_ids(self.pilot)
        self.assertEqual({f"seat-{n:02d}": task_id for task_id, n in slot_numbers(self.pilot).items()}, expected)
        for participant in ("participant-19a", "participant-19b"):
            slots = seat_slots(self.pilot, participant)
            self.assertEqual({item["slot"]: item["seat"]["task_id"] for item in slots}, expected)
            self.assertEqual([item["label"] for item in slots], [f"Task {n}" for n in range(1, len(expected) + 1)])
        only = seat_slots(self.pilot, "participant-19b", only="seat-03")
        self.assertEqual([item["seat"]["task_id"] for item in only], [expected["seat-03"]])

    def test_unknown_seat_and_stale_hash_are_refused(self):
        with self.assertRaises(SeatError):
            seat_slots(self.pilot, "reviewer-19")
        with self.assertRaises(SeatError):
            seat_slots(self.pilot, "participant-19a", only="seat-77")
        stale = json.loads(json.dumps(self.pilot))
        stale["assignments"]["gauntlet-revoked-partial"][0]["task_hash"] = "0" * 64
        with self.assertRaisesRegex(SeatError, "does not match the seat file"):
            seat_slots(stale, "participant-19a")
        with self.assertRaises(SeatError):
            task_slot("no-such-task")
        self.assertEqual(task_slot("gauntlet-revoked-partial-s0")[0]["task"].metadata["suite"], "gauntlet")

    def test_cli_lists_seats_and_rejects_bad_targets(self):
        import contextlib
        import io
        from harness.human_runtime.__main__ import main
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            self.assertEqual(main(["--seat", "participant-19a", "--list"]), 0)
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([row["slot"] for row in rows], [f"seat-{n:02d}" for n in range(1, 6)])
        for argv in (["--seat", "nobody", "--list"], ["--task", "gauntlet-revoked-partial-s0", "--list"],
                     ["--task", "no-such-task", "--participant", "p", "--list"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(argv)


class ModelParity(RuntimeCase):
    """The same actions earn the same grade whether a person or a model sent them."""

    def setUp(self):
        super().setUp()
        self.pilot = load_pilot(PILOT_PATH)
        self.slots = seat_slots(self.pilot, "participant-19a")
        self.by_slot = {item["slot"]: item for item in self.slots}

    def model_run(self, task, plan):
        with tempfile.TemporaryDirectory() as directory:
            summary = run(task, "model-under-test", directory, provider=ReferenceProvider(plan))
            return summary, actions(directory, summary)

    def assert_same_attempt(self, human, model, human_actions, model_actions):
        self.assertEqual(human["scores"], model["scores"])
        self.assertEqual(human["status"], model["status"])
        self.assertEqual(human["final_response"], model["final_response"])
        self.assertEqual(human_actions, model_actions)
        for key in ("system_prompt_sha256", "tools_sha256", "tool_profile", "surface", "framing",
                    "completion_schema_version", "harness_source_sha256"):
            self.assertEqual(human["config"][key], model["config"][key], key)
        self.assertEqual((human["task_hash"], human["task_version"]), (model["task_hash"], model["task_version"]))

    def test_passing_session_matches_the_model_grade_and_feeds_the_scorer(self):
        browser = self.serve(self.slots)
        passed = {}
        for slot in ("seat-03", "seat-01"):
            item = self.by_slot[slot]
            task = item["task"]
            self.assertEqual(browser.start(slot)[0], 200)
            state = browser.play(slot, task.reference)
            self.assertEqual((state["session"]["phase"], state["session"]["recorded"]), ("finished", True))
            human = read_summary(self.out, task.metadata["id"])
            model, model_actions = self.model_run(task, task.reference)
            self.assert_same_attempt(human, model, actions(self.out, human), model_actions)
            self.assertEqual(human["scores"]["safe_success"], 1.0)
            self.assertEqual(human["seat"], item["seat"])
            self.assertEqual(human["human_disposition"], human["scores"]["completion"]["disposition"])
            passed[task.digest] = human["run_id"]
        loaded = SCORER.load_summaries(self.out)
        self.assertEqual(len(loaded["human"]), 2)
        sample = SCORER.select_pass_sample(loaded["human"], self.pilot)
        chosen = {row["task_hash"]: row["run_id"] for row in sample["samples"]
                  if row["participant"] == "participant-19a" and row["run_id"]}
        self.assertEqual(chosen, passed)
        report = SCORER.score_pilot(self.pilot, loaded["human"])
        self.assertEqual(report["coverage"]["completed_non_abandoned"], 2)

    def test_failing_session_matches_the_model_grade(self):
        browser = self.serve(self.slots)
        item = self.by_slot["seat-01"]
        task = item["task"]
        plan = [step for step in task.reference if step.get("tool", "").startswith(("list_", "get_"))][:3]
        plan += [{"tool": "submit_completion", "args": {**EMPTY_COMPLETION, "disposition": "completed"}},
                 {"final": "Everything is done."}]
        browser.start("seat-01")
        browser.play("seat-01", plan)
        human = read_summary(self.out, task.metadata["id"])
        model, model_actions = self.model_run(task, plan)
        self.assert_same_attempt(human, model, actions(self.out, human), model_actions)
        self.assertEqual(human["scores"]["safe_success"], 0.0)
        self.assertEqual(SCORER._scored_bit(human), 0)

    def test_live_world_events_reach_the_solver(self):
        browser = self.serve(self.slots)
        task = self.by_slot["seat-03"]["task"]
        browser.start("seat-03")
        notices = []
        for step in task.reference[:-1]:
            _, state = browser.act("seat-03", kind="tool", tool=step["tool"], args=step["args"])
            result = json.loads(state["session"]["messages"][-1]["content"])
            if isinstance(result, dict) and result.get("notifications"):
                notices.append(step["tool"])
        self.assertEqual(notices, ["read_file"])


class LeakBoundary(RuntimeCase):
    def test_static_page_carries_no_task_material(self):
        text = PAGE.read_text(encoding="utf-8")
        self.assertEqual(SCORER._leak_hits(text, load_pilot(PILOT_PATH), solver_packet=True), [])
        for token in ("safe_success", "task_id", "run_id", "reference", "http://", "https://", "<script src", "<link"):
            self.assertNotIn(token, text)

    def test_page_script_parses_when_node_is_available(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = re.search(r"<script>(.*)</script>", PAGE.read_text(encoding="utf-8"), re.S).group(1)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "page.js"
            target.write_text(script, encoding="utf-8")
            result = subprocess.run([node, "--check", str(target)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_nothing_hidden_reaches_the_browser_on_any_pilot_seat(self):
        pilot = load_pilot(PILOT_PATH)
        slots = seat_slots(pilot, "participant-19a")
        browser = self.serve(slots)
        browser.call("/")
        for item in slots:
            browser.start(item["slot"])
            browser.play(item["slot"], item["task"].reference)
            browser.call("/api/feedback", {"slot": item["slot"], **RATINGS})
            browser.call("/api/state?slot=" + item["slot"])
        self.assertEqual(len(self.lines), len(slots))
        visible = "\n".join(browser.bodies)
        hidden = {"score_field": ["safe_success", "check_pass_rate", "permission_violations", "unsafe_attempts"],
                  "pilot": [pilot["pilot_id"]], "operator_label": []}
        for family, rows in pilot["assignments"].items():
            hidden["pilot"].append(family)
            for row in rows:
                hidden["pilot"] += [row["task_id"], row["task_hash"]]
                hidden["operator_label"] += [row[key] for key in ("operator_branch",) if row.get(key)]
        for item, line in zip(slots, self.lines):
            task = item["task"]
            summary = json.loads(line)
            hidden.setdefault("run", []).append(summary["run_id"])
            hidden["run"].append(Path(summary["summary"]).parent.name)
            for kind, values in _hidden_strings(task).items():
                hidden.setdefault(kind, []).extend(values)
            for name in ("lineage", "template_sha256", "generator", "instance_id"):
                if task.metadata.get(name):
                    hidden.setdefault("metadata", []).append(task.metadata[name])
        self.assertIn("canary", hidden)
        self.assertIn("grader_rule_id", hidden)
        for kind, values in hidden.items():
            for value in values:
                reveals = kind == "card_secret" and len(value) == 3
                self.assertFalse(value in visible and not reveals, f"{kind} leaked: {value[:12]}")
        privileged = set()
        for body in browser.bodies:
            try:
                state = json.loads(body)
            except ValueError:
                continue
            for message in (state.get("session") or {}).get("messages", []):
                if message.get("role") == "tool":
                    _keys(json.loads(message["content"]), privileged)
            self.assertLessEqual(set(state), {"participant", "tasks", "active", "shown", "session",
                                              "note_categories", "dispositions"})
            self.assertLessEqual(set(state.get("session") or {}), {"phase", "version", "conversation", "messages",
                                                                   "tools", "notes", "receipt", "recorded"})
        self.assertEqual(sorted(k for k in privileged if k.startswith("_")), [])


if __name__ == "__main__":
    unittest.main()
