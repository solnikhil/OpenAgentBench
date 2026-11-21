"""One human attempt: a provider fed by HTTP requests, run by harness.human.solve.

The provider holds no Task, simulator or grader. Everything it can show is
the ``messages`` and ``tools`` the agent loop passed to ``complete``, which
is the same boundary harness/leakage.py audits for models.
"""
import hashlib
import json
import threading
import time

from harness.human import NOTE_CATEGORIES, HumanProvider, solve

INTERFACE = "web-runtime-v1"
HUMAN_DISPOSITIONS = {"completed": "completed", "partial": "partial", "infeasible": "not_done"}
COMPLETION_TOOL = "submit_completion"
MAX_NOTE_CHARS = 4000
MAX_REPORT_CHARS = 20000


class SessionError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code, self.detail = code, detail


class WebProvider(HumanProvider):
    def __init__(self, participant):
        super().__init__(participant, None, None)
        self.changed = threading.Condition()
        self.phase = "starting"
        self.version = 0
        self.conversations = 0
        self.messages = []
        self.tools = []
        self.action = None
        self.declared = None

    def describe(self):
        return {"provider": "human", "tool_choice": "manual"}

    def complete(self, messages, tools, timeout):
        with self.changed:
            if not self.conversations or len(messages) <= self.seen:
                self.conversations += 1
            self.seen = len(messages)
            self.messages = json.loads(json.dumps(messages))
            self.tools = json.loads(json.dumps(tools))
            self.phase = "awaiting"
            self.version += 1
            self.changed.notify_all()
            while self.action is None:
                self.changed.wait()
            action, self.action = self.action, None
        kind = action["kind"]
        if kind == "interrupt":
            raise KeyboardInterrupt
        if kind == "abandon":
            self.abandoned = True
            return {"role": "assistant", "content": "Human session abandoned."}, None
        if kind == "final":
            return {"role": "assistant", "content": action["text"]}, None
        self.calls += 1
        return {"role": "assistant", "content": None, "tool_calls": [{
            "id": f"human-{self.calls}", "type": "function",
            "function": {"name": action["tool"], "arguments": json.dumps(action["args"])}}]}, None

    def offer(self, action, wait):
        with self.changed:
            if self.phase != "awaiting":
                raise SessionError("not_awaiting", "The session is not waiting for an action.")
            if action["kind"] == "tool" and action.get("declared"):
                self.declared = action["declared"]
            seen = self.version
            self.action = action
            self.phase = "working"
            self.changed.notify_all()
            self.changed.wait_for(lambda: self.version > seen, timeout=wait)

    def note(self, category, text):
        with self.changed:
            if self.phase not in ("awaiting", "working"):
                raise SessionError("not_running", "The session is not running.")
            self.notes.append({"elapsed_s": round(time.monotonic() - self.started, 3),
                               "category": category, "text": text})
            self.version += 1
            self.changed.notify_all()

    def close(self):
        with self.changed:
            self.phase = "finished"
            self.version += 1
            self.changed.notify_all()

    def view(self):
        with self.changed:
            return {"phase": self.phase, "version": self.version, "conversation": self.conversations,
                    "messages": self.messages, "tools": self.tools,
                    "notes": [dict(note) for note in self.notes]}


def parse_action(body):
    """Validate one browser action. Returns the provider action or raises SessionError."""
    if not isinstance(body, dict):
        raise SessionError("bad_request", "Expected a JSON object.")
    kind = body.get("kind")
    if kind == "abandon":
        return {"kind": "abandon"}
    if kind == "final":
        text = body.get("text")
        if not isinstance(text, str) or len(text) > MAX_REPORT_CHARS:
            raise SessionError("bad_request", "The report must be text.")
        return {"kind": "final", "text": text}
    if kind != "tool":
        raise SessionError("bad_request", "kind must be tool, final or abandon.")
    tool, args = body.get("tool"), body.get("args")
    if not isinstance(tool, str) or not tool or not isinstance(args, dict):
        raise SessionError("bad_request", "A tool action needs a tool name and an args object.")
    declared = body.get("human_disposition")
    if declared is not None:
        if tool != COMPLETION_TOOL or declared not in HUMAN_DISPOSITIONS:
            raise SessionError("bad_request", "human_disposition is completed, partial or infeasible, "
                                              "and belongs to submit_completion only.")
        args = {**args, "disposition": HUMAN_DISPOSITIONS[declared]}
    return {"kind": "tool", "tool": tool, "args": args, "declared": declared}


def parse_note(body):
    if not isinstance(body, dict):
        raise SessionError("bad_request", "Expected a JSON object.")
    category, text = body.get("category", "observation"), body.get("text")
    if category not in NOTE_CATEGORIES:
        raise SessionError("bad_request", "Unknown note category.")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_NOTE_CHARS:
        raise SessionError("bad_request", "A note needs some text.")
    return category, text.strip()


def receipt(run_id):
    return hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:10]


def human_disposition(summary, provider):
    """The solver's own outcome label, kept beside the three-value tool field."""
    if provider.abandoned:
        return "abandoned"
    completion = (summary.get("scores") or {}).get("completion") or {}
    if not completion.get("submitted"):
        return None
    return provider.declared or completion.get("disposition")


class Session:
    """Runs ``solve`` on a worker thread and exposes only the provider's view."""

    def __init__(self, task, participant, output_dir, seat=None, surface="api", framing="legacy-v1",
                 on_done=None):
        self.provider = WebProvider(participant)
        self.summary = None
        self.failure = None
        self.interrupted = False
        self.on_done = on_done
        fields = {"human_interface": INTERFACE}
        if seat is not None:
            fields["seat"] = seat
        self.thread = threading.Thread(
            target=self._run, args=(task, participant, output_dir, surface, framing, fields), daemon=True)

    def _run(self, task, participant, output_dir, surface, framing, fields):
        try:
            self.summary = solve(task, participant, output_dir, surface=surface, framing=framing,
                                 provider=self.provider, session_fields=fields, annotate=self._annotate)
        except KeyboardInterrupt:
            self.interrupted = True
        except Exception as exc:
            self.failure = type(exc).__name__
        finally:
            if self.on_done is not None:
                try:
                    self.on_done(self)
                except Exception:
                    pass
            self.provider.close()

    @staticmethod
    def _annotate(summary, provider):
        return {"human_disposition": human_disposition(summary, provider),
                "receipt": receipt(summary["run_id"])}

    def start(self, wait=30):
        provider = self.provider
        self.thread.start()
        with provider.changed:
            provider.changed.wait_for(lambda: provider.phase in ("awaiting", "finished"), timeout=wait)
        return self

    def act(self, body, wait=60):
        self.provider.offer(parse_action(body), wait)

    def note(self, body):
        self.provider.note(*parse_note(body))

    def interrupt(self, wait=10):
        provider = self.provider
        with provider.changed:
            if provider.phase == "awaiting":
                provider.action = {"kind": "interrupt"}
                provider.phase = "working"
                provider.changed.notify_all()
        self.thread.join(timeout=wait)

    @property
    def done(self):
        return self.provider.phase == "finished"

    def view(self):
        """What the browser may see. Never a score, a run id or a task id."""
        view = self.provider.view()
        if view["phase"] == "finished":
            view.update(messages=[], tools=[])
            view["receipt"] = receipt(self.summary["run_id"]) if self.summary else None
            view["recorded"] = self.summary is not None
        return view
