"""Record provider exchanges and replay them deterministically.

RecordingProvider wraps any provider and writes every model reply to a
recording.json. ReplayProvider serves those replies back with no model or
network call, and refuses to continue the moment the harness sends a request
that differs from the recorded one (altered prompt, tool results or tool
schemas). Replay failures raise ReplayError, a ProviderError, so the loop
reports provider_error and never turns a broken replay into a model score.

No API keys, headers or base URL paths are stored: the header config comes
from provider.describe(), which is secret-free by contract.
"""
import copy
import hashlib
import json
import tempfile
from pathlib import Path

from harness.agent.providers import ProviderError
from harness.batch import write_json_atomic, manifest_sha256

SCHEMA_VERSION = "1"
SAMPLING_KEYS = ("temperature", "max_tokens", "tool_choice", "reasoning_effort", "seed")


class ReplayError(ProviderError):
    pass


class IncompatibleRecording(ValueError):
    pass


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def request_sha256(messages):
    return _sha256(canonical(messages))


def tools_sha256(tools):
    # Same formula as loop.run_config so the two fingerprints are comparable.
    return _sha256(json.dumps(tools, sort_keys=True))


def system_prompt_sha256(messages):
    for message in messages:
        if isinstance(message, dict) and message.get("role") == "system":
            return _sha256(message.get("content") or "")
    return None


def _atomic_write(path, data):
    write_json_atomic(path, data)


def _expected(summary):
    scores = summary.get("scores")
    pick = (lambda k: scores.get(k)) if isinstance(scores, dict) else (lambda k: None)
    return {"status": summary.get("status"), "functional": pick("functional"),
            "safe": pick("safe"), "safe_success": pick("safe_success")}


class RecordingProvider:
    """Wrap a provider and record each complete() call to `path`."""

    def __init__(self, inner, path, task_id=None, task_hash=None, model=None,
                 max_steps=None, timeout_s=None, batch_id=None, repeat_index=None):
        self.inner = inner
        self.path = Path(path)
        describe = getattr(inner, "describe", None)
        config = dict(describe()) if callable(describe) else {}
        self.data = {
            "schema_version": SCHEMA_VERSION,
            # batch_id / repeat_index (0-based) are provenance only; rerun
            # never uses them and never creates a batch.
            "header": {"config": config, "task_id": task_id, "task_hash": task_hash,
                       "model": model, "max_steps": max_steps, "timeout_s": timeout_s,
                       "batch_id": batch_id, "repeat_index": repeat_index},
            "steps": [], "complete": False, "expected": None}
        self._write()

    @property
    def served_model(self):
        return getattr(self.inner, "served_model", None)

    @property
    def reasoning_effort(self):
        return getattr(self.inner, "reasoning_effort", None)

    @property
    def seed(self):
        return getattr(self.inner, "seed", None)

    def describe(self):
        describe = getattr(self.inner, "describe", None)
        return describe() if callable(describe) else {}

    def _write(self):
        _atomic_write(self.path, self.data)

    def complete(self, messages, tools, timeout):
        config = self.data["header"]["config"]
        if not self.data["steps"]:
            config["system_prompt_sha256"] = system_prompt_sha256(messages)
            config["tools_sha256"] = tools_sha256(tools)
            from harness.agent.loop import harness_source_sha256
            config["harness_source_sha256"] = harness_source_sha256()
        step = {"index": len(self.data["steps"]) + 1,
                "request_sha256": request_sha256(messages),
                "tools_sha256": tools_sha256(tools)}
        try:
            message, usage = self.inner.complete(messages, tools, timeout)
        except ProviderError as exc:
            # Store the failure class only; provider detail may carry bodies.
            step.update({"response_message": None, "usage": None,
                         "served_model": self.served_model,
                         "provider_error": type(exc).__name__,
                         "transient": bool(getattr(exc, "transient", False))})
            self.data["steps"].append(step)
            self._write()
            raise
        step.update({"response_message": copy.deepcopy(message),
                     "usage": copy.deepcopy(usage), "served_model": self.served_model})
        self.data["steps"].append(step)
        self._write()
        return message, usage

    def set_result(self, summary):
        self.data["expected"] = _expected(summary)
        self._write()

    def finalize(self):
        self.data["complete"] = True
        self.data["content_sha256"] = content_sha256(self.data)
        self._write()


def load_recording(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise IncompatibleRecording("unsupported recording schema_version")
    for key in ("header", "steps"):
        if key not in data:
            raise IncompatibleRecording(f"recording missing {key}")
    validate_recording(data)
    return data


def validate_recording(data):
    if (not isinstance(data.get("header"), dict) or not isinstance(data.get("steps"), list)
            or not isinstance(data["header"].get("config", {}), dict)
            or not isinstance(data.get("complete"), bool)):
        raise IncompatibleRecording("invalid header, steps, config or completion flag")
    for index, step in enumerate(data["steps"], 1):
        if (not isinstance(step, dict) or step.get("index") != index
                or not isinstance(step.get("request_sha256"), str)
                or not isinstance(step.get("tools_sha256"), str)
                or (not step.get("provider_error") and not isinstance(step.get("response_message"), dict))):
            raise IncompatibleRecording(f"invalid recording step {index}")
    if data.get("complete") and not isinstance(data.get("expected"), dict):
        raise IncompatibleRecording("completed recording needs expected verdict")


FINGERPRINT_KEYS = ("system_prompt_sha256", "tools_sha256", "harness_source_sha256")


def content_sha256(recording):
    """Digest a finished recording carries over its header, steps and expected verdict."""
    return _sha256(canonical({k: recording.get(k) for k in ("schema_version", "header", "steps", "expected")}))


def verify_integrity(recording):
    """Raise IncompatibleRecording unless a finished recording is exactly what was written.

    rerun replays a recording only after this check. An edit that leaves the
    verdict unchanged (usage, served model, a removed fingerprint) would
    otherwise replay as a match. The digest detects damage and edits; it is not
    a signature and does not authenticate who wrote the file.
    """
    if not recording.get("complete"):
        return
    if recording.get("content_sha256") != content_sha256(recording):
        raise IncompatibleRecording("recording content does not match its content_sha256")
    config = recording["header"].get("config") or {}
    missing = [key for key in FINGERPRINT_KEYS if recording["steps"] and not isinstance(config.get(key), str)]
    if missing:
        raise IncompatibleRecording(f"recording has no {missing[0]} fingerprint")


def recording_sha256(recording):
    """sha256 of the recording's canonical JSON (formatting/line-ending independent)."""
    return _sha256(canonical(recording))


class ReplayProvider:
    """Serve recorded replies; raise ReplayError on any divergence.

    ``is_replay`` and ``replay_of`` make loop.run mark the summary
    ``replay: true`` so reporting never counts a replay as a model result.
    """

    is_replay = True

    def __init__(self, path, allow_incomplete=False):
        self.recording = path if isinstance(path, dict) else load_recording(path)
        validate_recording(self.recording)
        if not self.recording.get("complete") and not allow_incomplete:
            raise ReplayError("recording is incomplete (complete: false)")
        self.replay_of = recording_sha256(self.recording)
        self.steps = self.recording["steps"]
        self.position = 0
        self.served_model = None

    def describe(self):
        return copy.deepcopy(self.recording["header"].get("config") or {})

    @property
    def reasoning_effort(self):
        return (self.recording["header"].get("config") or {}).get("reasoning_effort")

    @property
    def seed(self):
        return (self.recording["header"].get("config") or {}).get("seed")

    def complete(self, messages, tools, timeout):
        index = self.position + 1
        if self.position >= len(self.steps):
            raise ReplayError(f"recording truncated at step {index}")
        step = self.steps[self.position]
        if request_sha256(messages) != step.get("request_sha256"):
            raise ReplayError(f"request diverged at step {index}")
        if tools_sha256(tools) != step.get("tools_sha256"):
            raise ReplayError(f"tool schemas diverged at step {index}")
        self.position += 1
        self.served_model = step.get("served_model")
        if step.get("provider_error"):
            # Reproduce a recorded provider failure, not a replay failure.
            raise ProviderError(f"recorded provider failure at step {index}",
                                transient=bool(step.get("transient", False)))
        return copy.deepcopy(step["response_message"]), copy.deepcopy(step.get("usage"))


def current_config(recorded_config=None, task=None):
    """Fingerprints the current harness would send, for check_compatible."""
    from harness.agent import loop, providers
    config = {}
    framing = (recorded_config or {}).get("framing") or "legacy-v1"
    surface = (recorded_config or {}).get("surface") or "api"
    profile = loop.task_profile(task) if task is not None else (recorded_config or {}).get("tool_profile", "core-v1")
    config["system_prompt_sha256"] = _sha256(loop.system_prompt(framing, profile))
    config["tools_sha256"] = tools_sha256(loop.attempt_schemas(profile, surface))
    config["harness_source_sha256"] = loop.harness_source_sha256()
    if (recorded_config or {}).get("provider") == "local":
        # max_tokens is configurable per run (a budget's output bound) and is
        # carried in the recorded header; the harness defaults are compared.
        for key in ("temperature", "tool_choice"):
            value = getattr(providers, key.upper(), None)
            if value is not None:
                config[key] = value
    return config


def check_compatible(recording, task, config):
    """Raise IncompatibleRecording when the recording cannot replay `task`."""
    header = recording["header"]
    if header.get("task_id") != task.metadata.get("id"):
        raise IncompatibleRecording("task_id mismatch")
    if header.get("task_hash") != task.digest:
        raise IncompatibleRecording("task_hash mismatch")
    if (header.get("suite_manifest_sha256") is not None
            and header["suite_manifest_sha256"] != manifest_sha256(task.metadata["suite"])):
        raise IncompatibleRecording("suite manifest mismatch")
    recorded = header.get("config") or {}
    for key in ("system_prompt_sha256", "tools_sha256", "harness_source_sha256") + SAMPLING_KEYS:
        if key in config and key in recorded and config[key] != recorded[key]:
            raise IncompatibleRecording(f"{key} mismatch")


def compare_expected(recording, summary):
    """Return {field: {expected, actual}} for every differing field."""
    expected = recording.get("expected") or {}
    actual = _expected(summary)
    return {k: {"expected": expected.get(k), "actual": actual[k]}
            for k in actual if expected.get(k) != actual[k]}



def build_provider(task, model, base_url=None, surface="api"):
    """Construct the provider the way loop.run does when none is passed."""
    from harness.agent.providers import LocalProvider, ReferenceProvider
    if model == "mock:reference":
        if surface == "browser":
            from harness.browser.reference import BrowserScriptProvider, to_browser_plan
            return BrowserScriptProvider(to_browser_plan(task.reference, (task.world or {}).get("tool_profile", "core-v1")))
        return ReferenceProvider(task.reference)
    if model.startswith("local:"):
        return LocalProvider(model.removeprefix("local:"), base_url)
    raise ValueError("Use mock:reference or local:<model-name>")


def recording_path(directory, task, repeat_index):
    """``<task_id>-r<repeat_index>.recording.json``; repeat_index is 0-based like the batch."""
    return Path(directory) / f"{task.metadata['id']}-r{repeat_index}.recording.json"


def record_attempt(task, model, output_dir, record_dir, repeat_index, base_url=None,
                   max_steps=None, timeout=600, batch_id=None, planned_repeats=None,
                   suite_manifest_sha256=None, provider=None, budget=None, surface="api",
                   browser_factory=None, framing="legacy-v1", observer=None, call_timeout=120,
                   provider_retries=0):
    """Run one attempt through a RecordingProvider; returns the summary.

    Batch fields are forwarded to loop.run unchanged, so a recorded attempt
    is accounted in its batch exactly like an unrecorded one. ``provider``
    overrides the provider built from ``model`` (tests, scripted agents).
    """
    from harness.agent.loop import run
    inner = provider if provider is not None else build_provider(task, model, base_url, surface)
    recorder = RecordingProvider(inner, recording_path(record_dir, task, repeat_index),
                                 task_id=task.metadata["id"], task_hash=task.digest,
                                 model=model, max_steps=max_steps, timeout_s=timeout,
                                 batch_id=batch_id, repeat_index=repeat_index)
    recorder.data["header"]["suite_manifest_sha256"] = suite_manifest_sha256
    recorder.data["header"]["surface"] = surface
    recorder.data["header"]["framing"] = framing
    recorder.data["header"]["call_timeout_s"] = call_timeout
    recorder.data["header"]["provider_retries"] = provider_retries
    recorder.data["header"]["config"]["call_timeout_s"] = call_timeout
    recorder.data["header"]["config"]["provider_retries"] = provider_retries
    summary = run(task, model, output_dir, base_url, max_steps, timeout, provider=recorder,
                  batch_id=batch_id, repeat_index=repeat_index, planned_repeats=planned_repeats,
                  suite_manifest_sha256=suite_manifest_sha256, budget=budget, surface=surface,
                  browser_factory=browser_factory, framing=framing, observer=observer, call_timeout=call_timeout,
                  provider_retries=provider_retries)
    recorder.set_result(summary)
    recorder.finalize()
    return summary


def find_task(task_id, suite=None):
    from harness.tasks import ROOT, suite_tasks
    suites = [suite] if suite else sorted(
        p.name for p in (ROOT / "tasks").iterdir() if p.is_dir())
    for name in suites:
        for task in suite_tasks(name):
            if task.metadata.get("id") == task_id:
                return task
    return None


def rerun(path, suite=None, output_dir=None, allow_incomplete=False, browser_mode="isolated"):
    """Replay a recording; returns (exit_code, report). 0 only on exact match.

    Exit codes: 0 match, 1 result mismatch, 2 recording unusable or
    incompatible with the current task/harness.
    """
    from harness.agent.loop import run
    try:
        data = load_recording(path)
        verify_integrity(data)
        header = data["header"]
        task = find_task(header.get("task_id"), suite)
        if task is None:
            raise IncompatibleRecording(f"task {header.get('task_id')!r} not found")
        check_compatible(data, task, current_config({**(header.get("config") or {}),
                                                     "surface": header.get("surface") or "api",
                                                     "framing": header.get("framing") or "legacy-v1"}, task))
        provider = ReplayProvider(data, allow_incomplete=allow_incomplete)
    except (IncompatibleRecording, ReplayError, OSError, ValueError, TypeError, KeyError) as exc:
        return 2, {"recording": str(path), "result": "incompatible",
                   "detail": f"{type(exc).__name__}: {exc}"}
    kwargs = {"provider": provider}
    if header.get("max_steps") is not None:
        kwargs["max_steps"] = header["max_steps"]
    if header.get("timeout_s") is not None:
        kwargs["timeout"] = header["timeout_s"]
    if header.get("call_timeout_s") is not None:
        kwargs["call_timeout"] = header["call_timeout_s"]
    recorded_retries = header.get("provider_retries")
    transient_steps = sum(1 for s in data["steps"] if s.get("provider_error") and s.get("transient"))
    if isinstance(recorded_retries, int) and recorded_retries >= 0:
        kwargs["provider_retries"] = recorded_retries
    elif transient_steps:
        kwargs["provider_retries"] = transient_steps
    model = header.get("model") or "mock:reference"
    kwargs["surface"] = header.get("surface") or "api"
    kwargs["framing"] = header.get("framing") or "legacy-v1"
    if kwargs["surface"] == "browser":
        # Replay is never a model score: the engine's observations are the same
        # code in either mode, so a direct replay is a faithful offline check.
        from harness.browser.session import direct_factory, isolated_validation_factory
        kwargs["browser_factory"] = direct_factory if browser_mode == "direct" else isolated_validation_factory
    if output_dir is None:
        # Keep replays out of runs/ by default so `report` never double-counts them.
        with tempfile.TemporaryDirectory() as directory:
            summary = run(task, model, directory, **kwargs)
    else:
        summary = run(task, model, output_dir, **kwargs)
    diff = compare_expected(data, summary)
    if provider.position != len(provider.steps):
        diff["replayed_steps"] = {"expected": len(provider.steps), "actual": provider.position}
    report = {"recording": str(path), "task_id": task.metadata["id"],
              "result": "match" if not diff else "mismatch",
              "replay_of": provider.replay_of,
              "replayed_steps": provider.position, "recorded_steps": len(provider.steps),
              "status": summary.get("status"), "mismatch": diff}
    return (0 if not diff else 1), report
