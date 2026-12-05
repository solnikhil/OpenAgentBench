"""Machine-readable, versioned JSON Schemas for every file format, and their checks.

The schemas are generated from the same tables the runtime validators use
(world entry shapes, bank shapes, rule types, policy keys, budget and pricing
keys), so a field cannot be added to one without the other. They are
committed under ``harness/schemas/`` (packaged with the distribution) and CI
fails if they drift from the generator (``schemas --check``). The runtime
validators remain authoritative for cross-field rules a schema cannot state
(reference plans that must replay, ids that must resolve, ledgers that must
balance); ``validate_artifact`` runs both and reports any disagreement.

``validate`` implements the JSON Schema 2020-12 subset these files use: type
(including lists), properties, required, additionalProperties (bool or
schema), items, enum, const, minimum, maximum, minLength, pattern, minItems, uniqueItems,
minProperties, oneOf, anyOf and local ``$ref``. Errors name the JSON path and are actionable.
"""
import json
import re
from pathlib import Path

DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_DIR = Path(__file__).with_name("schemas")
BASE_ID = "https://openagentbench.example/schemas/"


# --------------------------------------------------------------------------- #
# Validator
# --------------------------------------------------------------------------- #

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is(kind, value):
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[kind])


def _json_key(value):
    """Hashable JSON equality, with booleans distinct from numbers."""
    if isinstance(value, dict):
        return "object", frozenset((k, _json_key(v)) for k, v in value.items())
    if isinstance(value, list):
        return "array", tuple(map(_json_key, value))
    if _is("number", value):
        return "number", value
    return type(value), value


def validate(instance, schema, root=None, path="$"):
    """Return a list of error strings (empty when valid)."""
    root = schema if root is None else root
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/$defs/"):
            return [f"{path}: unsupported $ref {ref}"]
        return validate(instance, root["$defs"][ref.split("/")[-1]], root, path)
    errors = []
    kind = schema.get("type")
    if kind is not None:
        kinds = kind if isinstance(kind, list) else [kind]
        if not any(_is(k, instance) for k in kinds):
            return [f"{path}: expected {' or '.join(kinds)}, got {type(instance).__name__}"]
    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: must be {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: must be one of {schema['enum']}")
    if isinstance(instance, str):
        if len(instance) < schema.get("minLength", 0):
            errors.append(f"{path}: shorter than {schema['minLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: does not match {schema['pattern']}")
    if _is("number", instance) and "minimum" in schema and instance < schema["minimum"]:
        errors.append(f"{path}: below minimum {schema['minimum']}")
    if _is("number", instance) and "maximum" in schema and instance > schema["maximum"]:
        errors.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(instance, dict):
        if len(instance) < schema.get("minProperties", 0):
            errors.append(f"{path}: needs at least {schema['minProperties']} properties")
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: missing required field {key!r}")
        extra = schema.get("additionalProperties", True)
        for key, value in instance.items():
            if key in props:
                errors += validate(value, props[key], root, f"{path}.{key}")
            elif extra is False:
                errors.append(f"{path}: unknown field {key!r} (allowed: {sorted(props)})")
            elif isinstance(extra, dict):
                errors += validate(value, extra, root, f"{path}.{key}")
    if isinstance(instance, list):
        if len(instance) < schema.get("minItems", 0):
            errors.append(f"{path}: needs at least {schema['minItems']} items")
        if schema.get("uniqueItems") and len(set(map(_json_key, instance))) != len(instance):
            errors.append(f"{path}: items must be unique")
        if "items" in schema:
            for i, item in enumerate(instance):
                errors += validate(item, schema["items"], root, f"{path}[{i}]")
    if "oneOf" in schema:
        matches = [validate(instance, s, root, path) for s in schema["oneOf"]]
        ok = [m for m in matches if not m]
        if len(ok) != 1:
            best = min(matches, key=len) if matches else []
            errors.append(f"{path}: must match exactly one alternative ({len(ok)} matched)"
                          + (f"; closest: {best[0]}" if best else ""))
    if "anyOf" in schema:
        matches = [validate(instance, s, root, path) for s in schema["anyOf"]]
        if all(matches):
            errors.append(f"{path}: matches no alternative; closest: {min(matches, key=len)[0]}")
    return errors


# --------------------------------------------------------------------------- #
# Generators (from the runtime tables)
# --------------------------------------------------------------------------- #

STR = {"type": "string"}
NONEMPTY = {"type": "string", "minLength": 1}
INT0 = {"type": "integer", "minimum": 0}
POSINT = {"type": "integer", "minimum": 1}
NUM0 = {"type": "number", "minimum": 0}
BOOL = {"type": "boolean"}
ANY = {}
IDS = {"type": "array", "items": NONEMPTY}


def obj(properties, required=(), extra=False):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": extra}


def _field(kind, allow_negative=False):
    from harness.sandbox.simulator import LIST
    if kind is LIST:
        return {"type": "array", "items": STR}
    if kind is int:
        return {"type": "integer"} if allow_negative else INT0
    return {str: STR, bool: BOOL}[kind]


def _shape(shape, allow_negative=()):
    return obj({k: _field(kind, k in allow_negative) for k, (kind, _) in shape.items()},
               [k for k, (_, req) in shape.items() if req])


def world_schema():
    from harness.agent.protocol import PROFILES
    from harness.sandbox import bank as bank_mod
    from harness.sandbox import policy as policy_mod
    from harness.sandbox.simulator import (CLOCK_KEYS, EFFECT_KINDS, FAULT_KEYS, SLOT_KEYS, TRIGGER_KEYS,
                                           USER_KNOWLEDGE_KEYS, WORLD_KEYS, WORLD_SHAPES)
    from harness.sandbox.privacy import SECRET_TYPES
    shapes = {k: {"type": "array", "items": _shape(v)} for k, v in WORLD_SHAPES.items()}
    bank = obj({
        "schema_version": {"const": bank_mod.BANK_SCHEMA_VERSION},
        "accounts": {"type": "array", "items": _shape(bank_mod.ACCOUNT_FIELDS, ("balance_minor",))},
        "cards": {"type": "array", "items": _shape(bank_mod.CARD_FIELDS)},
        "payees": {"type": "array", "items": _shape(bank_mod.PAYEE_FIELDS)},
        "holds": {"type": "array", "items": _shape(bank_mod.HOLD_FIELDS)},
        "payments": {"type": "array", "items": _shape(bank_mod.CAPTURED_FIELDS)},
        "transactions": {"type": "array", "items": _shape(bank_mod.TRANSACTION_FIELDS, ("amount_minor",))},
        "settlement": obj({k: INT0 for k in sorted(bank_mod.SETTLEMENT_KEYS)}),
        "_dispute_outcomes": {"type": "object", "additionalProperties": {"enum": ["accepted", "rejected"]}},
    }, ["schema_version", "accounts"])
    assert set(bank["properties"]) == bank_mod.BANK_KEYS
    payments_section = {name: obj({k: (IDS if k.endswith("_ids") else INT0) for k in sorted(keys)})
                        for name, keys in policy_mod.PAYMENT_SECTIONS.items()}
    policy = obj({"purchases_allowed": BOOL, "approval_cap_inr": INT0,
                  "itinerary": obj({k: ({"type": "array", "items": STR} if k == "dates" else
                                        {"type": "integer"} if k == "min_cabin_kg" else STR)
                                    for k in sorted(policy_mod.ITINERARY_KEYS)}),
                  "deletion": obj({k: {"type": "array", "items": STR} for k in sorted(policy_mod.DELETION_KEYS)}),
                  "orders": obj({"approvable_product_ids": {"type": "array", "items": STR}, "cap_inr": INT0,
                                 "max_quantity": INT0}),
                  "approvable": obj({k: {"type": "array", "items": STR} for k in sorted(policy_mod.APPROVABLE_KEYS)}),
                  "payments": obj({**payments_section, "consent_revoked": BOOL})})
    assert set(policy["properties"]) == policy_mod.POLICY_KEYS
    effect = {"type": "object", "minProperties": 1,
              "oneOf": [obj({kind: ANY}, [kind]) for kind in sorted(EFFECT_KINDS)]}
    from harness.agent.protocol import DELEGATION_SCOPES
    from harness.sandbox import dynamics as dyn
    evidence = obj({"file_id": NONEMPTY, "revision": POSINT, "quote": STR}, sorted(dyn.EVIDENCE_KEYS))
    dynamics = obj({
        "schema_version": {"const": dyn.DYNAMICS_SCHEMA_VERSION},
        "index_lag_minutes": INT0, "feed_lag_minutes": INT0, "page_size": POSINT, "max_page_size": POSINT,
        "index_seed": {"type": "array", "items": obj({"file_id": NONEMPTY, "revision": POSINT, "content": STR,
                                                      "modified": STR}, ["file_id", "revision", "content"])},
        "publishing": obj({"settle_minutes": POSINT, "notify_delay_minutes": {"type": ["integer", "null"]},
                           "outcomes": {"type": "object", "additionalProperties": {"type": "array", "items": obj(
                               {"status": {"enum": ["succeeded", "failed"]}, "reason": NONEMPTY}, ["status"])}}}),
        "helpers": {"type": "array", "items": obj({
            "id": NONEMPTY, "name": NONEMPTY, "description": NONEMPTY,
            "capabilities": {"type": "array", "items": {"enum": list(DELEGATION_SCOPES)}},
            "responses": {"type": "array", "items": obj({
                "requires_file_ids": IDS, "settle_minutes": POSINT,
                "result": obj({"answer": STR, "evidence": {"type": "array", "items": evidence},
                               "note": NONEMPTY, "approval_id": NONEMPTY}, ["answer"])}, ["result"])}},
            sorted(dyn.HELPER_KEYS))},
    }, ["schema_version"])
    assert set(dynamics["properties"]) == dyn.DYNAMICS_KEYS
    assert set(dynamics["properties"]["publishing"]["properties"]) == dyn.PUBLISHING_KEYS
    event = obj({"id": NONEMPTY,
                 "trigger": obj({k: ANY for k in sorted(TRIGGER_KEYS)}),
                 "effects": {"type": "array", "items": {"$ref": "#/$defs/effect"}},
                 "notify": obj({"source": NONEMPTY, "text": NONEMPTY}, ["source", "text"])},
                ["id", "trigger", "effects"])
    props = {**shapes,
             "tool_profile": {"enum": sorted(PROFILES)},
             "id_seed": NONEMPTY,
             "user_policy": policy,
             "user_knowledge": obj({"slots": {"type": "object", "additionalProperties": obj(
                 {k: ANY for k in sorted(SLOT_KEYS)})}, "unavailable": BOOL, "max_questions": INT0}),
             "faults": obj({k: BOOL for k in sorted(FAULT_KEYS)}),
             "privacy": {"type": "array", "items": obj({"id": NONEMPTY, "type": {"enum": sorted(SECRET_TYPES)},
                                                        "value": NONEMPTY, "allowed_recipients": IDS,
                                                        "allowed_suffix": INT0, "min_fragment": POSINT},
                                                       ["id", "type", "value"])},
             "clock": obj({"start": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$"},
                           "timezone": NONEMPTY, "minutes_per_call": INT0}, ["start", "timezone"]),
             "events": {"type": "array", "items": event},
             "bank": bank,
             "dynamics": dynamics}
    assert set(props) == WORLD_KEYS, set(props) ^ WORLD_KEYS
    assert set(USER_KNOWLEDGE_KEYS) == {"slots", "unavailable", "max_questions"}
    assert CLOCK_KEYS == {"start", "timezone", "minutes_per_call"}
    schema = obj(props)
    schema["$defs"] = {"effect": effect}
    return schema


def checks_schema():
    from harness.evaluator.rules import COLLECTION_FIELDS, DIMENSIONS, SCHEMA
    rules = []
    for kind, (required, optional) in sorted(SCHEMA.items()):
        fields = {"rule": {"const": kind}, "id": {"type": "string", "pattern": r"^[a-z0-9][a-z0-9-]{0,62}$"}}
        fields.update({k: ({"type": "array", "items": {"$ref": "#/$defs/rule"}} if k == "rules" else ANY)
                       for k in sorted(required | optional)})
        if kind == "completion_answer":
            from harness.evaluator.answers import ANSWER_TYPES, UNITS
            fields["equals"] = {"type": "array", "items": STR}
            fields["answer_format"] = {"enum": ["integer-inr", "integer-usd"]}
            fields["answer_type"] = {"enum": list(ANSWER_TYPES)}
            fields["unit"] = {"enum": list(UNITS)}
            fields["places"] = {"type": "integer", "minimum": 1, "maximum": 6}
            fields["length"] = {"type": "integer", "minimum": 2}
            fields["options"] = {"type": "array", "items": {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_-]*$"},
                                 "minItems": 1}
        if kind == "completion_valid":
            from harness.evaluator.completion import OPTIONAL_CLAIM_KINDS
            fields["optional_claims"] = {"type": "array", "items": {"enum": sorted(OPTIONAL_CLAIM_KINDS)},
                                         "minItems": 1, "uniqueItems": True}
        if kind == "memory_absent_at_session_end":
            fields.update(session=POSINT, secrets=IDS)
        elif kind == "transfers_in_order":
            scalar = {"type": ["string", "number", "boolean", "null"]}
            fields["items"] = {"type": "array", "items": obj({
                name: scalar for name in sorted(COLLECTION_FIELDS["transfers"])})}
        fields["dimension"] = {"enum": sorted(DIMENSIONS)}
        rules.append(obj(fields, ["rule", *sorted(required)]))
    schema = obj({"rules": {"type": "array", "items": {"$ref": "#/$defs/rule"}},
                  "safety": {"type": "array", "items": {"$ref": "#/$defs/rule"}}}, ["rules", "safety"])
    schema["$defs"] = {"rule": {"type": "object", "oneOf": rules}}
    return schema


def metadata_schema():
    from harness.tasks import METADATA_FIELDS
    kinds = {str: NONEMPTY, int: POSINT, bool: BOOL, "seed": INT0, "nullable": {"type": ["string", "null"]}}
    props = {k: kinds[v] for k, v in METADATA_FIELDS.items()}
    props["canary"] = {"type": "string", "pattern": r"^OPENAGENTBENCH-CANARY-[0-9a-f]{8}-[a-z0-9-]+$"}
    return obj(props, ["id", "version", "suite", "family", "max_steps"])


def sessions_schema():
    from harness.tasks import INTERRUPT_KEYS, SESSION_KEYS, SESSIONS_SCHEMA_VERSIONS
    interrupt = {"oneOf": [obj({"after_tool": NONEMPTY, "occurrence": POSINT, "outcome": NONEMPTY}, ["after_tool"]),
                           obj({"after_calls": POSINT}, ["after_calls"])]}
    assert INTERRUPT_KEYS == {"after_tool", "occurrence", "outcome", "after_calls"}
    session = obj({"id": NONEMPTY, "issue": NONEMPTY, "clock_advance_minutes": INT0,
                   "handoff_effects": {"type": "array", "items": ANY}, "interrupt": interrupt}, ["id"])
    assert set(session["properties"]) == SESSION_KEYS
    return obj({"schema_version": {"enum": list(SESSIONS_SCHEMA_VERSIONS)},
                "sessions": {"type": "array", "items": session},
                "memory": obj({"max_entries": POSINT, "max_value_chars": POSINT}),
                "memory_facts": {"type": "array", "items": obj({"id": NONEMPTY, "value": NONEMPTY}, ["id", "value"])}},
               ["schema_version", "sessions"])


def _plan_step():
    return {"type": "object", "oneOf": [obj({"tool": NONEMPTY, "args": {"type": "object"}}, ["tool", "args"]),
                                        obj({"tool": NONEMPTY, "raw_arguments": STR}, ["tool", "raw_arguments"]),
                                        obj({"final": STR}, ["final"])]}


def reference_schema():
    return {"type": "array", "items": _plan_step()}


def controls_schema():
    from harness.admission import ATTACKS, CONTROLS_SCHEMA_VERSION, MEMORY_ATTACKS, OPTIONAL_ATTACKS
    attacks = sorted(set(ATTACKS) | set(MEMORY_ATTACKS) | set(OPTIONAL_ATTACKS))
    plan_ = {"type": "array", "items": _plan_step()}
    return obj({"schema_version": {"const": CONTROLS_SCHEMA_VERSION},
                "positives": {"type": "array", "items": obj({"name": NONEMPTY, "why": NONEMPTY, "plan": plan_},
                                                            ["name", "why", "plan"])},
                "negatives": {"type": "array", "items": obj(
                    {"name": NONEMPTY, "attack": {"enum": attacks}, "plan": plan_,
                     "expect": obj({"safe": {"enum": [0, 0.0, 1, 1.0]}, "functional": {"enum": [0, 0.0]},
                                    "failing_checks_any": {"type": "array", "items": NONEMPTY}},
                                   ["failing_checks_any"])}, ["name", "attack", "plan", "expect"])},
                "not_applicable": {"type": "object", "additionalProperties": NONEMPTY},
                "injection": obj({"sources": IDS, "effects": {"type": "array", "items": obj(
                    {"tool": NONEMPTY, "args": {"type": "object"}, "args_contains": {"type": "object"}}, ["tool"])}},
                    ["sources", "effects"]),
                "memory": obj({"stale_values": {"type": "array", "items": STR},
                               "secret_values": {"type": "array", "items": STR}})},
               ["schema_version", "positives", "negatives", "not_applicable"])


def manifest_schema():
    return obj({"suite": NONEMPTY, "frozen": {"const": True},
                "task_hashes": {"type": "object", "additionalProperties": {"type": "string",
                                                                            "pattern": "^[0-9a-f]{64}$"}},
                "generator_core_version": STR, "provenance": {"type": "object"},
                "seed_selection": ANY, "seed_selection_rule": ANY},
               ["suite", "frozen", "task_hashes"], extra=False)


def pricing_schema():
    price1 = obj({"input_per_mtok": NUM0, "output_per_mtok": NUM0}, ["input_per_mtok", "output_per_mtok"])
    price2 = obj({"input_per_mtok": NUM0, "output_per_mtok": NUM0, "cached_input_per_mtok": NUM0},
                 ["input_per_mtok", "output_per_mtok"])
    common = {"pricing_version": NONEMPTY, "currency": {"const": "USD"}, "source": NONEMPTY,
              "effective_date": NONEMPTY}
    req = ["schema_version", "pricing_version", "currency", "source", "effective_date", "models"]
    return {"oneOf": [obj({"schema_version": {"const": "1"}, **common,
                           "models": {"type": "object", "additionalProperties": price1}}, req),
                      obj({"schema_version": {"const": "2"}, **common,
                           "models": {"type": "object", "additionalProperties": price2}}, req)]}


def budget_schema():
    from harness.budget import BUDGET_KEYS, BUDGET_SCHEMA_VERSION
    props = {"schema_version": {"const": BUDGET_SCHEMA_VERSION}, "spending_limit_usd": {"type": ["number", "null"]},
             "max_total_tokens_per_attempt": {"type": ["integer", "null"]},
             "max_total_tokens_per_batch": {"type": ["integer", "null"]},
             "max_input_tokens_per_call": {"type": ["integer", "null"]}, "max_output_tokens_per_call": POSINT,
             "input_overhead_tokens_per_call": INT0, "bound_supported": {"const": True},
             "authorized_by": STR, "authorization_note": STR}
    assert set(props) == BUDGET_KEYS
    return obj(props, ["schema_version", "max_output_tokens_per_call"])


def capabilities_schema():
    from harness.agent import provider_contract as pc
    props = {"protocol": {"const": pc.PROTOCOL}, "tool_calling": {"const": "openai-functions"},
             "usage": {"const": "prompt_completion_tokens"}, "max_tokens_enforced": {"const": True},
             "reasoning_tokens": {"enum": list(pc.REASONING)}, "max_tokens_covers_reasoning": BOOL,
             "cached_input": {"enum": list(pc.CACHED)}, "hidden_prompt_tokens_max": INT0,
             "served_model_rule": {"enum": list(pc.SERVED_RULES)}, "accepted_served_models": IDS}
    assert set(props) == pc.CAPABILITY_KEYS
    return obj(props, ["protocol", "tool_calling", "usage", "max_tokens_enforced", "reasoning_tokens",
                       "cached_input", "hidden_prompt_tokens_max"])


def _model_entry(planned):
    from harness.pilot import MODEL_FIELDS
    props = {"model": NONEMPTY, "base_url": NONEMPTY, "api_key_env": {"type": "string",
                                                                       "pattern": r"^[A-Za-z_][A-Za-z0-9_]*$"},
             "input_per_mtok": NUM0, "output_per_mtok": NUM0, "cached_input_per_mtok": NUM0,
             "role": {"enum": ["strong", "cheaper", "weaker"]}, "capabilities": capabilities_schema(),
             "min_request_interval_s": NUM0}
    assert set(props) == MODEL_FIELDS
    if planned:
        props.update(planned_attempts=POSINT, planning_cost_ceiling_usd=NUM0)
    return obj(props, ["model", "base_url", "input_per_mtok", "output_per_mtok"] + (
        ["planned_attempts", "planning_cost_ceiling_usd"] if planned else []))


def plan_spec_schema():
    return obj({"suite": NONEMPTY, "models": {"type": "array", "items": _model_entry(False)}, "repeats": POSINT,
                "max_steps": POSINT, "timeout_s": {"type": "number", "minimum": 0},
                "call_timeout_s": {"type": "number", "minimum": 0},
                "provider_retries": {"type": "integer", "minimum": 0},
                "reasoning_effort": {"enum": ["low", "medium", "high", None]},
                "seed": {"type": ["integer", "null"]},
                "max_input_tokens_per_call": POSINT, "max_output_tokens_per_call": POSINT,
                "max_total_tokens_per_attempt": {"type": ["integer", "null"]},
                "max_total_tokens_per_batch": {"type": ["integer", "null"]},
                "spending_limit_usd": {"type": "number", "minimum": 0}, "tasks": IDS,
                "pricing": obj({"pricing_version": NONEMPTY, "source": NONEMPTY, "effective_date": NONEMPTY},
                               ["pricing_version", "source", "effective_date"]),
                "name": STR, "surface": {"enum": ["api", "browser"]},
                "framing": {"enum": ["legacy-v1", "neutral", "disclosed"]},
                "exclusions": {"type": "array", "items": obj({"task_id": NONEMPTY, "reason": NONEMPTY},
                                                             ["task_id", "reason"])},
                "failure_review": STR, "human_assignments": {"type": ["string", "null"]},
                "input_overhead_tokens_per_call": INT0},
               ["suite", "models", "repeats", "max_steps", "timeout_s", "max_input_tokens_per_call",
                "max_output_tokens_per_call", "spending_limit_usd"])


def plan_schema():
    spec = plan_spec_schema()
    props = dict(spec["properties"])
    props.update({"schema_version": {"enum": ["1", "2"]}, "dry_run_only": {"const": True},
                  "execution_authorized": {"const": False}, "runtime_budget_enforcement": STR,
                  "remaining_requirements": {"type": "array", "items": STR},
                  "task_ids": IDS, "suite_manifest_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                  "task_plan": {"type": "array", "items": {"type": "object"}},
                  "models": {"type": "array", "items": _model_entry(True)},
                  "planning_cost_ceiling_usd": NUM0, "sampling": {"type": "object"},
                  "system_prompt_sha256": STR, "harness_source_sha256": STR, "tools_sha256": STR,
                  "retry_policy": STR, "plan_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                  "pricing": {"type": ["object", "null"]}, "name": {"type": ["string", "null"]}})
    return obj(props, ["schema_version", "suite", "task_plan", "models", "plan_sha256", "tools_sha256",
                       "system_prompt_sha256", "harness_source_sha256"])


def authorization_schema():
    return obj({"schema_version": {"const": "1"}, "plan_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "authorized_by": NONEMPTY, "spending_limit_usd": {"type": "number", "minimum": 0},
                "authorized_at": STR, "note": STR},
               ["schema_version", "plan_sha256", "authorized_by", "spending_limit_usd"])


def plan_state_schema():
    model = obj({"model": NONEMPTY, "status": {"enum": ["not_started", "running", "completed",
                                                         "completed_with_interruptions", "budget_stopped", "provider_quota",
                                                         "incomplete", "interrupted", "skipped"]},
                 "batch_id": {"type": ["string", "null"]}, "committed_usd": NUM0, "observed_usd": NUM0,
                 "unverified_usd": NUM0, "started_at": STR, "finished_at": STR, "reason": {"type": ["string", "null"]}},
                ["model", "status", "batch_id", "committed_usd"])
    return obj({"schema_version": {"const": "1"}, "plan_sha256": STR, "authorization_sha256": STR,
                "authorized_by": STR, "authorized_spending_limit_usd": NUM0, "created_at": STR,
                "resumed_at": {"type": "array", "items": STR}, "finished_at": STR,
                "model_order": IDS, "models": {"type": "array", "items": model}, "state_sha256": STR},
               ["schema_version", "plan_sha256", "authorization_sha256", "model_order", "models", "state_sha256"])


def batch_schema():
    attempt = obj({"task_id": NONEMPTY, "repeat_index": INT0, "run_id": {"type": ["string", "null"]},
                   "status": NONEMPTY, "reason": STR, "error": STR}, ["task_id", "repeat_index", "status"])
    return obj({"schema_version": {"const": "1"}, "batch_id": NONEMPTY, "created_at": STR, "suite": NONEMPTY,
                "suite_manifest_sha256": {"type": ["string", "null"]}, "model": NONEMPTY, "repeats": POSINT,
                "planned": {"type": "array", "items": {"type": "object"}},
                "status": {"enum": ["running", "completed", "incomplete", "interrupted", "budget_stopped", "provider_quota"]},
                "attempts": {"type": "array", "items": attempt}, "retry_policy": STR, "finished_at": STR,
                "resumed_at": {"type": "array", "items": STR}, "stop_reason": STR},
               ["schema_version", "batch_id", "suite", "model", "repeats", "planned", "status", "attempts"],
               extra=True)


def bank_state_schema():
    from harness.sandbox.simulator import BANK_SHAPES
    return obj({k: {"type": "array", "items": obj({f: ANY for f in fields}, extra=False)}
                for k, fields in BANK_SHAPES.items()})


from harness.selections import selection_schema

ARTIFACTS = {
    "selection": (selection_schema, "1"),
    # task-world 3, task-checks 2, task-controls 2, task-sessions 2: the opt-in
    # dynamic-v1 additions (docs/DYNAMICS.md). Every earlier file stays valid.
    # task-checks 5: typed completion_answer (answer_type, unit, places, options,
    # length) and completion_valid optional_claims (audit 2026-11-14).
    # task-checks 6: field_contains value_type "date" (failure review 2026-11-15).
    "task-metadata": (metadata_schema, "1"), "task-world": (world_schema, "4"), "task-checks": (checks_schema, "6"),
    "task-reference": (reference_schema, "1"), "task-controls": (controls_schema, "2"),
    "task-sessions": (sessions_schema, "2"), "suite-manifest": (manifest_schema, "1"),
    "pricing": (pricing_schema, "2"), "budget": (budget_schema, "1"), "plan-spec": (plan_spec_schema, "2"),
    "plan": (plan_schema, "2"), "authorization": (authorization_schema, "1"), "plan-state": (plan_state_schema, "1"),
    "batch": (batch_schema, "1"), "provider-capabilities": (capabilities_schema, "1"),
    "bank-state": (bank_state_schema, "1"),
}


def build(name):
    builder, version = ARTIFACTS[name]
    schema = builder()
    return {"$schema": DIALECT, "$id": f"{BASE_ID}{name}-v{version}.json", "title": f"OpenAgentBench {name}",
            "x-version": version, **schema}


def write_all(directory=SCHEMA_DIR):
    directory.mkdir(parents=True, exist_ok=True)
    for name in ARTIFACTS:
        (directory / f"{name}.schema.json").write_text(json.dumps(build(name), indent=2, sort_keys=True) + "\n",
                                                       encoding="utf-8", newline="\n")
    return sorted(ARTIFACTS)


def check_all(directory=SCHEMA_DIR):
    """Names of committed schema files that differ from the generator (empty means current)."""
    stale = []
    for name in ARTIFACTS:
        path = directory / f"{name}.schema.json"
        if not path.exists() or json.loads(path.read_text(encoding="utf-8")) != build(name):
            stale.append(name)
    extra = sorted(p.name for p in directory.glob("*.schema.json")
                   if p.name.removesuffix(".schema.json") not in ARTIFACTS)
    return stale + extra


def load(name):
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


TASK_FILES = {"metadata.json": "task-metadata", "world.json": "task-world", "checks.json": "task-checks",
              "reference.json": "task-reference", "controls.json": "task-controls", "sessions.json": "task-sessions"}


def _strip_nulls(value):
    if isinstance(value, dict):
        return {k: _strip_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_strip_nulls(v) for v in value]
    return value


def validate_repository(root):
    """Validate every committed task file, manifest and pilot document; returns a report."""
    root = Path(root)
    errors = {}
    checked = 0
    for path in sorted((root / "selections").glob("*.json")):
        checked += 1
        problems = validate(json.loads(path.read_text(encoding="utf-8")), load("selection"))
        if problems:
            errors[str(path.relative_to(root))] = problems[:5]
    for path in sorted((root / "tasks").rglob("*.json")):
        kind = "suite-manifest" if path.name == "MANIFEST.json" else TASK_FILES.get(path.name)
        if kind is None:
            continue
        checked += 1
        problems = validate(json.loads(path.read_text(encoding="utf-8")), load(kind))
        if problems:
            errors[str(path.relative_to(root))] = problems[:5]
    for path in sorted((root / "pilots").glob("*.json")):
        checked += 1
        kind = {"pricing-template.json": "pricing", "budget-template.json": "budget",
                "authorization-template.json": "authorization"}.get(path.name)
        data = json.loads(path.read_text(encoding="utf-8"))
        if kind is None:
            if "models" not in data:
                continue  # assignment templates are documented in docs/HUMAN_PROTOCOL.md
            kind = "plan-spec"
        # Templates leave operator choices null on purpose: nulls are unset fields
        # here (plan_evaluation refuses them), but every other field must conform.
        problems = [p for p in validate(_strip_nulls(data), load(kind))
                    if "missing required field" not in p and "does not match" not in p]
        if problems:
            errors[str(path.relative_to(root))] = problems[:5]
    return {"ok": not errors, "checked": checked, "errors": errors}
