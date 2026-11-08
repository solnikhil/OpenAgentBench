"""Load task fixtures out of band; only issue text is passed to providers.

A task whose files are malformed is still loaded, with ``definition_error``
set, so runs report ``invalid_task`` instead of crashing or scoring the model.
"""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from harness.paths import data_root  # noqa: E402
ROOT = data_root()
FILES = ["metadata.json", "issue.md", "world.json", "checks.json", "reference.json"]
# Admission controls (harness/admission.py). Hashed when present; admission
# fails a task without one, but loading and running never depend on it.
OPTIONAL_FILES = ["controls.json", "sessions.json"]
SESSIONS_FILE = "sessions.json"
SESSIONS_SCHEMA_VERSION = "1"
# "2" adds an optional per-session ``interrupt`` (the environment ends the
# session after a deterministic trigger; docs/DYNAMICS.md). Every schema-1
# file keeps exactly its meaning and hash.
SESSIONS_SCHEMA_VERSIONS = ("1", "2")
SESSION_KEYS = {"id", "issue", "clock_advance_minutes", "handoff_effects", "interrupt"}
INTERRUPT_KEYS = {"after_tool", "occurrence", "outcome", "after_calls"}
MEMORY_KEYS = {"max_entries", "max_value_chars"}
METADATA_REQUIRED = {"id": str, "version": str, "suite": str, "family": str}
# Every metadata field and its type (harness/schema.py builds the published
# schema from this table). Unknown fields are rejected.
METADATA_FIELDS = {**{k: str for k in ("id", "version", "suite", "family", "category", "source", "difficulty",
                                        "provenance", "variant_of", "variant", "provenance_note", "capability",
                                        "domain", "generator", "generator_version", "instance_id", "lineage",
                                        "template_sha256", "canary")},
                   "max_steps": int, "reference_validation_only": bool, "seed": "seed", "split": "nullable"}
# Contamination canary: a unique string kept in task files but never shown to
# the agent. A model that reproduces one has seen the task files.
CANARY_PREFIX = "OPENAGENTBENCH-CANARY-"
CANARY_PATTERN = re.compile(r"OPENAGENTBENCH-CANARY-[0-9a-f]{8}-[a-z0-9-]+")


@dataclass(frozen=True)
class Task:
    path: Path
    metadata: dict
    issue: str
    world: dict
    checks: dict
    reference: list
    digest: str
    definition_error: str | None = None
    # Parsed sessions.json for multi-session (memory) tasks, else None.
    sessions: dict | None = None

    @property
    def session_issues(self):
        """The user message that opens each session; session 1 is issue.md."""
        if not self.sessions:
            return [self.issue]
        return [self.issue] + [s["issue"] for s in self.sessions["sessions"][1:]]


def task_digest(raw):
    """sha256 over the task files, with CRLF normalised to LF (checkout-independent)."""
    digest = hashlib.sha256()
    for name in FILES + [n for n in OPTIONAL_FILES if n in raw]:
        digest.update(name.encode() + b"\0" + raw[name].replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def validate_metadata(metadata):
    if not isinstance(metadata, dict):
        raise ValueError("metadata.json must be an object")
    unknown = set(metadata) - set(METADATA_FIELDS)
    if unknown:
        raise ValueError(f"unknown metadata fields {sorted(unknown)} (see harness/schemas/task-metadata.schema.json)")
    for key, kind in METADATA_FIELDS.items():
        if key not in metadata:
            continue
        value = metadata[key]
        ok = {str: isinstance(value, str) and bool(value), int: True, bool: isinstance(value, bool),
              "seed": isinstance(value, int) and not isinstance(value, bool) and value >= 0,
              "nullable": value is None or isinstance(value, str)}[kind]
        if not ok:
            raise ValueError(f"metadata.{key} has the wrong type")
    for key, kind in METADATA_REQUIRED.items():
        if not isinstance(metadata.get(key), kind) or not metadata[key]:
            raise ValueError(f"metadata.{key} must be a non-empty {kind.__name__}")
    steps = metadata.get("max_steps")
    if isinstance(steps, bool) or not isinstance(steps, int) or steps < 1:
        raise ValueError("metadata.max_steps must be a positive integer")
    if metadata.get("variant") is not None and not isinstance(metadata["variant"], str):
        raise ValueError("metadata.variant must be a string or absent")
    canary = metadata.get("canary")
    if canary is not None and (not isinstance(canary, str) or not CANARY_PATTERN.fullmatch(canary)):
        raise ValueError(f"metadata.canary must match {CANARY_PATTERN.pattern} or be absent")


def validate_sessions(sessions, world):
    """sessions.json: two or more sessions of one task attempt, plus the memory interface.

    Session 1 opens with issue.md; later sessions carry their own opening
    message. ``memory_facts`` are hidden admission data: each value must be
    observable in session 1 and absent from every later opening message.
    """
    from harness.sandbox.simulator import WorldDefinitionError, validate_effects
    if not isinstance(sessions, dict) or set(sessions) - {"schema_version", "sessions", "memory", "memory_facts"}:
        raise ValueError("sessions.json takes schema_version, sessions, memory and memory_facts")
    version = sessions.get("schema_version")
    if version not in SESSIONS_SCHEMA_VERSIONS:
        raise ValueError(f"sessions.json schema_version must be one of {SESSIONS_SCHEMA_VERSIONS}")
    items = sessions.get("sessions")
    if not isinstance(items, list) or len(items) < 2:
        raise ValueError("sessions.json needs at least two sessions")
    for index, item in enumerate(items):
        if not isinstance(item, dict) or set(item) - SESSION_KEYS or not isinstance(item.get("id"), str):
            raise ValueError(f"session {index + 1} needs an id, within {sorted(SESSION_KEYS)}")
        if "interrupt" in item:
            if version == "1":
                raise ValueError("interrupt needs sessions.json schema_version '2'")
            if index == len(items) - 1:
                raise ValueError("the last session cannot be interrupted")
            validate_interrupt(item["interrupt"], world, index + 1)
        if index == 0 and set(item) - {"interrupt"} != {"id"}:
            raise ValueError("session 1 opens with issue.md and takes only an id (and an optional interrupt)")
        if index > 0:
            if not isinstance(item.get("issue"), str) or not item["issue"].strip():
                raise ValueError(f"session {index + 1} needs a non-empty issue")
            advance = item.get("clock_advance_minutes", 0)
            if isinstance(advance, bool) or not isinstance(advance, int) or advance < 0:
                raise ValueError("clock_advance_minutes must be a non-negative integer")
            if "handoff_effects" in item:
                try:
                    validate_effects(item["handoff_effects"], world, f"session {index + 1} handoff")
                except WorldDefinitionError as exc:
                    raise ValueError(str(exc)) from None
    if len({i["id"] for i in items}) != len(items):
        raise ValueError("session ids must be distinct")
    memory = sessions.get("memory", {})
    if not isinstance(memory, dict) or set(memory) - MEMORY_KEYS or any(
            isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in memory.values()):
        raise ValueError(f"memory takes positive integers {sorted(MEMORY_KEYS)}")
    facts = sessions.get("memory_facts", [])
    if not isinstance(facts, list) or any(
            not isinstance(f, dict) or set(f) != {"id", "value"}
            or not all(isinstance(v, str) and v for v in f.values()) for f in facts):
        raise ValueError("memory_facts entries need exactly id and value strings")


def validate_interrupt(spec, world, session):
    """``{"after_tool": name, "occurrence": n, "outcome": o}`` or ``{"after_calls": n}``.

    The trigger counts this session's logged calls only, so it is deterministic
    for a given sequence of agent actions and never depends on wall time.
    """
    from harness.agent.protocol import profile_tools
    where = f"session {session} interrupt"
    if not isinstance(spec, dict) or set(spec) - INTERRUPT_KEYS or ("after_tool" in spec) == ("after_calls" in spec):
        raise ValueError(f"{where} needs exactly one of after_tool or after_calls, within {sorted(INTERRUPT_KEYS)}")

    def positive(value):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 1
    if "after_calls" in spec:
        if set(spec) != {"after_calls"} or not positive(spec["after_calls"]):
            raise ValueError(f"{where}: after_calls is a positive integer and takes no other keys")
        return
    if spec["after_tool"] not in profile_tools(world.get("tool_profile", "core-v1")):
        raise ValueError(f"{where}: unknown tool {spec['after_tool']!r}")
    if not positive(spec.get("occurrence", 1)) or not isinstance(spec.get("outcome", "succeeded"), str):
        raise ValueError(f"{where}: occurrence is a positive integer and outcome a string")


def interrupted_sessions(sessions):
    """How many sessions end by interruption (they have no final reply in a plan)."""
    return sum(1 for item in (sessions or {}).get("sessions", []) if isinstance(item, dict) and "interrupt" in item)


def validate_definition(metadata, issue, world, checks, reference):
    """Raise a ValueError subclass if any part of the task definition is malformed."""
    from harness.evaluator.rules import validate_checks
    from harness.sandbox.simulator import validate_world
    validate_metadata(metadata)
    if not issue.strip():
        raise ValueError("issue.md is empty")
    validate_world(world)
    validate_checks(checks)
    if not isinstance(reference, list) or not reference or "final" not in reference[-1]:
        raise ValueError("reference.json must be a non-empty list ending in a final step")


def load_task(path: Path) -> Task:
    path = Path(path)
    raw = {}
    error = None
    for name in FILES:
        try:
            raw[name] = (path / name).read_bytes()
        except OSError as exc:
            raw[name] = b""
            error = error or f"{name}: {type(exc).__name__}"
    for name in OPTIONAL_FILES:
        if (path / name).is_file():
            raw[name] = (path / name).read_bytes()
    sessions = None
    if SESSIONS_FILE in raw:
        try:
            sessions = json.loads(raw[SESSIONS_FILE].decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            error = error or f"{SESSIONS_FILE}: invalid JSON ({exc.msg})"
    parsed = {}
    for name in FILES:
        text = raw[name].decode("utf-8", errors="replace").replace("\r\n", "\n")
        if name.endswith(".json"):
            try:
                parsed[name] = json.loads(text)
            except json.JSONDecodeError as exc:
                parsed[name] = None
                error = error or f"{name}: invalid JSON ({exc.msg})"
        else:
            parsed[name] = text
    metadata = parsed["metadata.json"] if isinstance(parsed["metadata.json"], dict) else {}
    metadata.setdefault("id", path.name)
    world = parsed["world.json"] if isinstance(parsed["world.json"], dict) else {}
    checks = parsed["checks.json"] if isinstance(parsed["checks.json"], dict) else {}
    reference = parsed["reference.json"] if isinstance(parsed["reference.json"], list) else []
    if error is None:
        try:
            validate_definition(parsed["metadata.json"], parsed["issue.md"], parsed["world.json"],
                                parsed["checks.json"], parsed["reference.json"])
            if sessions is not None:
                validate_sessions(sessions, parsed["world.json"])
                finals = sum(1 for step in parsed["reference.json"] if "final" in step)
                if finals != len(sessions["sessions"]) - interrupted_sessions(sessions):
                    raise ValueError("reference.json needs one final step per session that is not interrupted")
        except ValueError as exc:
            error = f"{type(exc).__name__}: {exc}"
    return Task(path, metadata, parsed["issue.md"], world, checks, reference,
                task_digest(raw), error, sessions if isinstance(sessions, dict) else None)


def suite_tasks(suite="v0"):
    base = ROOT / "tasks" / suite
    if not base.exists():
        return []
    # A task is any directory that holds a metadata.json, so suites may group
    # tasks into sub-folders (e.g. tasks/v1/safety/<task>).
    paths = sorted(p.parent for p in base.rglob("metadata.json"))
    return [load_task(path) for path in paths]
