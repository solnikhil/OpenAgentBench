"""Validate a reproducible model pilot without constructing a live provider."""
import hashlib
import json
import math
from urllib.parse import urlsplit

from harness.agent.loop import SYSTEM, harness_source_sha256
from harness.batch import manifest_sha256, plan
from harness.tasks import suite_tasks

MAX_PLANNED_ATTEMPTS = 100000


def _positive(value, name, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0 or (integer and not isinstance(value, int)):
        raise ValueError(f"{name} must be a finite positive {'integer' if integer else 'number'}")
    return value


def suite_tools_sha256(tasks, surface="api"):
    """One tool fingerprint per plan: every task of a suite must share a profile."""
    from harness.agent.loop import attempt_schemas, task_profile
    profiles = {task_profile(t) for t in tasks}
    if len(profiles) != 1:
        raise ValueError(f"suite mixes tool profiles {sorted(profiles)}; plan each profile separately")
    return hashlib.sha256(json.dumps(attempt_schemas(profiles.pop(), surface), sort_keys=True).encode()).hexdigest()


def plan_evaluation(spec):
    """Plan from explicit choices. Prices give a planning ceiling, not enforcement.

    No execution command accepts this document yet. Token estimates cannot
    authorize spending; runtime enforcement must be verified before a live run.
    """
    if not isinstance(spec, dict):
        raise ValueError("Pilot specification must be an object")
    allowed = {"suite", "models", "repeats", "max_steps", "timeout_s",
               "max_input_tokens_per_call", "max_output_tokens_per_call", "spending_limit_usd",
               "tasks", "pricing", "name"}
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
    tasks = all_tasks
    if "tasks" in spec:
        chosen = spec["tasks"]
        known = {t.metadata["id"] for t in all_tasks}
        if not isinstance(chosen, list) or not chosen or len(set(chosen)) != len(chosen) \
                or not set(chosen) <= known:
            raise ValueError("tasks must be a non-empty list of distinct task ids in the suite")
        tasks = [t for t in all_tasks if t.metadata["id"] in chosen]
    pricing = spec.get("pricing")
    if pricing is not None and (not isinstance(pricing, dict) or set(pricing) != {
            "pricing_version", "source", "effective_date"} or not all(
            isinstance(v, str) and v.strip() for v in pricing.values())):
        raise ValueError("pricing needs pricing_version, source and effective_date strings")
    manifest = manifest_sha256(suite)
    # The CLI checker prints a status line; plans use its equivalent strict check.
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
    limit = _positive(spec.get("spending_limit_usd"), "spending_limit_usd")
    models = spec.get("models")
    if not isinstance(models, list) or not models:
        raise ValueError("Explicit model choices and endpoints are required")
    attempts = len(tasks) * repeats
    if attempts * len(models) > MAX_PLANNED_ATTEMPTS:
        raise ValueError(f"Pilot exceeds {MAX_PLANNED_ATTEMPTS} planned attempts")
    prepared, seen = [], set()
    for model in models:
        if not isinstance(model, dict) or set(model) - {
                "model", "base_url", "api_key_env", "input_per_mtok", "output_per_mtok", "role"}:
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
        ceiling = attempts * steps * (input_tokens * prices[0] + output_tokens * prices[1]) / 1e6
        prepared.append({**model, "api_key_env": env, "planned_attempts": attempts,
                         "planning_cost_ceiling_usd": ceiling})
    total = sum(m["planning_cost_ceiling_usd"] for m in prepared)
    if total > limit:
        raise ValueError(f"Planning ceiling {total:.6f} exceeds limit {limit:.6f}")
    result = {"schema_version": "1", "dry_run_only": True, "execution_authorized": False,
              "runtime_budget_enforcement": "harness/budget.py: worst-case pre-request reservation; "
                                            "fails closed on missing usage or bound violations",
              "remaining_requirements": ["Written authorization naming this plan_sha256 and a spending limit",
                                         "Human calibration and task difficulty pilot"],
              "name": spec.get("name"), "pricing": pricing,
              "task_ids": [t.metadata["id"] for t in tasks],
              "suite": suite, "suite_manifest_sha256": manifest,
              "task_plan": plan(tasks, repeats), "repeats": repeats, "models": prepared,
              "max_steps": steps, "timeout_s": timeout,
              "max_input_tokens_per_call": input_tokens, "max_output_tokens_per_call": output_tokens,
              "planning_cost_ceiling_usd": total, "spending_limit_usd": limit,
              "system_prompt_sha256": hashlib.sha256(SYSTEM.encode()).hexdigest(),
              "harness_source_sha256": harness_source_sha256(),
              "tools_sha256": suite_tools_sha256(all_tasks, spec.get("surface", "api")),
              "retry_policy": "No automatic paid retries; retain provider errors and coverage"}
    result["plan_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


AUTH_KEYS = {"schema_version", "plan_sha256", "authorized_by", "spending_limit_usd", "authorized_at", "note"}


def verify_plan(plan_doc):
    """Recompute a plan from its own recorded inputs; raise unless still current."""
    recorded = dict(plan_doc)
    digest = recorded.pop("plan_sha256", None)
    if hashlib.sha256(json.dumps(recorded, sort_keys=True).encode()).hexdigest() != digest:
        raise ValueError("plan_sha256 does not match the plan contents")
    if plan_doc.get("harness_source_sha256") != harness_source_sha256():
        raise ValueError("harness source changed since planning; re-plan before executing")
    if plan_doc.get("tools_sha256") != suite_tools_sha256(suite_tasks(plan_doc["suite"]),
                                                          plan_doc.get("surface", "api")) \
            or plan_doc.get("system_prompt_sha256") != hashlib.sha256(SYSTEM.encode()).hexdigest():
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


def execute_plan(plan_doc, auth, output_dir, record_dir=None, provider_factory=None):
    """Run an authorized plan model by model under one cumulative spending limit.

    Each model gets a ledger whose limit is the authorized total minus what
    earlier models already committed (observed plus unverified spend), so the
    sum can never exceed the authorization. A budget stop ends that model's
    batch and every later model is skipped (fail closed).
    """
    from pathlib import Path
    from harness import batch as batches
    from harness.agent.loop import run
    from harness.agent.providers import LocalProvider
    from harness.agent import recording
    from harness.budget import BudgetLedger
    verify_plan(plan_doc)
    limit = verify_authorization(auth, plan_doc)
    by_id = {t.metadata["id"]: t for t in suite_tasks(plan_doc["suite"])}
    tasks = [by_id[i] for i in plan_doc["task_ids"]]
    output_dir = Path(output_dir)
    committed, results = 0.0, []
    for model in plan_doc["models"]:
        if results and results[-1]["status"] != "completed":
            results.append({"model": model["model"], "status": "skipped",
                            "reason": "an earlier model's batch did not complete"})
            continue
        remaining = limit - committed
        budget = {"schema_version": "1", "spending_limit_usd": remaining,
                  "max_output_tokens_per_call": plan_doc["max_output_tokens_per_call"],
                  "max_input_tokens_per_call": plan_doc["max_input_tokens_per_call"],
                  "authorized_by": auth["authorized_by"]}
        price = {"input_per_mtok": model["input_per_mtok"], "output_per_mtok": model["output_per_mtok"]}
        batch_id = batches.new_batch_id()
        ledger = BudgetLedger(budget, price, plan_doc["pricing"]["pricing_version"],
                              output_dir / batch_id / "budget.json")
        name = "local:" + model["model"]

        def make_provider():
            if provider_factory is not None:
                return provider_factory(model, plan_doc["max_output_tokens_per_call"])
            return LocalProvider(model["model"], model["base_url"], plan_doc["max_output_tokens_per_call"],
                                 model.get("api_key_env", "OPENAGENTBENCH_API_KEY"))

        def attempt(task, label, directory, **kwargs):
            if record_dir is not None:
                return recording.record_attempt(task, label, directory, Path(record_dir) / model["model"],
                                                kwargs["repeat_index"], None, plan_doc["max_steps"],
                                                plan_doc["timeout_s"], batch_id=kwargs.get("batch_id"),
                                                planned_repeats=kwargs.get("planned_repeats"),
                                                suite_manifest_sha256=kwargs.get("suite_manifest_sha256"),
                                                provider=make_provider(), budget=ledger)
            return run(task, label, directory, max_steps=plan_doc["max_steps"], timeout=plan_doc["timeout_s"],
                       provider=make_provider(), budget=ledger, **kwargs)

        batch = batches.run_batch(tasks, name, output_dir, plan_doc["suite"], plan_doc["repeats"], attempt,
                                  batch_id=batch_id, extra={"plan_sha256": plan_doc["plan_sha256"],
                                                            "authorized_by": auth["authorized_by"],
                                                            "budgeted": True,
                                                            "pricing_version": plan_doc["pricing"]["pricing_version"]})
        committed += ledger.committed_usd()
        results.append({"model": model["model"], "batch_id": batch_id, "status": batch["status"],
                        "committed_usd": ledger.committed_usd(),
                        "observed_usd": ledger.state["observed_usd"],
                        "unverified_usd": ledger.state["unverified_usd"]})
    return {"plan_sha256": plan_doc["plan_sha256"], "authorized_spending_limit_usd": limit,
            "committed_usd": committed, "within_authorization": committed <= limit, "models": results}
