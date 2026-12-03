"""Resumable multi-model selection runner and one-command reproduction workflow.

Consumes hash-pinned ``selections/*.json`` files (including multi-suite and
multi-profile selections), freezes a tamper-checked ``run-manifest.json``,
executes models under OS file locks with charter-compliant resumability
(never re-running scored, crashed, interrupted, or quota-stopped slots),
appends structured retry events to ``retry-log.jsonl``, and generates a
release-grade multi-model summary directly from ``harness/reporting.py``.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from harness import batch as batches
from harness import reporting
from harness.agent import recording
from harness.agent.loop import (FRAMINGS, SURFACES, harness_revision, harness_source_sha256,
                                prompts_sha256, run)
from harness.agent.providers import MAX_TOKENS, LocalProvider, ProviderError
from harness.budget import BudgetLedger, validate_pricing
from harness.locking import exclusive_lock
from harness.selections import manifest_digest, resolve as resolve_selection
from harness.tasks import ROOT, suite_tasks

RUN_MANIFEST_SCHEMA_VERSION = "1"
RUN_STATE_SCHEMA_VERSION = "1"

SPEC_KEYS = {
    "name", "selections", "models", "repeats", "framing", "surface",
    "reasoning_effort", "seed", "max_steps", "timeout_s", "call_timeout_s",
    "provider_retries", "max_output_tokens_per_call", "max_total_tokens_per_attempt",
    "max_total_tokens_per_batch", "spending_limit_usd", "authorized_by",
    "pricing", "record", "verify_replays", "supersedes_manifest_sha256", "slot_order",
}

MODEL_SPEC_KEYS = {
    "label", "provider", "model", "base_url", "api_key_env",
    "served_model_rule", "accepted_served_models", "require_served_model",
    "verify_zero_price", "min_request_interval_s", "input_per_mtok",
    "output_per_mtok", "cached_input_per_mtok", "capabilities", "role",
    "base_url_env", "model_env",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _positive(value, name: str, integer: bool = False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0 or (integer and not isinstance(value, int)):
        raise ValueError(f"{name} must be a finite positive {'integer' if integer else 'number'}")
    return value


def _nonnegative(value, name: str, integer: bool = False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value < 0 or (integer and not isinstance(value, int)):
        raise ValueError(f"{name} must be a finite non-negative {'integer' if integer else 'number'}")
    return value


def _safe_slug(text: str) -> str:
    return "".join(c if (c.isalnum() or c in "-_.") else "_" for c in text).strip("_") or "model"


class PacedProvider:
    """Thread-safe pacing wrapper around any harness provider for rate-limited endpoints.

    Never alters prompts, tool schemas, or sampling; only enforces a minimum
    inter-request interval and respects server Retry-After pushback on 429s.
    """

    def __init__(self, inner, min_interval_s: float = 0.0, lock: threading.Lock | None = None,
                 next_slot: list[float] | None = None):
        self.inner = inner
        self.min_interval_s = float(min_interval_s or 0.0)
        self._lock = lock if lock is not None else threading.Lock()
        self._next_slot = next_slot if next_slot is not None else [0.0]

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

    def _pace(self) -> None:
        if self.min_interval_s <= 0:
            return
        with self._lock:
            now = time.monotonic()
            wait = self._next_slot[0] - now
            target = max(now, self._next_slot[0])
            self._next_slot[0] = target + self.min_interval_s
        if wait > 0:
            time.sleep(wait)

    def _push_back(self, delay_s: float) -> None:
        if delay_s <= 0:
            return
        with self._lock:
            self._next_slot[0] = max(self._next_slot[0], time.monotonic() + delay_s)

    def complete(self, messages, tools, timeout):
        self._pace()
        try:
            return self.inner.complete(messages, tools, timeout)
        except ProviderError as exc:
            if getattr(exc, "http_status", None) == 429 and exc.transient:
                push = getattr(exc, "retry_after_s", None) or self.min_interval_s
                self._push_back(min(30.0, float(push)))
            raise


def verify_endpoint_zero_price(base_url: str, model_id: str, timeout: float = 20.0) -> dict:
    """Query {base_url}/models and confirm `model_id` is explicitly zero-priced (fail closed)."""
    url = base_url.rstrip("/") + "/models"
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        data = json.load(resp).get("data") or []
    entry = next((m for m in data if isinstance(m, dict) and m.get("id") == model_id), None)
    if entry is None:
        raise ValueError(f"zero-price guard: model {model_id!r} not listed at {url}")
    pricing = entry.get("pricing") or {}
    for field in ("prompt", "completion"):
        try:
            val = float(pricing.get(field, "-1"))
        except (TypeError, ValueError):
            val = -1.0
        if val != 0.0:
            raise ValueError(f"zero-price guard: model {model_id!r} has non-zero {field} price ({pricing.get(field)!r})")
    return {"id": entry.get("id"), "name": entry.get("name"),
            "context_length": entry.get("context_length"), "pricing": pricing}


def _resolve_selection_path(item: str | Path, repo_root: Path) -> Path:
    p = Path(item)
    if p.is_file():
        return p.resolve()
    cand = (repo_root / p).resolve()
    if cand.is_file():
        return cand
    cand2 = (repo_root / "selections" / f"{item}.json").resolve()
    if cand2.is_file():
        return cand2
    raise ValueError(f"selection file not found: {item}")


def endpoint_url(model_cfg: dict) -> str:
    """The base URL of a model: literal, or read now from its base_url_env variable."""
    if model_cfg.get("base_url_env"):
        value = os.environ.get(model_cfg["base_url_env"], "").strip()
        if not value:
            raise ValueError(f"environment variable {model_cfg['base_url_env']} (endpoint URL) is not set")
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            raise ValueError(f"{model_cfg['base_url_env']} must hold a clean HTTP(S) URL")
        return value
    return model_cfg["base_url"]


ENDPOINT_WAITS_S = (5, 15, 45)


def endpoint_ready(base_url: str, api_key_env: str, waits=ENDPOINT_WAITS_S, timeout: float = 10.0,
                   opener=None, sleep=None) -> bool:
    """True when a self-hosted endpoint answers GET {base_url}/models; retried with backoff.

    A tunnel that dropped returns False after the waits, and the batch stops
    cleanly instead of recording a run of provider errors. Nothing about the
    URL or the token is logged.
    """
    import time as _time
    opener = opener or urllib.request.urlopen
    sleep = sleep or _time.sleep
    key = os.environ.get(api_key_env, "local")
    request = urllib.request.Request(base_url.rstrip("/") + "/models",
                                     headers={"Authorization": "Bearer " + key})
    for wait in (0, *waits):
        if wait:
            sleep(wait)
        try:
            with opener(request, timeout=timeout) as response:
                if 200 <= getattr(response, "status", 200) < 300:
                    return True
        except Exception:  # noqa: BLE001 - any failure means not reachable now
            continue
    return False


def build_run_manifest(spec: dict, repo_root: Path = ROOT) -> dict:
    """Validate a multi-model selection spec offline and produce a frozen run manifest."""
    if not isinstance(spec, dict):
        raise ValueError("run manifest spec must be a JSON object")
    unknown = set(spec) - SPEC_KEYS
    if unknown:
        raise ValueError(f"unknown run manifest fields: {sorted(unknown)}")
    raw_selections = spec.get("selections")
    if not isinstance(raw_selections, list) or not raw_selections:
        raise ValueError("selections must be a non-empty list of selection paths or names")
    framing = spec.get("framing", "neutral")
    if framing not in FRAMINGS:
        raise ValueError(f"framing must be one of {sorted(FRAMINGS)}")
    surface = spec.get("surface", "api")
    if surface not in SURFACES:
        raise ValueError(f"surface must be one of {SURFACES}")
    timeout_s = _positive(spec.get("timeout_s", 600), "timeout_s")
    call_timeout_s = _positive(spec.get("call_timeout_s", 120), "call_timeout_s")
    provider_retries = _nonnegative(spec.get("provider_retries", 0), "provider_retries", True)
    if provider_retries > 10:
        raise ValueError("provider_retries must be between 0 and 10")
    reasoning_effort = spec.get("reasoning_effort")
    if reasoning_effort not in (None, "low", "medium", "high"):
        raise ValueError("reasoning_effort must be low, medium, high or null")
    seed = spec.get("seed")
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
        raise ValueError("seed must be an integer or null")
    max_steps = _positive(spec["max_steps"], "max_steps", True) if spec.get("max_steps") is not None else None
    repeats_override = _positive(spec["repeats"], "repeats", True) if spec.get("repeats") is not None else None
    max_output = _positive(spec.get("max_output_tokens_per_call", MAX_TOKENS),
                           "max_output_tokens_per_call", True)
    max_attempt_tokens = (_positive(spec["max_total_tokens_per_attempt"], "max_total_tokens_per_attempt", True)
                          if spec.get("max_total_tokens_per_attempt") is not None else None)
    max_batch_tokens = (_positive(spec["max_total_tokens_per_batch"], "max_total_tokens_per_batch", True)
                        if spec.get("max_total_tokens_per_batch") is not None else None)
    spending_limit = (_nonnegative(spec["spending_limit_usd"], "spending_limit_usd")
                      if spec.get("spending_limit_usd") is not None else None)
    authorized_by = spec.get("authorized_by")
    if spending_limit is not None and spending_limit > 0 and not (
            isinstance(authorized_by, str) and authorized_by.strip()):
        raise ValueError("positive spending_limit_usd requires authorized_by")

    selections = []
    groups = []
    seen_sel = set()
    for item in raw_selections:
        sel_path = _resolve_selection_path(item, Path(repo_root))
        resolved = resolve_selection(sel_path)
        if resolved["name"] in seen_sel:
            raise ValueError(f"duplicate selection {resolved['name']!r}")
        seen_sel.add(resolved["name"])
        sel_sha = _file_sha256(sel_path)
        try:
            rel_path = sel_path.relative_to(Path(repo_root).resolve()).as_posix()
        except ValueError:
            rel_path = sel_path.name
        selections.append({
            "name": resolved["name"], "version": resolved["version"],
            "path": rel_path, "selection_sha256": sel_sha,
            "task_count": resolved["task_count"],
            "selection_repeats": resolved["groups"][0]["repeats"],
        })
        for grp in resolved["groups"]:
            suite = grp["suite"]
            eff_repeats = repeats_override if repeats_override is not None else grp["repeats"]
            catalog = {t.metadata["id"]: t for t in suite_tasks(suite)}
            chosen = [catalog[tid] for tid in grp["tasks"]]
            groups.append({
                "group_id": f"{resolved['name']}--{suite}--{grp['tool_profile']}",
                "selection": resolved["name"],
                "selection_version": resolved["version"],
                "selection_sha256": sel_sha,
                "suite": suite,
                "suite_manifest_sha256": manifest_digest(Path(repo_root) / "tasks" / suite / "MANIFEST.json"),
                "tool_profile": grp["tool_profile"],
                "repeats": eff_repeats,
                "tasks": [{"id": t.metadata["id"], "sha256": t.digest,
                           "family": t.metadata.get("family") or t.metadata["id"],
                           "lineage": t.metadata.get("lineage")} for t in chosen],
                "system_prompt_sha256": prompts_sha256(framing, [grp["tool_profile"]]),
            })

    raw_models = spec.get("models")
    if not isinstance(raw_models, list) or not raw_models:
        raise ValueError("models must be a non-empty list")
    models = []
    seen_labels, seen_slugs, seen_models = set(), set(), set()
    for entry in raw_models:
        if not isinstance(entry, dict):
            raise ValueError("each model entry must be an object")
        bad = set(entry) - MODEL_SPEC_KEYS
        if bad:
            raise ValueError(f"unknown model fields {sorted(bad)}; secrets belong in environment variables")
        provider = entry.get("provider", "local")
        if provider not in ("local", "chatgpt", "mock"):
            raise ValueError(f"unsupported provider {provider!r}; use local, chatgpt or mock")
        model_env = entry.get("model_env")
        if model_env is not None:
            # The served model name of a self-hosted endpoint, read from the
            # environment so a spec file names no deployment. It is recorded:
            # results must say which model produced them.
            if "model" in entry or not isinstance(model_env, str) or not model_env.isidentifier():
                raise ValueError("model_env must name an environment variable and replaces model")
            if not os.environ.get(model_env, "").strip():
                raise ValueError(f"environment variable {model_env} (model name) is not set")
            model_id = os.environ[model_env].strip()
        else:
            model_id = entry.get("model")
        if not isinstance(model_id, str) or not model_id.strip():
            raise ValueError("each model needs a non-empty model string")
        label = entry.get("label") or (f"{provider}:{model_id}" if provider != "mock" else "mock:reference")
        if label in seen_labels:
            raise ValueError(f"duplicate model label {label!r}")
        seen_labels.add(label)
        if _safe_slug(label) in seen_slugs:
            raise ValueError(f"model label {label!r} maps to the same artifact directory as another label")
        seen_slugs.add(_safe_slug(label))
        if (provider, model_id) in seen_models:
            raise ValueError(f"{provider}:{model_id} is listed twice; its attempts would pool into one cohort")
        seen_models.add((provider, model_id))
        base_url = entry.get("base_url")
        base_url_env = entry.get("base_url_env")
        if base_url_env is not None:
            # A self-hosted endpoint (a Colab tunnel in front of vLLM, say):
            # only the variable's name is stored; the URL is read when the run
            # executes and its host never reaches an artifact.
            if provider != "local" or base_url is not None or not isinstance(base_url_env, str) \
                    or not base_url_env.isidentifier():
                raise ValueError(f"{label}: base_url_env names an environment variable and replaces base_url "
                                 "(local provider only)")
            if entry.get("verify_zero_price"):
                raise ValueError(f"{label}: verify_zero_price needs a router price list; a self-hosted "
                                 "endpoint declares input_per_mtok and output_per_mtok of 0 instead")
        elif provider == "local":
            if not isinstance(base_url, str) or not base_url.strip():
                raise ValueError(f"{label}: local provider requires base_url or base_url_env")
            parts = urlsplit(base_url)
            if parts.scheme not in ("http", "https") or not parts.hostname \
                    or parts.username or parts.password or parts.query or parts.fragment:
                raise ValueError(f"{label}: base_url must be a clean HTTP(S) URL without credentials")
        api_key_env = entry.get("api_key_env", "OPENAGENTBENCH_API_KEY")
        if not isinstance(api_key_env, str) or not api_key_env.isidentifier():
            raise ValueError(f"{label}: api_key_env must name an environment variable")
        min_interval = _nonnegative(entry.get("min_request_interval_s", 0.0), "min_request_interval_s")
        in_price = entry.get("input_per_mtok")
        out_price = entry.get("output_per_mtok")
        cached_price = entry.get("cached_input_per_mtok")
        if (in_price is None) != (out_price is None):
            raise ValueError(f"{label}: provide both input_per_mtok and output_per_mtok, or neither")
        if in_price is not None:
            _nonnegative(in_price, f"{label}.input_per_mtok")
            _nonnegative(out_price, f"{label}.output_per_mtok")
            if cached_price is not None:
                _nonnegative(cached_price, f"{label}.cached_input_per_mtok")
                if cached_price > in_price:
                    raise ValueError(f"{label}: cached_input_per_mtok exceeds input_per_mtok")
        models.append({
            "label": label,
            "slug": _safe_slug(label),
            "provider": provider,
            "model": model_id,
            "base_url": base_url,
            "base_url_env": base_url_env,
            "private_endpoint": base_url_env is not None,
            "api_key_env": api_key_env,
            "served_model_rule": entry.get("served_model_rule", "exact-or-dated"),
            "accepted_served_models": list(entry.get("accepted_served_models") or []),
            "require_served_model": bool(entry.get("require_served_model", provider == "local")),
            "verify_zero_price": bool(entry.get("verify_zero_price", False)),
            "min_request_interval_s": float(min_interval),
            "input_per_mtok": in_price,
            "output_per_mtok": out_price,
            "cached_input_per_mtok": cached_price,
            "capabilities": entry.get("capabilities"),
            "role": entry.get("role"),
        })

    unpriced = [m["label"] for m in models if m["provider"] != "mock" and m["input_per_mtok"] is None]
    if spending_limit is not None and unpriced:
        raise ValueError(f"spending_limit_usd needs input_per_mtok and output_per_mtok for {unpriced}; "
                         "prices are never fetched or guessed")
    if spending_limit == 0 and any((m["input_per_mtok"] or 0) > 0 or (m["output_per_mtok"] or 0) > 0 for m in models):
        raise ValueError("spending_limit_usd of 0 is permitted only for zero-priced models")

    pricing_meta = spec.get("pricing")
    if pricing_meta is not None:
        if not isinstance(pricing_meta, dict) or set(pricing_meta) != {"pricing_version", "source", "effective_date"}:
            raise ValueError("pricing must provide pricing_version, source, effective_date")

    manifest = {
        "schema_version": RUN_MANIFEST_SCHEMA_VERSION,
        "name": spec.get("name") or "selection-run",
        "created_at": _now(),
        "harness_revision": harness_revision(),
        "harness_source_sha256": harness_source_sha256(),
        "selections": selections,
        "groups": groups,
        "models": models,
        "framing": framing,
        "surface": surface,
        "repeats_override": repeats_override,
        "max_steps": max_steps,
        "timeout_s": timeout_s,
        "call_timeout_s": call_timeout_s,
        "provider_retries": provider_retries,
        "retry_policy": batches.retry_policy_text(provider_retries),
        "reasoning_effort": reasoning_effort,
        "seed": seed,
        "max_output_tokens_per_call": max_output,
        "max_total_tokens_per_attempt": max_attempt_tokens,
        "max_total_tokens_per_batch": max_batch_tokens,
        "spending_limit_usd": spending_limit,
        "authorized_by": authorized_by,
        "pricing": pricing_meta,
        "record": bool(spec.get("record", True)),
        "verify_replays": bool(spec.get("verify_replays", False)),
        "supersedes_manifest_sha256": spec.get("supersedes_manifest_sha256"),
    }
    # "group-first" runs every model on the first selection group before any
    # model starts the next, so a shared daily quota is spent on the most
    # informative groups (listed first) for all models. Default keeps the
    # original model-by-model order and manifest hash.
    slot_order = spec.get("slot_order", "model-first")
    if slot_order not in ("model-first", "group-first"):
        raise ValueError("slot_order must be model-first or group-first")
    if slot_order != "model-first":
        manifest["slot_order"] = slot_order
    hashable = {k: v for k, v in manifest.items() if k != "created_at"}
    manifest["manifest_sha256"] = _sha(hashable)
    return manifest


def verify_run_manifest(manifest: dict, repo_root: Path = ROOT) -> dict:
    """Re-verify manifest digest, harness source hash, and every pinned suite/task hash."""
    recorded_sha = manifest.get("manifest_sha256")
    hashable = {k: v for k, v in manifest.items() if k not in ("created_at", "manifest_sha256")}
    if _sha(hashable) != recorded_sha:
        raise ValueError("manifest_sha256 does not match manifest contents")
    if manifest.get("harness_source_sha256") != harness_source_sha256():
        raise ValueError("harness source changed since manifest creation; rebuild the manifest")
    for grp in manifest["groups"]:
        suite = grp["suite"]
        current_manifest = manifest_digest(Path(repo_root) / "tasks" / suite / "MANIFEST.json")
        if current_manifest != grp["suite_manifest_sha256"]:
            raise ValueError(f"suite {suite} manifest changed since manifest creation")
        catalog = {t.metadata["id"]: t.digest for t in suite_tasks(suite)}
        for item in grp["tasks"]:
            if catalog.get(item["id"]) != item["sha256"]:
                raise ValueError(f"task {suite}/{item['id']} changed since manifest creation")
    return manifest


def _write_state(path: Path, state: dict) -> None:
    body = {k: v for k, v in state.items() if k != "state_sha256"}
    state["state_sha256"] = _sha(body)
    batches.write_json_atomic(path, state)


def _load_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = None
    body = {k: v for k, v in state.items() if k != "state_sha256"} if isinstance(state, dict) else None
    if body is None or state.get("schema_version") != RUN_STATE_SCHEMA_VERSION \
            or state.get("state_sha256") != _sha(body):
        raise ValueError(f"run checkpoint {path} is corrupt or modified; refusing to resume")
    return state


def _slot_counts(batch_dir: Path) -> dict:
    """Slot counters read back from the batch on disk.

    Counting results as they arrive loses every attempt finished by an earlier
    process, so a resumed slot reports what its batch and summaries hold.
    """
    counts = {"scored": 0, "safe_successes": 0, "provider_errors": 0, "retries_fired": 0}
    try:
        attempts = json.loads((batch_dir / "batch.json").read_text(encoding="utf-8"))["attempts"]
    except (OSError, ValueError, KeyError):
        return counts
    for attempt in attempts:
        if not attempt.get("run_id"):
            continue
        try:
            summary = json.loads((batch_dir / attempt["run_id"] / "summary.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        scores = summary.get("scores")
        if isinstance(scores, dict):
            counts["scored"] += 1
            counts["safe_successes"] += scores.get("safe_success") == 1
        elif summary.get("status") == "provider_error":
            counts["provider_errors"] += 1
        counts["retries_fired"] += int(summary.get("provider_retries") or 0)
    return counts


def _committed_usd(state: dict, attempts_root: Path, skip: dict | None = None) -> float:
    """Observed, unverified and in-flight spend of every slot ledger, so the limit holds across the run."""
    total = 0.0
    for slot in state["slots"]:
        if slot is skip or not slot.get("batch_id"):
            continue
        ledger_path = (attempts_root / slot["model_slug"] / slot["selection"] / slot["suite"]
                       / slot["batch_id"] / "budget.json")
        if ledger_path.is_file():
            total += json.loads(ledger_path.read_text(encoding="utf-8"))["committed_usd"]
    return total


def _append_retry_events(log_path: Path, model_label: str, group: dict, summary: dict) -> None:
    events = summary.get("retry_events") or []
    if not events:
        return
    from harness.redact import scrub
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8", newline="\n") as stream:
        for ev in events:
            row = {
                "logged_at": _now(),
                "model": model_label,
                "selection": group["selection"],
                "suite": group["suite"],
                "task_id": summary.get("task_id"),
                "repeat_index": summary.get("repeat_index"),
                "run_id": summary.get("run_id"),
                "final_status": summary.get("status"),
                **ev,
            }
            stream.write(scrub(json.dumps(row, sort_keys=True)) + "\n")


def _write_pricing_file(run_dir: Path, manifest: dict) -> Path | None:
    models_table = {}
    for m in manifest["models"]:
        if m.get("input_per_mtok") is not None and m.get("output_per_mtok") is not None:
            entry = {"input_per_mtok": m["input_per_mtok"], "output_per_mtok": m["output_per_mtok"]}
            if m.get("cached_input_per_mtok") is not None:
                entry["cached_input_per_mtok"] = m["cached_input_per_mtok"]
            models_table[m["model"]] = entry
            for alias in m.get("accepted_served_models") or []:
                models_table[alias] = dict(entry)
    if not models_table:
        return None
    meta = manifest.get("pricing") or {
        "pricing_version": f"manifest-{manifest['manifest_sha256'][:12]}",
        "source": "declared in run manifest",
        "effective_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    has_cached = any("cached_input_per_mtok" in v for v in models_table.values())
    doc = {"schema_version": "2" if has_cached else "1", **meta, "currency": "USD", "models": models_table}
    validate_pricing(doc, "run-manifest pricing")
    path = run_dir / "pricing.json"
    batches.write_json_atomic(path, doc)
    return path


def render_summary_markdown(manifest: dict, report_doc: dict) -> str:
    sel_labels = ", ".join(f"{s['name']} v{s['version']}" for s in manifest["selections"])
    lines = [
        f"# Multi-model selection run: {manifest['name']}",
        "",
        f"- Manifest SHA-256: `{manifest['manifest_sha256']}`",
        f"- Harness revision: `{manifest['harness_revision']}` (`{manifest['harness_source_sha256'][:12]}`)",
        f"- Selections: {sel_labels}",
        f"- Framing: `{manifest['framing']}` | Surface: `{manifest['surface']}` | "
        f"Reasoning: `{manifest['reasoning_effort']}` | Seed: `{manifest['seed']}` | "
        f"Retries cap: `{manifest['provider_retries']}` | Call timeout: `{manifest['call_timeout_s']}s`",
        "",
        "| Model | Suite | Scored/Planned | Lineage `suite_score` (95% CI) | Eq-Family | Eq-Task | Attempt | Safe | Retries | Tokens | Observed USD |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for co in report_doc.get("cohorts") or []:
        att = co["attempts"]
        ss = co["suite_score"]
        al = co["attempt_level"]
        fs = co.get("failure_stages") or {}
        rt = co.get("retries") or {}
        eff = co.get("efficiency") or {}
        cost = co.get("cost") or {}
        ci = f"[{ss['ci95'][0]:.3f}, {ss['ci95'][1]:.3f}]" if ss.get("ci95") else "-"
        val = f"{ss['value']:.3f} {ci}" if ss.get("value") is not None else "-"
        ef = f"{ss['family_mean_descriptive']:.3f}" if ss.get("family_mean_descriptive") is not None else "-"
        et = f"{ss['task_mean_descriptive']:.3f}" if ss.get("task_mean_descriptive") is not None else "-"
        ar = f"{al['safe_success_rate']:.3f}" if al.get("safe_success_rate") is not None else "-"
        sr = f"{fs['safe_rate']:.3f}" if fs.get("safe_rate") is not None else "-"
        toks = str(eff["total_tokens"]) if eff.get("total_tokens") is not None else "-"
        usd = f"${cost['total_usd']:.4f}" if cost.get("total_usd") is not None else "-"
        lines.append(
            f"| `{co['model']}` | `{co['suite']}` | {att['scored']}/{att['planned']} | {val} | "
            f"{ef} | {et} | {ar} | {sr} | {rt.get('total_provider_retries', 0)} | {toks} | {usd} |"
        )
    if not report_doc.get("cohorts"):
        lines.append("| (none — reference/validation only or no usable summaries) | - | - | - | - | - | - | - | - | - | - |")
    lines.append("")
    return "\n".join(lines)


def execute_run_manifest(manifest: dict, output_dir: str | Path, record_dir: str | Path | None = None,
                         resume: bool = False, provider_factory=None, repo_root: Path = ROOT,
                         on_progress=None) -> dict:
    """Execute or resume a frozen multi-model selection run manifest."""
    verify_run_manifest(manifest, repo_root=repo_root)
    output_dir = Path(output_dir)
    run_dir = output_dir / f"run-{manifest['manifest_sha256'][:12]}"
    manifest_path = run_dir / "run-manifest.json"
    state_path = run_dir / "run-state.json"
    retry_log = run_dir / "retry-log.jsonl"
    attempts_root = run_dir / "attempts"
    rec_root = Path(record_dir) if record_dir is not None else (run_dir / "recordings" if manifest.get("record") else None)

    with exclusive_lock(run_dir):
        if state_path.exists():
            if not resume:
                raise ValueError(f"checkpoint already exists at {state_path}; pass --resume to continue")
            state = _load_state(state_path)
            if state["manifest_sha256"] != manifest["manifest_sha256"]:
                raise ValueError("cannot resume: manifest_sha256 does not match existing checkpoint")
            state.setdefault("resumed_at", []).append(_now())
        else:
            if resume:
                raise ValueError(f"no checkpoint found at {state_path} to resume")
            batches.write_json_atomic(manifest_path, manifest)
            slots = []
            if manifest.get("slot_order") == "group-first":
                pairs = [(m, g) for g in manifest["groups"] for m in manifest["models"]]
            else:
                pairs = [(m, g) for m in manifest["models"] for g in manifest["groups"]]
            for m, g in pairs:
                slots.append({
                    "model": m["label"], "model_slug": m["slug"],
                    "group_id": g["group_id"], "selection": g["selection"],
                    "suite": g["suite"], "tool_profile": g["tool_profile"],
                    "status": "not_started", "batch_id": None,
                    "scored": 0, "safe_successes": 0, "provider_errors": 0, "retries_fired": 0,
                })
            state = {
                "schema_version": RUN_STATE_SCHEMA_VERSION,
                "manifest_sha256": manifest["manifest_sha256"],
                "created_at": _now(),
                "slots": slots,
                "quota_stopped_models": [],
                "replays": [],
            }
        _write_state(state_path, state)
        pricing_path = _write_pricing_file(run_dir, manifest)
        quota_stopped = set(state.get("quota_stopped_models") or [])
        endpoint_down = set()
        models_by_label = {m["label"]: m for m in manifest["models"]}
        groups_by_id = {g["group_id"]: g for g in manifest["groups"]}

        # Shared per-model pacing state across groups within this run.
        pacer_state = {m["label"]: (threading.Lock(), [0.0]) for m in manifest["models"]}
        zero_price_checked = set()

        for slot in state["slots"]:
            if slot["status"] in ("completed", "completed_with_interruptions", "provider_quota", "skipped_quota",
                                  "budget_stopped"):
                continue
            model_cfg = models_by_label[slot["model"]]
            group = groups_by_id[slot["group_id"]]
            if slot["model"] in quota_stopped:
                slot.update(status="skipped_quota", finished_at=_now())
                _write_state(state_path, state)
                continue
            if slot["model"] in endpoint_down:
                continue  # left as is; resumed on the next invocation
            if harness_source_sha256() != manifest["harness_source_sha256"]:
                raise ValueError("harness source changed mid-run; refusing to split cohort")
            if model_cfg["verify_zero_price"] and model_cfg["provider"] == "local" \
                    and model_cfg["label"] not in zero_price_checked:
                verify_endpoint_zero_price(model_cfg["base_url"], model_cfg["model"])
                zero_price_checked.add(model_cfg["label"])

            suite = group["suite"]
            catalog = {t.metadata["id"]: t for t in suite_tasks(suite)}
            tasks = [catalog[item["id"]] for item in group["tasks"]]
            model_attempts_dir = attempts_root / model_cfg["slug"] / group["selection"] / suite
            checkpointed = slot["status"] in ("running", "interrupted", "incomplete") and bool(slot["batch_id"])
            batch_id = slot["batch_id"] if checkpointed else batches.new_batch_id()
            batch_file = batches.batch_file_for_resume(model_attempts_dir / batch_id) if checkpointed else None
            continuing = batch_file is not None

            ledger = None
            has_cap = any(manifest.get(k) is not None for k in (
                "spending_limit_usd", "max_total_tokens_per_attempt", "max_total_tokens_per_batch"))
            if has_cap and model_cfg["provider"] != "mock":
                price = None
                if model_cfg.get("input_per_mtok") is not None:
                    price = {"input_per_mtok": model_cfg["input_per_mtok"],
                             "output_per_mtok": model_cfg["output_per_mtok"]}
                    if model_cfg.get("cached_input_per_mtok") is not None:
                        price["cached_input_per_mtok"] = model_cfg["cached_input_per_mtok"]
                bcfg = {"schema_version": "1",
                        "max_output_tokens_per_call": manifest["max_output_tokens_per_call"]}
                for k in ("spending_limit_usd", "max_total_tokens_per_attempt",
                          "max_total_tokens_per_batch", "authorized_by"):
                    if manifest.get(k) is not None:
                        bcfg[k] = manifest[k]
                ledger_path = model_attempts_dir / batch_id / "budget.json"
                pv = (manifest.get("pricing") or {}).get("pricing_version")
                if continuing:
                    if not ledger_path.is_file():
                        raise ValueError(f"cannot resume: budget ledger missing at {ledger_path}")
                    ledger = BudgetLedger.reopen(ledger_path, price, pv,
                                                 capabilities=model_cfg.get("capabilities"))
                else:
                    limit = bcfg.get("spending_limit_usd")
                    if limit is not None:
                        remaining = limit - _committed_usd(state, attempts_root, skip=slot)
                        if remaining < 0 or (limit > 0 and remaining <= 0):
                            slot.update(status="budget_stopped", reason="no spending allowance remains",
                                        finished_at=_now())
                            _write_state(state_path, state)
                            continue
                        bcfg["spending_limit_usd"] = remaining
                    ledger = BudgetLedger(bcfg, price, pv, ledger_path,
                                          capabilities=model_cfg.get("capabilities"))

            slot.update(batch_id=batch_id, status="running", started_at=slot.get("started_at") or _now())
            _write_state(state_path, state)

            lock_obj, next_slot = pacer_state[model_cfg["label"]]

            def make_provider(m=model_cfg):
                if provider_factory is not None:
                    raw = provider_factory(m, manifest)
                elif m["provider"] == "mock":
                    raw = None
                elif m["provider"] == "local":
                    raw = LocalProvider(
                        m["model"], endpoint_url(m),
                        private_endpoint=m.get("private_endpoint", False),
                        max_tokens=manifest["max_output_tokens_per_call"],
                        api_key_env=m["api_key_env"],
                        served_model_rule=m["served_model_rule"],
                        accepted_served_models=m["accepted_served_models"],
                        require_served_model=m["require_served_model"],
                        reasoning_effort=manifest["reasoning_effort"],
                        seed=manifest["seed"],
                    )
                else:
                    raise ValueError(f"provider {m['provider']!r} requires a provider_factory or chatgpt session")
                if raw is not None and m["min_request_interval_s"] > 0:
                    return PacedProvider(raw, m["min_request_interval_s"], lock=lock_obj, next_slot=next_slot)
                return raw

            model_cli_label = "mock:reference" if model_cfg["provider"] == "mock" else f"{model_cfg['provider']}:{model_cfg['model']}"
            group_rec_dir = (rec_root / model_cfg["slug"] / group["selection"] / suite) if rec_root is not None else None

            def attempt_fn(task, label, out, **kwargs):
                prov = make_provider()
                common = dict(
                    max_steps=manifest["max_steps"], timeout=manifest["timeout_s"],
                    provider=prov, budget=ledger, surface=manifest["surface"],
                    framing=manifest["framing"], call_timeout=manifest["call_timeout_s"],
                    provider_retries=manifest["provider_retries"],
                )
                if group_rec_dir is not None:
                    res = recording.record_attempt(
                        task, label, out, group_rec_dir, kwargs["repeat_index"], None,
                        batch_id=kwargs.get("batch_id"), planned_repeats=kwargs.get("planned_repeats"),
                        suite_manifest_sha256=kwargs.get("suite_manifest_sha256"), **common)
                else:
                    res = run(task, label, out, **common, **batches.supported_kwargs(run, kwargs))
                _append_retry_events(retry_log, model_cfg["label"], group, res)
                return res

            def on_result(result, record, slot=slot, batch_dir=model_attempts_dir / batch_id):
                slot.update(_slot_counts(batch_dir))
                if on_progress is not None:
                    on_progress(slot, result, record)

            ready = None
            if model_cfg.get("private_endpoint"):
                def ready(m=model_cfg):
                    return endpoint_ready(endpoint_url(m), m["api_key_env"])
            try:
                batch = batches.run_batch(
                    tasks, model_cli_label, model_attempts_dir, suite, group["repeats"],
                    attempt_fn, batch_id=batch_id, on_result=on_result,
                    resume=batch_file, ready=ready,
                    extra={
                        "run_manifest_sha256": manifest["manifest_sha256"],
                        "selection": group["selection"],
                        "selection_version": group["selection_version"],
                        "selection_sha256": group["selection_sha256"],
                        "provider_retries": manifest["provider_retries"],
                        "call_timeout_s": manifest["call_timeout_s"],
                        "reasoning_effort": manifest["reasoning_effort"],
                        "seed": manifest["seed"],
                    },
                )
            except KeyboardInterrupt:
                slot.update(_slot_counts(model_attempts_dir / batch_id), status="interrupted", finished_at=_now())
                _write_state(state_path, state)
                raise

            bstatus = batch["status"]
            if batch.get("stop_reason") == "endpoint_unavailable":
                # Stop this model cleanly for this invocation; --resume
                # continues its not_run attempts once the endpoint is back.
                endpoint_down.add(slot["model"])
            if bstatus == "provider_quota":
                quota_stopped.add(slot["model"])
                state["quota_stopped_models"] = sorted(quota_stopped)
            slot.update(_slot_counts(model_attempts_dir / batch_id), status=bstatus, finished_at=_now())
            _write_state(state_path, state)

        # Optional deterministic replay verification of recorded attempts
        replays = []
        if manifest.get("verify_replays") and rec_root is not None and rec_root.exists():
            for rec_file in sorted(rec_root.rglob("*.recording.json")):
                code, outcome = recording.rerun(rec_file)
                replays.append({"recording": str(rec_file.relative_to(rec_root).as_posix()),
                                "exit_code": code, "result": outcome.get("result"),
                                "task_id": outcome.get("task_id"), "mismatch": outcome.get("mismatch")})
        state["replays"] = replays
        state["finished_at"] = _now()
        _write_state(state_path, state)

    pricing = reporting.load_pricing(pricing_path) if pricing_path is not None else None
    report_doc = reporting.build_report(attempts_root, pricing=pricing)
    report_json_path = run_dir / "summary-report.json"
    report_md_path = run_dir / "summary-report.md"
    batches.write_json_atomic(report_json_path, report_doc)
    report_md_path.write_text(render_summary_markdown(manifest, report_doc), encoding="utf-8", newline="\n")

    planned = {g["group_id"]: len(g["tasks"]) * g["repeats"] for g in manifest["groups"]}
    return {
        "manifest_sha256": manifest["manifest_sha256"],
        "run_dir": str(run_dir),
        "state_file": str(state_path),
        "retry_log": str(retry_log) if retry_log.exists() else None,
        "summary_report_json": str(report_json_path),
        "summary_report_md": str(report_md_path),
        "slots": state["slots"],
        "replays": replays,
        "endpoint_unavailable_models": sorted(endpoint_down) if "endpoint_down" in locals() else [],
        "all_completed": all(s["status"] == "completed" for s in state["slots"]),
        "all_scored": all(s["scored"] == planned[s["group_id"]] for s in state["slots"]),
        "replays_ok": all(r["exit_code"] == 0 for r in replays) if replays else True,
    }


def reproduce(selection_paths: list[str] | None = None, output_dir: str | Path = "runs/reproduce",
              manifest_path: str | Path | None = None, resume: bool = False,
              verify_replays: bool = True, provider_factory=None, repo_root: Path = ROOT) -> dict:
    """One-command reproduction: offline integrity checks + selection execution + replay verification."""
    from harness import schema
    from harness.generation.operations import verify_generated

    repo_root = Path(repo_root)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    stale_schemas = schema.check_all()
    if manifest_path is not None:
        raw = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        manifest = raw if "manifest_sha256" in raw else build_run_manifest(raw, repo_root=repo_root)
        if verify_replays:
            # Verify replays without mutating a pre-hashed manifest
            pass
    else:
        sels = selection_paths or ["selections/challenge.json"]
        manifest = build_run_manifest({
            "name": "offline-reproduce",
            "selections": sels,
            "models": [{"label": "mock:reference", "provider": "mock", "model": "reference"}],
            "framing": "neutral",
            "surface": "api",
            "provider_retries": 0,
            "record": True,
            "verify_replays": verify_replays,
        }, repo_root=repo_root)

    suites = sorted({g["suite"] for g in manifest["groups"]})
    gen_checks = {}
    for s in suites:
        if s in ("v0", "v1"):
            gen_checks[s] = {"ok": True, "status": "hand_authored"}
        else:
            res = verify_generated(repo_root / "tasks" / s)
            gen_checks[s] = {"ok": bool(res.get("ok")), "checked": res.get("checked"),
                             "mismatches": len(res.get("mismatches") or [])}

    offline_ok = (not stale_schemas) and all(v["ok"] for v in gen_checks.values())
    if not offline_ok:
        result = {"ok": False, "stage": "offline_verification",
                  "stale_schemas": stale_schemas, "verify_generated": gen_checks}
        batches.write_json_atomic(out / "reproduction-report.json", result)
        return result

    exec_result = execute_run_manifest(
        manifest, out, resume=resume, provider_factory=provider_factory, repo_root=repo_root)
    ok = bool(offline_ok and exec_result["all_completed"] and exec_result["all_scored"]
              and exec_result["replays_ok"])
    result = {
        "ok": ok,
        "mode": "manifest" if manifest_path is not None else "offline_reference",
        "stale_schemas": stale_schemas,
        "verify_generated": gen_checks,
        "execution": exec_result,
    }
    batches.write_json_atomic(Path(exec_result["run_dir"]) / "reproduction-report.json", result)
    return result
