"""Reproducible model pilots: plan (offline), authorize, execute, recover.

``plan_evaluation`` turns explicit choices into a frozen plan document whose
``plan_sha256`` an operator authorizes in writing. ``execute_plan`` runs the
models of an authorized plan in order under one cumulative spending limit.

Whole-plan recovery
-------------------
Execution keeps a checkpoint ``<output>/plan-<sha12>/plan-state.json``,
written atomically (with a content digest) before each model's batch starts
and after it ends. It records the original authorization (its digest and
limit), the model order, each model's batch id and status
(not_started/running/completed/completed_with_interruptions/budget_stopped/
incomplete/interrupted/skipped)
and what each committed. ``execute_plan(..., resume=True)`` (``run-plan
--resume``) requires the same plan and authorization, re-reads every
model's persisted ledger (an in-flight reservation becomes unverified spend),
resumes an interrupted or running batch without re-running any attempted,
crashed or interrupted attempt, and continues with the next model. The
remaining allowance is always the authorization minus everything committed
by all models, so recovery never needs a ledger edit or a higher ceiling.
The plan directory is held under an exclusive lock for the whole run: a
second concurrent invocation refuses instead of spending the same allowance.
"""
import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from harness.agent.loop import FRAMINGS, harness_source_sha256, system_prompt
from harness.agent.provider_contract import CapabilityError, validate_capabilities
from harness.batch import manifest_sha256, plan, write_json_atomic
from harness.budget import DEFAULT_OVERHEAD
from harness.tasks import suite_tasks

MAX_PLANNED_ATTEMPTS = 100000
PLAN_SCHEMA_VERSION = "2"
STATE_SCHEMA_VERSION = "1"
MODEL_FIELDS = {"model", "base_url", "api_key_env", "openrouter_provider", "input_per_mtok", "output_per_mtok", "cached_input_per_mtok",
                "role", "capabilities"}


def _positive(value, name, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0 or (integer and not isinstance(value, int)):
        raise ValueError(f"{name} must be a finite positive {'integer' if integer else 'number'}")
    return value


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def suite_tools_sha256(tasks, surface="api"):
    """One tool fingerprint per plan: every task of a suite must share a profile."""
    from harness.agent.loop import attempt_schemas, task_profile
    profiles = {task_profile(t) for t in tasks}
    if len(profiles) != 1:
        raise ValueError(f"suite mixes tool profiles {sorted(profiles)}; plan each profile separately")
    return hashlib.sha256(json.dumps(attempt_schemas(profiles.pop(), surface), sort_keys=True).encode()).hexdigest()


def plan_evaluation(spec):
    """Plan from explicit choices. Prices give a planning ceiling, not enforcement.

    Runtime enforcement is harness/budget.py; this ceiling only rejects plans
    whose worst case already exceeds the stated limit.
    """
    if not isinstance(spec, dict):
        raise ValueError("Pilot specification must be an object")
    allowed = {"suite", "models", "repeats", "max_steps", "timeout_s",
               "max_input_tokens_per_call", "max_output_tokens_per_call", "spending_limit_usd",
               "tasks", "pricing", "name", "surface", "framing", "exclusions", "failure_review",
               "human_assignments", "input_overhead_tokens_per_call"}
    if set(spec) - allowed:
        raise ValueError(f"Unknown pilot fields: {sorted(set(spec) - allowed)}")
    suite = spec.get("suite")
    if not isinstance(suite, str) or not suite or any(x in suite for x in ("/", "\\", "..")):
        raise ValueError("suite must be a local suite name")
    all_tasks = suite_tasks(suite)
    if not all_tasks or any(t.definition_error for t in all_tasks):
        raise ValueError("Suite must contain valid tasks")
    if len({t.metadata["id"] for t in all_tasks}) != len(all_tasks):
        raise ValueError("Suite task identifiers must be unique")
    surface = spec.get("surface", "api")
    framing = spec.get("framing", "legacy-v1")
    if surface not in ("api", "browser"):
        raise ValueError("surface must be api or browser")
    if framing not in FRAMINGS:
        raise ValueError(f"framing must be one of {sorted(FRAMINGS)}")
    if surface == "browser" and any((t.world or {}).get("tool_profile") != "connected-v1" for t in all_tasks):
        raise ValueError("the browser surface serves connected-v1 suites only")
    tasks = all_tasks
    if "tasks" in spec:
        chosen = spec["tasks"]
        known = {t.metadata["id"] for t in all_tasks}
        if not isinstance(chosen, list) or not chosen or len(set(chosen)) != len(chosen) \
                or not set(chosen) <= known:
            raise ValueError("tasks must be a non-empty list of distinct task ids in the suite")
        tasks = [t for t in all_tasks if t.metadata["id"] in chosen]
    exclusions = spec.get("exclusions", [])
    if not isinstance(exclusions, list) or not all(
            isinstance(e, dict) and set(e) == {"task_id", "reason"} and isinstance(e["reason"], str)
            and e["reason"].strip() for e in exclusions):
        raise ValueError("exclusions must be a list of {task_id, reason}")
    excluded = {e["task_id"] for e in exclusions}
    if excluded - {t.metadata["id"] for t in tasks}:
        raise ValueError("exclusions name tasks outside the plan")
    tasks = [t for t in tasks if t.metadata["id"] not in excluded]
    if not tasks:
        raise ValueError("every task is excluded")
    pricing = spec.get("pricing")
    if pricing is not None and (not isinstance(pricing, dict) or set(pricing) != {
            "pricing_version", "source", "effective_date"} or not all(
            isinstance(v, str) and v.strip() for v in pricing.values())):
        raise ValueError("pricing needs pricing_version, source and effective_date strings")
    manifest = manifest_sha256(suite)
    from harness.tasks import ROOT
    data = json.loads((ROOT / "tasks" / suite / "MANIFEST.json").read_text(encoding="utf-8"))
    if data.get("frozen") is not True or data.get("task_hashes") != {
            t.metadata["id"]: t.digest for t in all_tasks}:
        raise ValueError("Suite manifest is missing, unfrozen or stale")
    repeats = _positive(spec.get("repeats"), "repeats", True)
    steps = _positive(spec.get("max_steps"), "max_steps", True)
    timeout = _positive(spec.get("timeout_s"), "timeout_s")
    input_tokens = _positive(spec.get("max_input_tokens_per_call"), "max_input_tokens_per_call", True)
    output_tokens = _positive(spec.get("max_output_tokens_per_call"), "max_output_tokens_per_call", True)
    overhead = spec.get("input_overhead_tokens_per_call", DEFAULT_OVERHEAD)
    if isinstance(overhead, bool) or not isinstance(overhead, int) or overhead < 0:
        raise ValueError("input_overhead_tokens_per_call must be a non-negative integer")
    limit = _positive(spec.get("spending_limit_usd"), "spending_limit_usd")
    models = spec.get("models")
    if not isinstance(models, list) or not models:
        raise ValueError("Explicit model choices and endpoints are required")
    attempts = len(tasks) * repeats
    if attempts * len(models) > MAX_PLANNED_ATTEMPTS:
        raise ValueError(f"Pilot exceeds {MAX_PLANNED_ATTEMPTS} planned attempts")
    prepared, seen = [], set()
    for model in models:
        if not isinstance(model, dict) or set(model) - MODEL_FIELDS:
            raise ValueError("Unknown model fields; credentials belong in an environment variable")
        name = model.get("model")
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError("Models must have distinct, explicit identifiers")
        if "<" in name or "replace" in name.casefold() or ".invalid" in str(model.get("base_url", "")):
            raise ValueError("Replace every template placeholder with an explicit model and endpoint")
        seen.add(name)
        if "role" in model and (not isinstance(model["role"], str)
                                or model["role"] not in {"strong", "cheaper", "weaker"}):
            raise ValueError("Model role must be strong, cheaper or weaker")
        endpoint_text = model.get("base_url")
        if not isinstance(endpoint_text, str) or any(c.isspace() for c in endpoint_text):
            raise ValueError("Endpoint must be an HTTP(S) URL string")
        endpoint = urlsplit(endpoint_text)
        try:
            endpoint.port
        except ValueError as exc:
            raise ValueError("Endpoint port must be valid") from exc
        if endpoint.scheme not in {"http", "https"} or not endpoint.hostname \
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
            raise ValueError("Endpoint must be an HTTP(S) URL without credentials, query or fragment")
        upstream = model.get("openrouter_provider")
        is_openrouter = endpoint.hostname in {"openrouter.ai", "eu.openrouter.ai"}
        if is_openrouter:
            if endpoint.scheme != "https":
                raise ValueError(f"{name}: OpenRouter endpoints must use HTTPS")
            if not isinstance(upstream, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/._-]*", upstream):
                raise ValueError(f"{name}: OpenRouter plans require an openrouter_provider slug to pin routing")
        elif upstream is not None:
            raise ValueError(f"{name}: openrouter_provider is only valid for OpenRouter endpoints")
        env = model.get("api_key_env", "OPENAGENTBENCH_API_KEY")
        if not isinstance(env, str) or not env.isidentifier():
            raise ValueError("api_key_env must name an environment variable, never its value")
        prices = []
        for field in ("input_per_mtok", "output_per_mtok"):
            price = model.get(field)
            if isinstance(price, bool) or not isinstance(price, (int, float)) \
                    or not math.isfinite(price) or price < 0:
                raise ValueError("Explicit nonnegative finite pricing is required")
            prices.append(price)
        if "cached_input_per_mtok" in model:
            cached = model["cached_input_per_mtok"]
            if isinstance(cached, bool) or not isinstance(cached, (int, float)) or not math.isfinite(cached) \
                    or not 0 <= cached <= prices[0]:
                raise ValueError("cached_input_per_mtok must be a finite price no higher than input_per_mtok")
        if "capabilities" in model:
            try:
                validate_capabilities(model, model["capabilities"], overhead)
            except CapabilityError as exc:
                raise ValueError(str(exc)) from None
        # Worst case: every call at the input cap, uncached, and full output.
        ceiling = attempts * steps * (input_tokens * prices[0] + output_tokens * prices[1]) / 1e6
        prepared.append({**model, "api_key_env": env, "planned_attempts": attempts,
                         "planning_cost_ceiling_usd": ceiling})
    total = sum(m["planning_cost_ceiling_usd"] for m in prepared)
    if total > limit:
        raise ValueError(f"Planning ceiling {total:.6f} exceeds limit {limit:.6f}")
    result = {"schema_version": PLAN_SCHEMA_VERSION, "dry_run_only": True, "execution_authorized": False,
              "runtime_budget_enforcement": "harness/budget.py: worst-case pre-request reservation; "
                                            "fails closed on missing usage or bound violations",
              "remaining_requirements": ["Written authorization naming this plan_sha256 and a spending limit",
                                         "Provider capability declaration for every model",
                                         "Human calibration and task difficulty pilot"],
              "name": spec.get("name"), "pricing": pricing,
              "task_ids": [t.metadata["id"] for t in tasks], "exclusions": exclusions,
              "suite": suite, "suite_manifest_sha256": manifest, "surface": surface, "framing": framing,
              "task_plan": plan(tasks, repeats), "repeats": repeats, "models": prepared,
              "max_steps": steps, "timeout_s": timeout,
              "max_input_tokens_per_call": input_tokens, "max_output_tokens_per_call": output_tokens,
              "input_overhead_tokens_per_call": overhead,
              "planning_cost_ceiling_usd": total, "spending_limit_usd": limit,
              "sampling": {"temperature": 0, "seed": "not sent; repeats are independent requests"},
              "system_prompt_sha256": hashlib.sha256(system_prompt(framing).encode()).hexdigest(),
              "harness_source_sha256": harness_source_sha256(),
              "tools_sha256": suite_tools_sha256(all_tasks, surface),
              "failure_review": spec.get("failure_review", "Review every failed, infrastructure and budget-stopped "
                                                           "attempt and a sample of passes before interpreting "
                                                           "scores (docs/RUNBOOK.md)."),
              "human_assignments": spec.get("human_assignments"),
              "retry_policy": "No automatic paid retries; retain provider errors and coverage"}
    result["plan_sha256"] = _sha(result)
    return result


AUTH_KEYS = {"schema_version", "plan_sha256", "authorized_by", "spending_limit_usd", "authorized_at", "note"}


def verify_plan(plan_doc):
    """Recompute a plan from its own recorded inputs; raise unless still current."""
    recorded = dict(plan_doc)
    digest = recorded.pop("plan_sha256", None)
    if _sha(recorded) != digest:
        raise ValueError("plan_sha256 does not match the plan contents")
    if plan_doc.get("schema_version") not in ("1", PLAN_SCHEMA_VERSION):
        raise ValueError("unsupported plan schema_version")
    if plan_doc.get("harness_source_sha256") != harness_source_sha256():
        raise ValueError("harness source changed since planning; re-plan before executing")
    framing = plan_doc.get("framing", "legacy-v1")
    if plan_doc.get("tools_sha256") != suite_tools_sha256(suite_tasks(plan_doc["suite"]),
                                                          plan_doc.get("surface", "api")) \
            or plan_doc.get("system_prompt_sha256") != hashlib.sha256(system_prompt(framing).encode()).hexdigest():
        raise ValueError("tool schemas or system prompt changed since planning")
    if plan_doc.get("suite_manifest_sha256") != manifest_sha256(plan_doc["suite"]):
        raise ValueError("suite manifest changed since planning")
    current = {t.metadata["id"]: t.digest for t in suite_tasks(plan_doc["suite"])}
    for entry in plan_doc["task_plan"]:
        if current.get(entry["task_id"]) != entry["task_hash"]:
            raise ValueError(f"task {entry['task_id']} changed since planning")
    if not plan_doc.get("pricing"):
        raise ValueError("execution needs versioned pricing provenance in the plan")
    return plan_doc


def verify_authorization(auth, plan_doc):
    if not isinstance(auth, dict) or set(auth) - AUTH_KEYS or auth.get("schema_version") != "1":
        raise ValueError(f"authorization takes schema_version '1' and {sorted(AUTH_KEYS - {'schema_version'})}")
    if auth.get("plan_sha256") != plan_doc["plan_sha256"]:
        raise ValueError("authorization names a different plan")
    if not isinstance(auth.get("authorized_by"), str) or not auth["authorized_by"].strip():
        raise ValueError("authorization needs authorized_by")
    limit = _positive(auth.get("spending_limit_usd"), "authorization spending_limit_usd")
    if limit > plan_doc["spending_limit_usd"]:
        raise ValueError("authorized spending exceeds the planned spending limit")
    return limit


def verify_capabilities(plan_doc):
    """Refuse budgeted execution before any request unless every model's provider is supported."""
    overhead = plan_doc.get("input_overhead_tokens_per_call", DEFAULT_OVERHEAD)
    try:
        return {m["model"]: validate_capabilities(m, m.get("capabilities"), overhead) for m in plan_doc["models"]}
    except CapabilityError as exc:
        raise ValueError(f"budgeted execution refused: {exc}") from None


# --------------------------------------------------------------------------- #
# Plan checkpoint
# --------------------------------------------------------------------------- #

def state_dir(output_dir, plan_doc):
    return Path(output_dir) / f"plan-{plan_doc['plan_sha256'][:12]}"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write_state(path, state):
    body = {k: v for k, v in state.items() if k != "state_sha256"}
    state["state_sha256"] = _sha(body)
    write_json_atomic(path, state)


def load_state(path):
    state = json.loads(Path(path).read_text(encoding="utf-8"))
    body = {k: v for k, v in state.items() if k != "state_sha256"}
    if state.get("schema_version") != STATE_SCHEMA_VERSION or state.get("state_sha256") != _sha(body):
        raise ValueError("plan checkpoint is unreadable or was modified; refusing to resume")
    return state


def _model_budget(plan_doc, auth, remaining):
    return {"schema_version": "1", "spending_limit_usd": remaining,
            "max_output_tokens_per_call": plan_doc["max_output_tokens_per_call"],
            "max_input_tokens_per_call": plan_doc["max_input_tokens_per_call"],
            "input_overhead_tokens_per_call": plan_doc.get("input_overhead_tokens_per_call", DEFAULT_OVERHEAD),
            "authorized_by": auth["authorized_by"]}


def model_record_dir(model):
    """Filesystem-safe deterministic name for model-scoped recordings.

    OpenRouter model ids contain '/', so never join their raw values to a
    filesystem directory (especially if a plan includes '..' components).
    Preserve simple legacy names for existing recordings and replay tests.
    """
    if (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", model)
            and not model.endswith(".")
            and model.split(".")[0].upper() not in {
                "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5",
                "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4",
                "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}):
        return model
    return "model-" + hashlib.sha256(model.encode("utf-8")).hexdigest()[:20]


def execute_plan(plan_doc, auth, output_dir, record_dir=None, provider_factory=None, resume=False):
    """Run (or resume) an authorized plan model by model under one cumulative spending limit.

    Each model's ledger limit is the authorized total minus what every
    earlier model committed (observed plus unverified spend), so the sum can
    never exceed the authorization. A budget stop or an incomplete batch ends
    execution; later models are recorded as skipped (fail closed).
    """
    from harness import batch as batches
    from harness.agent import recording
    from harness.agent.loop import run
    from harness.agent.providers import LocalProvider
    from harness.budget import BudgetLedger
    from harness.locking import exclusive_lock
    verify_plan(plan_doc)
    limit = verify_authorization(auth, plan_doc)
    capabilities = verify_capabilities(plan_doc)
    # Fail before creating any budget reservation or checkpoint if a pinned
    # remote provider has no credentials. Otherwise the absent-key failure
    # would be conservatively charged as an unverified network request.
    for model in plan_doc["models"]:
        if urlsplit(model["base_url"]).hostname in {"openrouter.ai", "eu.openrouter.ai"}:
            env = model.get("api_key_env", "OPENAGENTBENCH_API_KEY")
            if not os.environ.get(env):
                raise ValueError(f"Missing OpenRouter credential environment variable {env}")
    by_id = {t.metadata["id"]: t for t in suite_tasks(plan_doc["suite"])}
    tasks = [by_id[i] for i in plan_doc["task_ids"]]
    output_dir = Path(output_dir)
    directory = state_dir(output_dir, plan_doc)
    path = directory / "plan-state.json"
    with exclusive_lock(directory):
        if path.exists():
            if not resume:
                raise ValueError(f"this plan already has a checkpoint at {path}; use --resume to continue it")
            state = load_state(path)
            if state["plan_sha256"] != plan_doc["plan_sha256"] or state["authorization_sha256"] != _sha(auth):
                raise ValueError("resume needs the original plan and authorization")
            state.setdefault("resumed_at", []).append(_now())
        else:
            if resume:
                raise ValueError("no checkpoint to resume for this plan")
            state = {"schema_version": STATE_SCHEMA_VERSION, "plan_sha256": plan_doc["plan_sha256"],
                     "authorization_sha256": _sha(auth), "authorized_by": auth["authorized_by"],
                     "authorized_spending_limit_usd": limit, "created_at": _now(),
                     "model_order": [m["model"] for m in plan_doc["models"]],
                     "models": [{"model": m["model"], "status": "not_started", "batch_id": None,
                                 "committed_usd": 0.0} for m in plan_doc["models"]]}
        _write_state(path, state)

        def committed_total():
            total = 0.0
            for entry in state["models"]:
                if entry["batch_id"]:
                    ledger_path = output_dir / entry["batch_id"] / "budget.json"
                    if ledger_path.exists():
                        # committed_usd includes any in-flight reservation at its worst case.
                        data = json.loads(ledger_path.read_text(encoding="utf-8"))
                        entry["committed_usd"] = data["committed_usd"]
                total += entry["committed_usd"]
            return total

        stop = None
        for model, entry in zip(plan_doc["models"], state["models"]):
            if entry["status"] in ("completed", "completed_with_interruptions"):
                continue
            if entry["status"] in ("skipped",) or stop is not None:
                entry.update(status="skipped", reason=stop or entry.get("reason"))
                _write_state(path, state)
                continue
            if entry["status"] in ("budget_stopped", "incomplete"):
                stop = f"{model['model']} ended {entry['status']}"
                continue
            price = {"input_per_mtok": model["input_per_mtok"], "output_per_mtok": model["output_per_mtok"]}
            if "cached_input_per_mtok" in model:
                price["cached_input_per_mtok"] = model["cached_input_per_mtok"]
            caps = capabilities[model["model"]]
            continuing = entry["status"] in ("running", "interrupted") and entry["batch_id"]
            if continuing:
                batch_id = entry["batch_id"]
                ledger_path = output_dir / batch_id / "budget.json"
                stored = json.loads(ledger_path.read_text(encoding="utf-8"))
                ledger = BudgetLedger.resume(ledger_path, stored["budget"], price,
                                             plan_doc["pricing"]["pricing_version"], caps)
            else:
                batch_id = batches.new_batch_id()
                entry.update(batch_id=batch_id, status="running", started_at=_now())
                _write_state(path, state)
                remaining = limit - committed_total()
                if remaining <= 0:
                    entry.update(status="skipped", reason="no authorized allowance remains")
                    stop = "authorization exhausted"
                    _write_state(path, state)
                    continue
                ledger = BudgetLedger(_model_budget(plan_doc, auth, remaining), price,
                                      plan_doc["pricing"]["pricing_version"],
                                      output_dir / batch_id / "budget.json", capabilities=caps)
            name = "local:" + model["model"]

            def make_provider(model=model, caps=caps):
                if provider_factory is not None:
                    return provider_factory(model, plan_doc["max_output_tokens_per_call"])
                return LocalProvider(model["model"], model["base_url"], plan_doc["max_output_tokens_per_call"],
                                     model.get("api_key_env", "OPENAGENTBENCH_API_KEY"),
                                     served_model_rule=caps["served_model_rule"],
                                     accepted_served_models=caps["accepted_served_models"],
                                     require_served_model=True,
                                     openrouter_provider=model.get("openrouter_provider"))

            def attempt(task, label, out, ledger=ledger, make_provider=make_provider, **kwargs):
                common = dict(surface=plan_doc.get("surface", "api"), framing=plan_doc.get("framing", "legacy-v1"))
                if record_dir is not None:
                    return recording.record_attempt(task, label, out, Path(record_dir) / model_record_dir(model["model"]),
                                                    kwargs["repeat_index"], None, plan_doc["max_steps"],
                                                    plan_doc["timeout_s"], batch_id=kwargs.get("batch_id"),
                                                    planned_repeats=kwargs.get("planned_repeats"),
                                                    suite_manifest_sha256=kwargs.get("suite_manifest_sha256"),
                                                    provider=make_provider(), budget=ledger, **common)
                return run(task, label, out, max_steps=plan_doc["max_steps"], timeout=plan_doc["timeout_s"],
                           provider=make_provider(), budget=ledger, **common, **kwargs)

            try:
                batch = batches.run_batch(
                    tasks, name, output_dir, plan_doc["suite"], plan_doc["repeats"], attempt, batch_id=batch_id,
                    resume=(output_dir / batch_id / "batch.json") if continuing else None,
                    extra={"plan_sha256": plan_doc["plan_sha256"], "authorized_by": auth["authorized_by"],
                           "budgeted": True, "pricing_version": plan_doc["pricing"]["pricing_version"]})
            except KeyboardInterrupt:
                entry.update(status="interrupted", committed_usd=ledger.committed_usd())
                _write_state(path, state)
                raise
            status = batch["status"]
            if status == "incomplete" and all(a["status"] != "crashed" for a in batch["attempts"]) \
                    and len(batch["attempts"]) == len(batch["planned"]):
                # Every planned attempt ran once; the only gaps are operator
                # interruptions, retained as interrupted and never re-run.
                status = "completed_with_interruptions"
            entry.update(status=status, committed_usd=ledger.committed_usd(),
                         observed_usd=ledger.state["observed_usd"], unverified_usd=ledger.state["unverified_usd"],
                         finished_at=_now())
            _write_state(path, state)
            if status not in ("completed", "completed_with_interruptions"):
                stop = f"{model['model']} ended {status}"
        committed = committed_total()
        state["finished_at"] = _now()
        _write_state(path, state)
    results = [{k: e.get(k) for k in ("model", "batch_id", "status", "committed_usd", "observed_usd",
                                      "unverified_usd", "reason") if k in e} for e in state["models"]]
    return {"plan_sha256": plan_doc["plan_sha256"], "authorized_spending_limit_usd": limit,
            "committed_usd": committed, "within_authorization": committed <= limit + 1e-12,
            "state_file": str(path), "models": results}
