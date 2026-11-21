"""Human solver uses exactly the issue, schemas and observations sent to a model.

The provider owns no Task, simulator or grader. A local operator can still read
the checkout: this is an experimental UI boundary, not a hostile-code sandbox.
"""
import json
import time

# Separate labels so infeasibility, task ambiguity and simulator defects are
# never merged (provider defects do not arise for human sessions).
NOTE_CATEGORIES = ("observation", "ambiguity", "infeasible", "simulator_defect", "interface_problem")


class HumanProvider:
    def __init__(self, participant, input_fn=input, output_fn=print):
        if not participant or not participant.strip():
            raise ValueError("A pseudonymous participant ID is required")
        self.participant = participant
        self.input_fn, self.output_fn = input_fn, output_fn
        self.seen = 0
        self.notes = []
        self.abandoned = False
        self.started = time.monotonic()
        self.calls = 0
        self.conversation = None

    def describe(self):
        return {"provider": "human", "tool_choice": "manual"}

    def complete(self, messages, tools, timeout):
        if not self.seen:
            self.output_fn("Human calibration session. Use only the displayed workspace.")
            self.output_fn("Enter {\"tool\":\"name\",\"args\":{...}} to act; "
                           "{\"final\":\"report\"} to finish. Submit a structured completion first.")
            self.output_fn("/note [CATEGORY:] TEXT records an observation (categories: "
                           + ", ".join(NOTE_CATEGORIES) + "); /tools lists schemas; /quit abandons.")
            self.output_fn(json.dumps(tools, ensure_ascii=True, indent=2))
        if self.seen and id(messages) != self.conversation:
            # The harness opened a new session: only the workspace and memory persist.
            self.output_fn("--- New session with the same user. Earlier conversation is not available. ---")
            self.seen = 0
        for message in messages[self.seen:]:
            if message.get("role") in {"system", "user", "tool"}:
                self.output_fn(json.dumps(message, ensure_ascii=True))
        self.seen = len(messages)
        self.conversation = id(messages)
        while True:
            try:
                line = self.input_fn("workspace> ")
            except EOFError:
                line = "/quit"
            if line == "/quit":
                self.abandoned = True
                return {"role": "assistant", "content": "Human session abandoned."}, None
            if line.startswith("/note "):
                text = line[6:]
                category, _, rest = text.partition(":")
                category = category.strip().casefold()
                if category not in NOTE_CATEGORIES or not rest.strip():
                    category, rest = "observation", text
                self.notes.append({"elapsed_s": round(time.monotonic() - self.started, 3),
                                   "category": category, "text": rest.strip()})
                continue
            if line == "/tools":
                self.output_fn(json.dumps(tools, ensure_ascii=True, indent=2))
                continue
            try:
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError("Expected an object")
                if set(value) == {"final"} and isinstance(value["final"], str):
                    return {"role": "assistant", "content": value["final"]}, None
                if set(value) != {"tool", "args"} or not isinstance(value["tool"], str) \
                        or not isinstance(value["args"], dict):
                    raise ValueError("Expected tool and args, or final")
            except (ValueError, RecursionError) as exc:
                self.output_fn(f"Input error: {exc}")
                continue
            self.calls += 1
            return {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"human-{self.calls}", "type": "function",
                "function": {"name": value["tool"], "arguments": json.dumps(value["args"])}}]}, None


HUMAN_MAX_STEPS = 400
HUMAN_TIMEOUT_S = 3600


def solve(task, participant, output_dir, input_fn=input, output_fn=print, surface="api",
          framing="legacy-v1", browser_factory=None, provider=None, session_fields=None, annotate=None):
    """Run one human attempt through the model agent loop and tag its artifacts.

    ``provider`` replaces the terminal HumanProvider with another human
    front end (harness/human_runtime). ``session_fields`` are added to the
    session file and the summary. ``annotate(summary, provider)`` returns
    further summary fields derived from the finished attempt.
    """
    from pathlib import Path
    from datetime import datetime, timezone
    import uuid
    from harness.agent.loop import run
    from harness.batch import write_json_atomic
    if provider is None:
        provider = HumanProvider(participant, input_fn, output_fn)
    session_fields = dict(session_fields or {})
    session_path = Path(output_dir) / f"human-session-{uuid.uuid4().hex}.json"
    session = {"schema_version": "1", "participant": participant, "task_id": task.metadata["id"],
               "task_hash": task.digest, "human_calibration": True, "status": "running",
               "condition": {"surface": surface, "framing": framing},
               "started_at": datetime.now(timezone.utc).isoformat(), **session_fields}
    write_json_atomic(session_path, session)
    try:
        if surface == "browser" and browser_factory is None:
            # Same isolated websites as the model condition (unscored validation).
            from harness.browser.session import isolated_validation_factory
            browser_factory = isolated_validation_factory
        summary = run(task, f"human:{participant}", output_dir, provider=provider, timeout=HUMAN_TIMEOUT_S,
                      surface=surface, framing=framing, browser_factory=browser_factory,
                      max_steps=HUMAN_MAX_STEPS)
    except KeyboardInterrupt:
        write_json_atomic(session_path, {**session, "status": "interrupted",
                                        "ambiguity_notes": provider.notes})
        raise
    # Human calibration is not model performance. Exclude these artifacts from
    # model comparisons while retaining the grader disagreement evidence.
    summary.update({"validation_only": True, "human_calibration": True,
                    "participant": participant, "abandoned": provider.abandoned,
                    "ambiguity_notes": provider.notes,
                    "condition": {"surface": surface, "framing": framing}, **session_fields})
    if annotate is not None:
        summary.update(annotate(summary, provider))
    write_json_atomic(Path(output_dir) / summary["run_id"] / "summary.json", summary)
    write_json_atomic(session_path, {**session, "status": "abandoned" if provider.abandoned else "finished",
                                    "run_id": summary["run_id"], "ambiguity_notes": provider.notes})
    return summary
