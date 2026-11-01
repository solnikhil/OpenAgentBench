"""Validate a reproducible model pilot without constructing a live provider."""
import hashlib
import json
import math
from urllib.parse import urlsplit

from harness.agent.loop import SYSTEM, harness_source_sha256
from harness.agent.protocol import schemas
from harness.batch import manifest_sha256, plan
from harness.tasks import suite_tasks

MAX_PLANNED_ATTEMPTS = 100000


def _positive(value, name, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0 or (integer and not isinstance(value, int)):
        raise ValueError(f"{name} must be a finite positive {'integer' if integer else 'number'}")
    return value


def plan_evaluation(spec):
    """Plan from explicit choices. Prices give a planning ceiling, not enforcement.

    No execution command accepts this document yet. Token estimates cannot
    authorize spending; runtime enforcement must be verified before a live run.
    """
    if not isinstance(spec, dict):
        raise ValueError("Pilot specification must be an object")
    allowed = {"suite", "models", "repeats", "max_steps", "timeout_s",
               "max_input_tokens_per_call", "max_output_tokens_per_call", "spending_limit_usd"}
    if set(spec) - allowed:
        raise ValueError(f"Unknown pilot fields: {sorted(set(spec) - allowed)}")
    suite = spec.get("suite")
    if not isinstance(suite, str) or not suite or any(x in suite for x in ("/", "\\", "..")):
        raise ValueError("suite must be a local suite name")
    tasks = suite_tasks(suite)
    if not tasks or any(t.definition_error for t in tasks):
        raise ValueError("Suite must contain valid tasks")
    if len({t.metadata["id"] for t in tasks}) != len(tasks):
        raise ValueError("Suite task identifiers must be unique")
    manifest = manifest_sha256(suite)
    # The CLI checker prints a status line; plans use its equivalent strict check.
    from harness.tasks import ROOT
    data = json.loads((ROOT / "tasks" / suite / "MANIFEST.json").read_text(encoding="utf-8"))
    if data.get("frozen") is not True or data.get("task_hashes") != {
            t.metadata["id"]: t.digest for t in tasks}:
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
              "runtime_budget_enforcement_verified": False,
              "remaining_requirements": ["User authorization for named models and spending",
                                         "Enforce input/output token caps before live execution",
                                         "Human calibration and task difficulty pilot"],
              "suite": suite, "suite_manifest_sha256": manifest,
              "task_plan": plan(tasks, repeats), "models": prepared,
              "max_steps": steps, "timeout_s": timeout,
              "max_input_tokens_per_call": input_tokens, "max_output_tokens_per_call": output_tokens,
              "planning_cost_ceiling_usd": total, "spending_limit_usd": limit,
              "system_prompt_sha256": hashlib.sha256(SYSTEM.encode()).hexdigest(),
              "harness_source_sha256": harness_source_sha256(),
              "tools_sha256": hashlib.sha256(json.dumps(schemas(), sort_keys=True).encode()).hexdigest(),
              "retry_policy": "No automatic paid retries; retain provider errors and coverage"}
    result["plan_sha256"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result
