"""Local HTTP front end for human sessions.

The server keeps Task objects and summaries on its own side. A response
body is built only from Session.view() (what the agent loop handed the
provider), slot labels, and the solver's own notes and ratings.
"""
import hmac
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from harness.batch import write_json_atomic
from harness.human import NOTE_CATEGORIES
from harness.human_runtime.seats import RECORDED, prior_sessions
from harness.human_runtime.session import HUMAN_DISPOSITIONS, Session, SessionError

PAGE = Path(__file__).with_name("page.html")
MAX_BODY = 256 * 1024
MAX_DRAIN = 4 * 1024 * 1024
TOKEN_HEADER = "X-Runtime-Token"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
FEEDBACK_FILE = "solver-feedback.json"
RATINGS = ("clarity_rating", "perceived_difficulty", "interface_friction")
FLAGS = ("suspected_ambiguity", "suspected_infeasible", "time_check_ok")
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}


def parse_feedback(body):
    if not isinstance(body, dict):
        raise SessionError("bad_request", "Expected a JSON object.")
    row = {}
    for key in RATINGS:
        value = body.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
            raise SessionError("bad_request", f"{key} must be a whole number from 1 to 5.")
        row[key] = value
    for key in FLAGS:
        if not isinstance(body.get(key), bool):
            raise SessionError("bad_request", f"{key} must be true or false.")
        row[key] = body[key]
    notes = body.get("notes", "")
    if not isinstance(notes, str) or len(notes) > 4000:
        raise SessionError("bad_request", "notes must be text.")
    row["notes"] = notes
    return row


class Runtime:
    """The slots one solver may play and the sessions started in this process."""

    def __init__(self, participant, slots, output_dir, surface="api", framing="legacy-v1",
                 allow_repeat=False, log=None):
        self.participant = participant
        self.slots = {item["slot"]: item for item in slots}
        self.output_dir = Path(output_dir)
        self.surface, self.framing = surface, framing
        self.allow_repeat = allow_repeat
        self.log = log or (lambda line: None)
        self.lock = threading.RLock()
        self.sessions = {}
        self.feedback_given = set()
        self.token = secrets.token_urlsafe(24)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        earlier = prior_sessions(self.output_dir, participant)
        self.recorded_before = {slot for slot, item in self.slots.items()
                                if any(status in RECORDED for status in earlier.get(item["task"].digest, []))}

    def _status(self, slot):
        session = self.sessions.get(slot)
        if session is None:
            return "recorded" if slot in self.recorded_before else "not_started"
        if not session.done:
            return "in_progress"
        return "recorded" if session.summary is not None else "stopped"

    def _active(self):
        return next((slot for slot, session in self.sessions.items() if not session.done), None)

    def state(self, slot=None):
        with self.lock:
            active = self._active()
            shown = slot if slot in self.sessions else active
            session = self.sessions.get(shown)
            return {
                "participant": self.participant,
                "tasks": [{"slot": key, "label": item["label"], "status": self._status(key),
                           "feedback": key in self.feedback_given}
                          for key, item in self.slots.items()],
                "active": active, "shown": shown,
                "session": session.view() if session is not None else None,
                "note_categories": list(NOTE_CATEGORIES),
                "dispositions": [*HUMAN_DISPOSITIONS, "abandoned"],
            }

    def start(self, slot):
        with self.lock:
            if slot not in self.slots:
                raise SessionError("unknown_task", "That task is not assigned to this seat.")
            if self._active() is not None:
                raise SessionError("busy", "Finish the open task before starting another.")
            status = self._status(slot)
            if status == "recorded" and not self.allow_repeat:
                raise SessionError("already_recorded", "This task already has a recorded session.")
            item = self.slots[slot]
            session = Session(item["task"], self.participant, self.output_dir, seat=item["seat"],
                              surface=self.surface, framing=self.framing,
                              on_done=lambda done, slot=slot: self._finished(slot, done))
            self.sessions[slot] = session
            self.feedback_given.discard(slot)
        session.start()
        return self.state(slot)

    def _finished(self, slot, session):
        if session.summary is not None:
            summary = session.summary
            line = {"slot": slot, "run_id": summary["run_id"], "status": summary["status"],
                    "abandoned": summary["abandoned"], "human_calibration": True,
                    "receipt": summary.get("receipt"),
                    "summary": str(self.output_dir / summary["run_id"] / "summary.json")}
        else:
            line = {"slot": slot, "human_calibration": "interrupted" if session.interrupted else "failed",
                    "error": session.failure}
        self.log(json.dumps(line))

    def _running(self, slot):
        with self.lock:
            session = self.sessions.get(slot)
        if session is None or session.done:
            raise SessionError("not_running", "That task has no open session.")
        return session

    def act(self, slot, body):
        self._running(slot).act(body)
        return self.state(slot)

    def note(self, slot, body):
        self._running(slot).note(body)
        return self.state(slot)

    def feedback(self, slot, body):
        row = parse_feedback(body)
        with self.lock:
            session = self.sessions.get(slot)
            if session is None or session.summary is None:
                raise SessionError("not_recorded", "Ratings belong to a recorded session.")
            summary = session.summary
            row = {"run_id": summary["run_id"], "participant": self.participant,
                   "task_id": summary["task_id"], **row}
            path = self.output_dir / FEEDBACK_FILE
            data = {"schema_version": "1", "responses": []}
            if path.is_file():
                try:
                    loaded = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    loaded = None
                if not isinstance(loaded, dict) or loaded.get("schema_version") != "1" \
                        or not isinstance(loaded.get("responses"), list):
                    raise SessionError("feedback_file", "The ratings file on this machine is not readable. "
                                                        "Tell the coordinator.")
                data = loaded
            data["responses"] = [item for item in data["responses"]
                                 if not (isinstance(item, dict) and item.get("run_id") == row["run_id"])] + [row]
            write_json_atomic(path, data)
            self.feedback_given.add(slot)
        return self.state(slot)

    def shutdown(self):
        with self.lock:
            sessions = list(self.sessions.values())
        for session in sessions:
            if not session.done:
                session.interrupt()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "workspace"
    sys_version = ""

    def log_message(self, *args):
        return None

    def _send(self, status, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=True).encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, code, detail):
        self._send(status, {"error": code, "detail": detail})

    def _host_ok(self):
        if not self.server.loopback_only:
            return True
        host = self.headers.get("Host", "")
        name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        return name.strip("[]") in LOOPBACK

    def _authorized(self):
        return hmac.compare_digest(self.headers.get(TOKEN_HEADER, ""), self.server.runtime.token)

    def do_GET(self):  # noqa: N802
        path, _, query = self.path.partition("?")
        if not self._host_ok():
            return self._error(403, "forbidden", "Unexpected host.")
        if path == "/":
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if path != "/api/state":
            return self._error(404, "not_found", "No such page.")
        if not self._authorized():
            return self._error(403, "forbidden", "Open the link the coordinator gave you.")
        slot = query.removeprefix("slot=") if query.startswith("slot=") else None
        return self._send(200, self.server.runtime.state(slot))

    def do_POST(self):  # noqa: N802
        runtime = self.server.runtime
        routes = {"/api/start": lambda slot, body: runtime.start(slot),
                  "/api/action": runtime.act, "/api/note": runtime.note, "/api/feedback": runtime.feedback}
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if size < 0 or size > MAX_BODY:
            self.close_connection = True
            remaining = size if 0 < size <= MAX_DRAIN else 0
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)
            return self._error(413, "too_large", "Request too large.")
        raw = self.rfile.read(size) if size else b""
        if not self._host_ok() or not self._authorized():
            return self._error(403, "forbidden", "Open the link the coordinator gave you.")
        if self.path not in routes:
            return self._error(404, "not_found", "No such action.")
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self._error(415, "bad_request", "Send JSON.")
        try:
            body = json.loads(raw.decode("utf-8"))
            if not isinstance(body, dict) or not isinstance(body.get("slot"), str):
                raise ValueError
        except (ValueError, RecursionError):
            return self._error(400, "bad_request", "Expected a JSON object naming a task.")
        slot = body.pop("slot")
        try:
            return self._send(200, routes[self.path](slot, body))
        except SessionError as exc:
            return self._error(409 if exc.code != "bad_request" else 400, exc.code, exc.detail)


class RuntimeServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, runtime, host="127.0.0.1", port=0):
        self.runtime = runtime
        self.loopback_only = host in LOOPBACK
        super().__init__((host, port), _Handler)
        self.thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)

    @property
    def url(self):
        host, port = self.server_address[:2]
        return f"http://{host}:{port}/#{self.runtime.token}"

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.runtime.shutdown()
        self.shutdown()
        self.server_close()
        self.thread.join(timeout=5)


def serve(runtime, host="127.0.0.1", port=8765, out=sys.stdout):
    server = RuntimeServer(runtime, host, port).start()
    print(f"Human runtime for {runtime.participant}. Give the solver this link and nothing else:", file=out)
    print(f"  {server.url}", file=out)
    print("Press Ctrl-C when the solver has finished. One JSON line is printed per session.", file=out, flush=True)
    try:
        while server.thread.is_alive():
            server.thread.join(timeout=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0
