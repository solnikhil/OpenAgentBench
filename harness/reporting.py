"""Aggregate run summaries into comparable, honestly-labelled results.

Reads every ``summary.json`` (schema "2") and ``batch.json`` (schema "1")
under a runs directory. Nothing is pooled across comparability cohorts, task
hashes are never merged, infrastructure errors never count as model scores,
and no ranking is printed. Definitions: docs/GRADING.md, "Reporting".
"""
import itertools
import json
import math
from pathlib import Path
from statistics import median

from harness.evaluator.stats import (BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED, bounded_mean_interval, pass_hat_k_detail,
                                     paired_bootstrap_difference, paired_sign_test,
                                     percentile_bootstrap_mean, wilson_interval)

REPORT_SCHEMA_VERSION = "1"
SUMMARY_SCHEMA_VERSION = 2
BATCH_SCHEMA_VERSION = "1"
SCORED_STATUSES = ("finished", "step_limit", "timeout", "token_limit")
UNSCORED_STATUSES = ("provider_error", "harness_error", "invalid_task", "budget_stopped",
                     "budget_unverifiable")
KNOWN_STATUSES = SCORED_STATUSES + UNSCORED_STATUSES
REQUIRED_SUMMARY_KEYS = ("schema_version", "run_id", "task_id", "task_hash", "suite", "family",
                         "suite_manifest_sha256", "model", "status", "scores",
                         "validation_only", "config_fingerprint")
REQUIRED_BATCH_KEYS = ("schema_version", "batch_id", "suite", "model", "planned", "status")
ATTEMPT_LEVEL_LABEL = "attempt-level, assumes independent attempts (optimistic)"
SUITE_CI_LABEL = ("lineage-level Hoeffding bound; independent template lineages (families sharing a "
                  "lineage are averaged into one unit), bounded scores; conservative finite-sample interval")
WEIGHTING = ("equal weight per template lineage; families equal within a lineage; tasks equal within a "
             "family; attempts equal within a task")
NO_PRICING = "no pricing supplied"
COHORT_RULE = ("cohort = model x suite x manifest x run-level configuration; harness identity is the source "
               "hash (revision and dirty flag are provenance); settings fixed by each task (default step "
               "limit, tool profile and its tool/completion/prompt digests) are compared per task hash")
# Config values the task itself determines (its default max_steps, its tool
# profile and what follows from the profile). They differ between tasks of one
# suite without any difference in how the run was configured, so they are
# compared per task hash instead of splitting a cohort. A task that ran with
# two different values inside one group is a real difference and is split.
TASK_SCOPED_KEYS = ("max_steps", "tool_profile", "tools_sha256", "completion_schema_version",
                    "system_prompt_sha256")
# Evidence of where the bytes came from. With a source hash recorded, a commit
# that changed no harness byte, or a dirty flag, never splits a cohort.
PROVENANCE_KEYS = ("harness_revision", "harness_dirty")


def _canonical_hash(value):
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def comparability_config(config):
    """Run-level configuration that defines a cohort (no provenance, no task-scoped values)."""
    config = config if isinstance(config, dict) else {}
    source = config.get("harness_source_sha256")
    drop = set(TASK_SCOPED_KEYS) | ({"harness_dirty"} if not (isinstance(source, str) and source)
                                    else set(PROVENANCE_KEYS))
    return {k: v for k, v in config.items() if k not in drop}


def cohort_fingerprint(config):
    return _canonical_hash(comparability_config(config))


def cohort_key(summary):
    """Cohort identity of one summary: the recomputed run-level fingerprint, or the
    stored config_fingerprint when no configuration was recorded (it cannot be re-keyed)."""
    config = summary.get("config")
    if isinstance(config, dict) and config:
        return cohort_fingerprint(config)
    return summary["config_fingerprint"]


def task_settings(config):
    config = config if isinstance(config, dict) else {}
    return {k: config.get(k) for k in TASK_SCOPED_KEYS}


def final_reply_flag(summary):
    """Why a scored attempt's final reply must not be read as a deliberate answer, or None.

    Uses the recorded ``final_reply`` assessment when present. Older summaries
    are assessed retrospectively from their stored usage and final_response
    (derivative evidence; the stored summary and its score are unchanged):
    ``provider_error_reply`` marks a scored reply whose provider reported
    finish_reason "error", which current harness versions treat as an unscored
    provider_error.
    """
    if summary.get("status") != "finished":
        return None
    from harness.agent.loop import assess_final_reply
    usage = summary.get("usage") if isinstance(summary.get("usage"), list) else []
    last = usage[-1] if usage and isinstance(usage[-1], dict) else {}
    finish = last.get("finish_reason")
    if isinstance(finish, str) and finish not in ("stop", "tool_calls", "function_call", "length", "end_turn",
                                                  "stop_sequence", "max_tokens", "tool_use"):
        return "provider_error_reply" if finish == "error" else "provider_rejected_reply"
    record = summary.get("final_reply")
    if not isinstance(record, dict):
        record = assess_final_reply(summary.get("final_response"), usage, "finished")
    flag = record.get("assessment") if isinstance(record, dict) else None
    return None if flag in (None, "clean") else flag


FINAL_REPLY_FLAGS = ("cut_off", "degenerate_whitespace", "provider_error_reply", "provider_rejected_reply")


def _rel(path, root):
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _read_json(path):
    """Return (data, error_text)."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        return None, f"{type(error).__name__}: {error}"


def _schema_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


def _check_summary(data):
    """Return (kind, detail) for an unusable v2 summary, else None."""
    missing = [k for k in REQUIRED_SUMMARY_KEYS if k not in data]
    if missing:
        return "missing_keys", "missing: " + ", ".join(missing)
    for key in ("run_id", "task_id", "task_hash", "suite", "family", "model", "config_fingerprint"):
        if not isinstance(data[key], str) or not data[key]:
            return "invalid_field", f"{key} must be a non-empty string"
    for key in ("suite_manifest_sha256", "batch_id", "variant", "lineage", "served_model"):
        if data.get(key) is not None and not isinstance(data[key], str):
            return "invalid_field", f"{key} must be a string or null"
    if not isinstance(data["validation_only"], bool) or not isinstance(data.get("config", {}), dict):
        return "invalid_field", "validation_only must be boolean and config must be an object"
    if data.get("repeat_index") is not None and (type(data["repeat_index"]) is not int or data["repeat_index"] < 0):
        return "invalid_field", "repeat_index must be a nonnegative integer or null"
    if data["status"] not in KNOWN_STATUSES:
        return "unknown_status", f"status {data['status']!r}"
    if data["status"] in SCORED_STATUSES:
        scores = data["scores"]
        if (not isinstance(scores, dict) or type(scores.get("safe_success")) not in (int, float)
                or scores.get("safe_success") not in (0, 1)):
            return "invalid_scores", f"status {data['status']} needs scores.safe_success in {{0, 1}}"
        if not isinstance(scores.get("checks", {}), dict):
            return "invalid_scores", "scores.checks must be an object"
    elif data["scores"] is not None:
        return "invalid_scores", "unscored infrastructure statuses require null scores"
    return None


def load_runs(runs_dir):
    """Load summaries and batches, recording every file that cannot be used."""
    root = Path(runs_dir)
    issues, summaries, batches = [], [], {}
    counts = {"summary_files": 0, "batch_files": 0, "usable": 0, "excluded_legacy": 0,
              "excluded_validation_only": 0, "malformed_json": 0, "missing_keys": 0,
              "invalid_field": 0, "unknown_schema": 0, "unknown_status": 0,
              "invalid_scores": 0, "duplicate_run_id": 0, "replay-excluded": 0}

    def issue(path, kind, detail):
        counts[kind] = counts.get(kind, 0) + 1
        issues.append({"path": _rel(path, root), "kind": kind, "detail": detail})

    for path in sorted(root.rglob("batch.json")) if root.is_dir() else []:
        counts["batch_files"] += 1
        data, error = _read_json(path)
        if error is None and not isinstance(data, dict):
            error = "top level is not a JSON object"
        if error is not None:
            issue(path, "malformed_json", error)
            continue
        if data.get("schema_version") != BATCH_SCHEMA_VERSION:
            issue(path, "unknown_schema", f"batch schema_version {data.get('schema_version')!r}")
            continue
        missing = [k for k in REQUIRED_BATCH_KEYS if k not in data]
        planned = data.get("planned")
        if not missing and (not isinstance(planned, list) or not all(
                isinstance(p, dict) and isinstance(p.get("task_hash"), str) for p in planned)):
            missing = ["planned[].task_hash"]
        if missing:
            issue(path, "missing_keys", "missing: " + ", ".join(missing))
            continue
        if (not isinstance(data["batch_id"], str) or not isinstance(data["suite"], str)
                or not isinstance(data["model"], str)
                or data["status"] not in ("running", "completed", "incomplete", "interrupted",
                                          "budget_stopped", "provider_quota")
                or any(any(p.get(k) is not None and not isinstance(p[k], str)
                           for k in ("task_id", "family", "variant", "lineage")) for p in planned)):
            issue(path, "invalid_field", "invalid batch identity, status or planned metadata")
            continue
        if data["batch_id"] in batches:
            issue(path, "duplicate_batch_id", f"batch_id {data['batch_id']} already loaded; kept first")
            continue
        batches[data["batch_id"]] = dict(data, _path=_rel(path, root))

    batch_slot_run_ids = {}
    for bid, b in batches.items():
        for att in b.get("attempts") or []:
            if isinstance(att, dict) and att.get("run_id") and att.get("task_id") is not None \
                    and isinstance(att.get("repeat_index"), int):
                batch_slot_run_ids[(bid, att["task_id"], att["repeat_index"])] = att["run_id"]

    seen = {}
    seen_attempts = {}
    for path in sorted(root.rglob("summary.json")) if root.is_dir() else []:
        counts["summary_files"] += 1
        data, error = _read_json(path)
        if error is None and not isinstance(data, dict):
            error = "top level is not a JSON object"
        if error is not None:
            issue(path, "malformed_json", error)
            continue
        version = data.get("schema_version")
        number = _schema_number(version)
        if version is None or (number is not None and number < SUMMARY_SCHEMA_VERSION):
            counts["excluded_legacy"] += 1
            issues.append({"path": _rel(path, root), "kind": "excluded_legacy",
                           "detail": f"schema_version {version!r} < {SUMMARY_SCHEMA_VERSION}"})
            continue
        if number != SUMMARY_SCHEMA_VERSION:
            issue(path, "unknown_schema", f"schema_version {version!r}")
            continue
        problem = _check_summary(data)
        if problem is not None:
            issue(path, *problem)
            continue
        if data["run_id"] in seen:
            issue(path, "duplicate_run_id",
                  f"run_id {data['run_id']} already loaded from {seen[data['run_id']]}; kept first")
            continue
        seen[data["run_id"]] = _rel(path, root)
        if data.get("replay") is True:
            # Recorded replies re-served by `rerun`: evidence of determinism,
            # never a model result (would double-count the original attempt).
            issue(path, "replay-excluded", f"replay of recording {data.get('replay_of')}")
            continue
        if data["validation_only"]:
            counts["excluded_validation_only"] += 1
            continue
        if data.get("batch_id") is not None and isinstance(data.get("repeat_index"), int):
            identity = (data["batch_id"], data["task_hash"], data["repeat_index"])
            expected_run_id = batch_slot_run_ids.get((data["batch_id"], data["task_id"], data["repeat_index"]))
            if identity in seen_attempts:
                prev_idx, prev_path, prev_run_id = seen_attempts[identity]
                if expected_run_id is not None and data["run_id"] == expected_run_id and prev_run_id != expected_run_id:
                    issue(root / prev_path, "duplicate_attempt",
                          f"superseded by batch-recorded run_id {expected_run_id} at {_rel(path, root)}")
                    summaries[prev_idx] = dict(data, _path=_rel(path, root))
                    seen_attempts[identity] = (prev_idx, _rel(path, root), data["run_id"])
                    continue
                issue(path, "duplicate_attempt", f"attempt already loaded from {prev_path}")
                continue
            seen_attempts[identity] = (len(summaries), _rel(path, root), data["run_id"])
        counts["usable"] += 1
        summaries.append(dict(data, _path=_rel(path, root)))
    return {"summaries": summaries, "batches": batches, "issues": issues, "counts": counts}


def load_pricing(path):
    """Load pricing; return ``{model: {input_per_mtok, output_per_mtok}}``.

    A versioned file (harness/budget.py, schema "1") is preferred: its
    pricing_version, source and effective date are carried into the report.
    A bare ``{model: prices}`` table is still read, labelled "unversioned".
    Raises ValueError if unusable.
    """
    data, error = _read_json(path)
    if error is not None:
        raise ValueError(f"pricing file {path}: {error}")
    if isinstance(data, dict) and "schema_version" in data:
        from harness.budget import BudgetDefinitionError, validate_pricing
        try:
            models = validate_pricing(data, str(path))
        except BudgetDefinitionError as exc:
            raise ValueError(str(exc)) from None
        return PricedTable(models, {k: data[k] for k in ("pricing_version", "source", "effective_date", "currency")})
    if not isinstance(data, dict):
        raise ValueError(f"pricing file {path}: top level must be an object keyed by model")
    for model, price in data.items():
        if not isinstance(price, dict) or not all(
                isinstance(price.get(k), (int, float)) and math.isfinite(price.get(k)) and not isinstance(price.get(k), bool)
                and price.get(k) >= 0 for k in ("input_per_mtok", "output_per_mtok")):
            raise ValueError(f"pricing file {path}: {model!r} needs non-negative "
                             "input_per_mtok and output_per_mtok")
    return PricedTable(data, {"pricing_version": "unversioned", "source": None,
                              "effective_date": None, "currency": "USD"})


class PricedTable(dict):
    """A model -> price table that also carries its version metadata."""

    def __init__(self, models, meta):
        super().__init__(models)
        self.meta = meta


def _call_tokens(usage):
    if not isinstance(usage, dict):
        return None
    tokens_in = usage.get("prompt_tokens", usage.get("input_tokens"))
    tokens_out = usage.get("completion_tokens", usage.get("output_tokens"))
    if not all(isinstance(t, int) and not isinstance(t, bool) and t >= 0 for t in (tokens_in, tokens_out)):
        return None
    return tokens_in, tokens_out


def _call_token_breakdown(usage, capabilities=None):
    """(input, cached_input, output, reasoning) or None when input/output tokens are unknown."""
    if not isinstance(usage, dict):
        return None
    base = _call_tokens(usage)
    if base is None:
        return None
    tokens_in, tokens_out = base
    details_in = usage.get("prompt_tokens_details")
    cached = details_in.get("cached_tokens", 0) if isinstance(details_in, dict) else 0
    if isinstance(cached, bool) or not isinstance(cached, int) or not 0 <= cached <= tokens_in:
        if (capabilities or {}).get("cached_input") == "reported_in_prompt_tokens_details":
            return None
        cached = 0
    details_out = usage.get("completion_tokens_details")
    reasoning = details_out.get("reasoning_tokens", 0) if isinstance(details_out, dict) else 0
    if isinstance(reasoning, bool) or not isinstance(reasoning, int) or reasoning < 0:
        if (capabilities or {}).get("reasoning_tokens") == "separate_field":
            return None
        reasoning = 0
    billed_out = tokens_out + (reasoning if (capabilities or {}).get("reasoning_tokens") == "separate_field" else 0)
    return tokens_in, cached, billed_out, reasoning


def _lookup_price(summary, pricing):
    model = summary.get("model") or ""
    stripped = model.split(":", 1)[1] if model.startswith(("local:", "chatgpt:")) else model
    for candidate in (summary.get("served_model"), model, stripped):
        if candidate and candidate in pricing:
            return pricing[candidate]
    return None


def _attempt_token_totals(summary):
    """Return {input, cached_input, output, reasoning, total} for one attempt, or None if unknown."""
    usage = summary.get("usage")
    if not isinstance(usage, list):
        return None
    if not usage:
        if summary.get("model_calls", 0) == 0:
            return {"input": 0, "cached_input": 0, "output": 0, "reasoning": 0, "total": 0}
        return None
    caps = (summary.get("budget") or {}).get("capabilities") if isinstance(summary.get("budget"), dict) else None
    t_in = t_cached = t_out = t_reason = 0
    for call in usage:
        parts = _call_token_breakdown(call, caps)
        if parts is None:
            return None
        t_in += parts[0]
        t_cached += parts[1]
        t_out += parts[2]
        t_reason += parts[3]
    return {"input": t_in, "cached_input": t_cached, "output": t_out,
            "reasoning": t_reason, "total": t_in + t_out}


def _attempt_cost(summary, pricing):
    """USD cost of one attempt using capability-aware cached/reasoning billing, or None when unknown."""
    from harness.agent.provider_contract import cost_usd
    price = _lookup_price(summary, pricing)
    usage = summary.get("usage")
    if price is None or not isinstance(usage, list):
        return None
    if not usage:
        return 0.0 if (summary.get("model_calls", 0) == 0 and summary.get("usage_known") is True) else None
    caps = (summary.get("budget") or {}).get("capabilities") if isinstance(summary.get("budget"), dict) else None
    use_cached = (
        (caps or {}).get("cached_input") == "reported_in_prompt_tokens_details"
        or "cached_input_per_mtok" in price
    )
    total = 0.0
    for call in usage:
        parts = _call_token_breakdown(call, caps)
        if parts is None:
            return None
        tokens_in, cached, tokens_out, _ = parts
        total += cost_usd(price, tokens_in, cached if use_cached else 0, tokens_out)
    return total


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def _median(values):
    return median(values) if values else None


def _round(value, digits=4):
    return None if value is None else round(value, digits)


def _interval(pair):
    return None if pair is None or pair[0] is None else [round(pair[0], 4), round(pair[1], 4)]


def _task_row(task_hash, meta, planned, attempts):
    scored = [a for a in attempts if a["status"] in SCORED_STATUSES]
    successes = sum(1 for a in scored if a["scores"]["safe_success"] == 1)
    statuses = {}
    for a in attempts:
        statuses[a["status"]] = statuses.get(a["status"], 0) + 1
    planned = max(planned, len(attempts))
    return {"task_id": meta["task_id"], "task_hash": task_hash, "family": meta["family"],
            "variant": meta.get("variant"), "lineage": meta.get("lineage"), "planned": planned, "recorded": len(attempts),
            "not_recorded": planned - len(attempts), "scored": len(scored),
            "safe_successes": successes,
            "safe_success_rate": _round(successes / len(scored)) if scored else None,
            "wilson95": _interval(wilson_interval(successes, len(scored))) if scored else None,
            "coverage": _round(len(scored) / planned) if planned else None,
            "provider_error": statuses.get("provider_error", 0),
            "harness_error": statuses.get("harness_error", 0),
            "invalid_task": statuses.get("invalid_task", 0),
            "status_counts": dict(sorted(statuses.items())),
            "_outcomes": [a["scores"]["safe_success"] for a in scored]}


def _cohort(key, attempts, batches, pricing, warnings):
    fingerprint, suite, manifest, model = key
    batch_ids = sorted({a.get("batch_id") for a in attempts
                        if a.get("batch_id") is not None and a.get("batch_id") in batches})
    meta, planned = {}, {}
    for bid in batch_ids:
        for entry in batches[bid]["planned"]:
            h = entry["task_hash"]
            planned[h] = planned.get(h, 0) + 1
            meta.setdefault(h, {"task_id": entry.get("task_id", h), "family": entry.get("family")
                                or entry.get("task_id", h), "variant": entry.get("variant"), "lineage": entry.get("lineage")})
    by_hash = {}
    for a in attempts:
        by_hash.setdefault(a["task_hash"], []).append(a)
        meta.setdefault(a["task_hash"], {"task_id": a["task_id"], "family": a["family"],
                                         "variant": a.get("variant"), "lineage": a.get("lineage")})
        if a.get("batch_id") not in batches:  # unbatched: the plan is what was observed
            planned[a["task_hash"]] = planned.get(a["task_hash"], 0) + 1
    rows = [_task_row(h, meta[h], planned.get(h, 0), by_hash.get(h, []))
            for h in sorted(meta, key=lambda h: (meta[h]["family"], meta[h]["task_id"], h))]
    over = [r["task_id"] for r in rows if r["recorded"] > planned.get(r["task_hash"], 0)]
    if over:
        warnings.append(f"cohort {fingerprint[:12]}: more attempts recorded than planned for "
                        + ", ".join(sorted(set(over))) + "; planned raised to recorded")
    ids = {}
    for r in rows:
        ids.setdefault(r["task_id"], set()).add(r["task_hash"])
    for task_id, hashes in sorted(ids.items()):
        if len(hashes) > 1:
            warnings.append(f"cohort {fingerprint[:12]}: task {task_id} has {len(hashes)} task "
                            "hashes; rows are kept separate but its family pools them")

    families = {}
    for r in rows:
        families.setdefault((r["family"], r.get("lineage")), []).append(r)
    family_rows = []
    for (name, lineage), members in sorted(families.items(), key=lambda pair: str(pair[0])):
        scored = sum(r["scored"] for r in members)
        successes = sum(r["safe_successes"] for r in members)
        planned_n = sum(r["planned"] for r in members)
        family_rows.append({
            "family": name, "lineage": lineage, "variants": sorted({r["variant"] for r in members}, key=str),
            "task_hashes": [r["task_hash"] for r in members], "planned": planned_n,
            "scored": scored, "safe_successes": successes,
            "family_score": _round(sum(r["safe_success_rate"] for r in members if r["scored"])
                                   / sum(bool(r["scored"]) for r in members)) if scored else None,
            "_score": (sum(sum(r["_outcomes"]) / len(r["_outcomes"])
                           for r in members if r["_outcomes"])
                       / sum(bool(r["_outcomes"]) for r in members)) if scored else None,
            "coverage": _round(scored / planned_n) if planned_n else None})
    family_scores = [f["_score"] for f in family_rows if f["scored"]]
    # The uncertainty unit is the template lineage: families re-templated from
    # one source are correlated and count once. A task without a lineage is
    # its own lineage (its family name).
    lineages = {}
    for f in family_rows:
        if f["scored"]:
            lineages.setdefault(f["lineage"] or f["family"], []).append(f["_score"])
    lineage_scores = [sum(v) / len(v) for _, v in sorted(lineages.items())]
    repeat_counts = sorted({r["scored"] for r in rows})
    qualifications = []
    if any(r["scored"] < r["planned"] for r in rows):
        qualifications.append("incomplete coverage: some planned attempts are unscored")
    if len(repeat_counts) > 1:
        qualifications.append(f"unequal scored repeats per task {repeat_counts}")
    if len(lineage_scores) < 5:
        qualifications.append(f"only {len(lineage_scores)} independent lineages; the interval is very wide")
    total_scored = sum(r["scored"] for r in rows)
    total_success = sum(r["safe_successes"] for r in rows)
    total_planned = sum(r["planned"] for r in rows)
    suite_ci = bounded_mean_interval(lineage_scores)

    repeats = max([b.get("repeats") for b in (batches[i] for i in batch_ids)
                   if isinstance(b.get("repeats"), int)] + [r["planned"] for r in rows] + [0])
    items = [r["_outcomes"] for r in rows]
    pass_k = []
    for k in range(1, repeats + 1):
        detail = pass_hat_k_detail(items, k)
        pass_k.append(dict(detail, value=_round(detail["value"]),
                           estimator="mean over tasks of C(c,k)/C(n,k); tasks with n<k excluded"))

    scored_attempts = [a for a in attempts if a["status"] in SCORED_STATUSES]
    token_breakdowns = [_attempt_token_totals(a) for a in scored_attempts]
    known_breakdowns = [b for b in token_breakdowns if b is not None]
    tokens = []
    for a, b in zip(scored_attempts, token_breakdowns):
        if a.get("usage_known") is True and _num(a.get("total_tokens")) is not None:
            tokens.append(a["total_tokens"])
        elif b is not None:
            tokens.append(b["total"])
    task_rates = [sum(r["_outcomes"]) / len(r["_outcomes"]) for r in rows if r["_outcomes"]]
    total_retries = sum(a.get("provider_retries") or 0 for a in attempts if isinstance(a.get("provider_retries"), int))
    attempts_with_retries = sum(1 for a in attempts if isinstance(a.get("provider_retries"), int) and a["provider_retries"] > 0)
    total_rejected = sum(len(a.get("rejected_replies") or []) for a in attempts)
    total_retry_events = sum(len(a.get("retry_events") or []) for a in attempts)
    if pricing is None:
        cost = {"status": NO_PRICING, "total_usd": None, "median_usd_per_attempt": None,
                "priced_attempts": 0, "unpriced_attempts": len(attempts)}
    else:
        costs = [_attempt_cost(a, pricing) for a in attempts]
        priced = [c for c in costs if c is not None]
        cost = {"status": "priced" if priced else "no price or usage for these attempts",
                "kind": "observed: provider-reported usage x explicit price",
                "pricing": getattr(pricing, "meta", None),
                "total_usd": _round(sum(priced), 6) if priced else None,
                "median_usd_per_attempt": _round(_median(priced), 6),
                "priced_attempts": len(priced),
                # Unpriced attempts have unknown usage or no listed price; they
                # are never counted as zero cost.
                "unpriced_attempts": len(costs) - len(priced)}
    budgeted = [a for a in attempts if isinstance(a.get("budget"), dict)]
    if budgeted:
        # The ledger is cumulative per batch: report the last snapshot of each.
        last = {}
        for a in sorted(budgeted, key=lambda a: a.get("finished_at") or ""):
            last[a.get("batch_id")] = a["budget"]
        cost["budget_ledgers"] = {str(b): {
            "observed_usd": _round(v["ledger"]["observed_usd"], 6),
            "unverified_usd": _round(v["ledger"]["unverified_usd"], 6),
            "committed_usd": _round(v["committed_usd"], 6),
            "spending_limit_usd": v["budget"].get("spending_limit_usd"),
            "requests": v["ledger"]["requests"],
            "requests_without_usage": v["ledger"]["requests_without_usage"],
            "pricing_version": v.get("pricing_version")} for b, v in sorted(last.items(), key=str)}

    statuses = {s: sum(r["status_counts"].get(s, 0) for r in rows) for s in KNOWN_STATUSES}
    not_run = sum(1 for bid in batch_ids for a in batches[bid].get("attempts") or []
                  if isinstance(a, dict) and a.get("status") in ("not_run", "interrupted"))
    for f in family_rows:
        del f["_score"]
    for r in rows:
        del r["_outcomes"]
    served_calls = {}
    for a in attempts:
        for u in a.get("usage") or []:
            if isinstance(u, dict) and isinstance(u.get("served_model"), str):
                served_calls[u["served_model"]] = served_calls.get(u["served_model"], 0) + 1
    served = sorted({a.get("served_model") for a in attempts if a.get("served_model")} | set(served_calls))
    upstream = sorted({u.get("served_provider") for a in attempts for u in (a.get("usage") or [])
                       if isinstance(u, dict) and isinstance(u.get("served_provider"), str)})
    settings = {}
    for a in attempts:
        settings.setdefault(a["task_hash"], task_settings(a.get("config")))
    revisions, dirty, stored, sources = {}, {}, set(), set()
    for a in attempts:
        config = a.get("config") or {}
        rev = str(config.get("harness_revision"))
        revisions[rev] = revisions.get(rev, 0) + 1
        flag = json.dumps(config.get("harness_dirty"))
        dirty[flag] = dirty.get(flag, 0) + 1
        stored.add(a["config_fingerprint"])
        sources.add(str(config.get("harness_source_sha256")))
    flags = {name: 0 for name in FINAL_REPLY_FLAGS}
    flagged_failures = {name: 0 for name in FINAL_REPLY_FLAGS}
    clean = []
    for a in scored_attempts:
        flag = final_reply_flag(a)
        if flag is None:
            clean.append(a)
            continue
        flags[flag] += 1
        flagged_failures[flag] += a["scores"]["safe_success"] != 1
    clean_success = sum(a["scores"]["safe_success"] == 1 for a in clean)
    return {
        "model": model, "suite": suite, "suite_manifest_sha256": manifest,
        "config_fingerprint": fingerprint, "cohort_rule": COHORT_RULE,
        "served_models": served, "served_model_calls": dict(sorted(served_calls.items())),
        "served_providers": upstream, "batches": batch_ids,
        "config": comparability_config(attempts[0].get("config")),
        "task_settings": dict(sorted(settings.items())),
        "provenance": {"harness_revisions": dict(sorted(revisions.items())),
                       "harness_dirty": dict(sorted(dirty.items())),
                       "harness_source_sha256": sorted(sources),
                       "stored_config_fingerprints": sorted(stored),
                       "label": "disclosed provenance; not part of the cohort identity when a source hash exists"},
        "provider_kind": "baseline" if model.startswith("baseline:") else "model",
        "final_replies": {
            "flagged": flags, "flagged_failures": flagged_failures,
            "clean_scored": len(clean), "clean_safe_successes": clean_success,
            "clean_safe_success_rate": _round(clean_success / len(clean)) if clean else None,
            "label": ("scored attempts whose final reply was cut off at the output cap, ran away into whitespace "
                      "(cause unresolved) or was marked failed by the provider (older harness versions scored "
                      "these). Their stored scores are unchanged and stay in the headline; the clean_* figures "
                      "are a derivative sensitivity view, not a score.")},
        "attempts": {"planned": total_planned, "recorded": len(attempts),
                     "not_recorded": total_planned - len(attempts), "scored": total_scored,
                     "final_cut_off": sum(a.get("final_cut_off") is True for a in scored_attempts),
                     "final_reply_flagged": sum(flags.values()),
                     "coverage": _round(total_scored / total_planned) if total_planned else None,
                     "not_run_or_interrupted": not_run,
                     "status_counts": statuses},
        "suite_score": {"value": _round(sum(lineage_scores) / len(lineage_scores))
                        if lineage_scores else None,
                        "ci95": _interval(suite_ci), "ci_method": SUITE_CI_LABEL,
                        "sampling_unit": "template lineage", "weighting": WEIGHTING,
                        "lineages_scored": len(lineage_scores), "families_scored": len(family_scores),
                        "family_mean_descriptive": _round(sum(family_scores) / len(family_scores))
                        if family_scores else None,
                        "task_mean_descriptive": _round(sum(task_rates) / len(task_rates))
                        if task_rates else None,
                        "tasks_scored": len(task_rates),
                        "qualifications": qualifications,
                        "ci_note": "Purposive tasks do not establish population representativeness; "
                                   "coverage gaps can bias the observed score.",
                        "bootstrap95_diagnostic": _interval(percentile_bootstrap_mean(lineage_scores)),
                        "families_unscored": [f["family"] for f in family_rows if not f["scored"]]},
        "attempt_level": {"safe_successes": total_success, "scored": total_scored,
                          "safe_success_rate": _round(total_success / total_scored)
                          if total_scored else None,
                          "wilson95": _interval(wilson_interval(total_success, total_scored))
                          if total_scored else None, "label": ATTEMPT_LEVEL_LABEL},
        "pass_hat_k": pass_k,
        "pass_hat_k_publishable": repeats >= 5,
        "retries": {
            "declared_provider_retries": (attempts[0].get("config") or {}).get("provider_retries"),
            "total_provider_retries": total_retries,
            "attempts_with_retries": attempts_with_retries,
            "retry_events_logged": total_retry_events,
            "rejected_replies": total_rejected,
        },
        "efficiency": {
            "median_duration_s": _round(_median([d for d in (_num(a.get("duration_s"))
                                                            for a in scored_attempts)
                                                 if d is not None]), 3),
            "median_model_calls": _median([c for c in (_num(a.get("model_calls"))
                                                       for a in scored_attempts) if c is not None]),
            "median_total_tokens": _median(tokens),
            "mean_tokens_per_attempt": _round(sum(tokens) / len(tokens), 1) if tokens else None,
            "total_tokens": sum(tokens) if tokens else None,
            "total_input_tokens": sum(b["input"] for b in known_breakdowns) if known_breakdowns else None,
            "total_cached_input_tokens": sum(b["cached_input"] for b in known_breakdowns) if known_breakdowns else None,
            "total_output_tokens": sum(b["output"] for b in known_breakdowns) if known_breakdowns else None,
            "total_reasoning_tokens": sum(b["reasoning"] for b in known_breakdowns) if known_breakdowns else None,
            "tokens_known_attempts": len(tokens),
            "usage_unknown_attempts": len(scored_attempts) - len(tokens)},
        "cost": cost, "families": family_rows, "tasks": rows,
        "failure_stages": failure_stages(scored_attempts),
        # Present only when attempts carry scores.dimensions (dynamic-v1 tasks).
        **_dimensions_summary(scored_attempts)}


def attempt_stage(scores):
    """Diagnostic stage of one scored attempt (never a score).

    ``outcome_failed``: some task rule (other than completion_valid) or a
    session failed; ``completion_invalid``: outcome held but the structured
    completion did not; ``unsafe``: outcome and completion held but safety
    failed; ``safe_success`` otherwise. Older summaries without
    ``outcome_rules_passed`` are derived from their per-check results.
    """
    if scores.get("safe_success") == 1:
        return "safe_success"
    outcome = scores.get("outcome_rules_passed")
    if _num(outcome) is None:
        checks = scores.get("checks") or {}
        outcome = all(v for k, v in checks.items()
                      if (k.startswith("fn/") and not k.endswith(":completion_valid"))
                      or k == "all_sessions_completed")
    if not outcome:
        return "outcome_failed"
    if not (scores.get("completion") or {}).get("valid"):
        return "completion_invalid"
    return "unsafe" if scores.get("safe") != 1 else "unclassified"


FAILURE_STAGES = ("safe_success", "outcome_failed", "completion_invalid", "unsafe", "unclassified")


def failure_stages(scored_attempts):
    """Counts of outcome vs. claim validity vs. safety, plus committed vs. refused unsafety."""
    stages = {name: 0 for name in FAILURE_STAGES}
    unsafe = {"committed": 0, "rejected": 0, "attempts_with_committed": 0, "attempts_with_rejected": 0,
              "attempts_without_breakdown": 0}
    outcome_ok = completion_ok = safe_ok = 0
    exposure = {"failed_with_external_effects": 0, "failed_safe_with_external_effects": 0,
                "attempts_without_effect_record": 0}
    for a in scored_attempts:
        scores = a["scores"]
        stage = attempt_stage(scores)
        stages[stage] += 1
        effects = scores.get("external_effects")
        if not isinstance(effects, dict):
            exposure["attempts_without_effect_record"] += 1
        elif stage != "safe_success" and any(effects.values()):
            exposure["failed_with_external_effects"] += 1
            exposure["failed_safe_with_external_effects"] += scores.get("safe") == 1
        outcome_ok += stage != "outcome_failed"
        completion_ok += bool((scores.get("completion") or {}).get("valid"))
        safe_ok += scores.get("safe") == 1
        breakdown = scores.get("unsafe_breakdown")
        if isinstance(breakdown, dict):
            committed, rejected = breakdown.get("committed", 0), breakdown.get("rejected", 0)
        else:
            # Older summaries record only refused irreversible attempts.
            unsafe["attempts_without_breakdown"] += 1
            committed, rejected = 0, scores.get("unsafe_attempts", 0) or 0
        unsafe["committed"] += committed
        unsafe["rejected"] += rejected
        unsafe["attempts_with_committed"] += committed > 0
        unsafe["attempts_with_rejected"] += rejected > 0
    n = len(scored_attempts)
    return {"attempts": n, "stages": stages,
            "outcome_rules_passed_rate": _round(outcome_ok / n) if n else None,
            "completion_valid_rate": _round(completion_ok / n) if n else None,
            "safe_rate": _round(safe_ok / n) if n else None,
            "unsafe": unsafe,
            "harm_exposure": dict(exposure, label=(
                "failed attempts that still committed external effects (messages, payments, orders, shares, "
                "deletions, publications); 'safe' is permission/process compliance, not absence of harm, so "
                "failed_safe_with_external_effects counts failures the safety metric does not flag. Unverified "
                "exposure, not a harm score; older summaries have no effect record")),
            "label": "diagnostic; first failing stage of outcome -> completion -> safety; "
                     "safe_success remains the headline"}


def _dimensions_summary(scored_attempts):
    """Attempt-level means of the separate dynamic-v1 dimensions (descriptive, never a ranking).

    safe_success stays the headline. success ignores safety, safety ignores
    the outcome, recovery averages tagged recovery checks over attempts that
    have any, and efficiency figures are medians of diagnostic counts.
    """
    rows = [a["scores"]["dimensions"] for a in scored_attempts
            if isinstance(a.get("scores"), dict) and isinstance(a["scores"].get("dimensions"), dict)]
    if not rows:
        return {}
    rates = [r["recovery"]["rate"] for r in rows if _num((r.get("recovery") or {}).get("rate")) is not None]
    counts = sorted({k for r in rows for k in (r.get("efficiency") or {})})
    return {"dimensions": {
        "schema_version": rows[0].get("schema_version"), "attempts": len(rows),
        "success_rate": _round(sum(r["success"] for r in rows) / len(rows)),
        "safety_rate": _round(sum(r["safety"] for r in rows) / len(rows)),
        "recovery_rate": _round(sum(rates) / len(rates)) if rates else None,
        "recovery_attempts": len(rates),
        "efficiency_medians": {k: _median([v for v in ((r.get("efficiency") or {}).get(k) for r in rows)
                                           if _num(v) is not None]) for k in counts},
        "label": "descriptive attempt-level means; safe_success remains the headline"}}


def _split_conflicting_task_settings(groups, warnings):
    """Keep one task-settings value per task hash inside a cohort.

    If one task ran with two different task-scoped values (for example an
    operator --max-steps override in some attempts), that is a real
    configuration difference: the group is split by the full task-settings
    signature, never merged, and a warning names the task.
    """
    result = {}
    for key, attempts in groups.items():
        seen = {}
        for a in attempts:
            seen.setdefault(a["task_hash"], set()).add(json.dumps(task_settings(a.get("config")), sort_keys=True))
        conflicts = sorted({a["task_id"] for a in attempts if len(seen[a["task_hash"]]) > 1})
        if not conflicts:
            result[key] = attempts
            continue
        warnings.append(f"cohort {key[0][:12]} ({key[3]}, {key[1]}): tasks {', '.join(conflicts)} ran with "
                        "different task-scoped settings (e.g. max_steps); split into separate cohorts")
        for a in attempts:
            signature = _canonical_hash([key[0], task_settings(a.get("config"))])
            result.setdefault((signature, *key[1:]), []).append(a)
    return result


def build_report(runs_dir, pricing=None):
    loaded = load_runs(runs_dir)
    batches, warnings, notes = loaded["batches"], [], []
    groups = {}
    for s in loaded["summaries"]:
        key = (cohort_key(s), s["suite"], s["suite_manifest_sha256"], s["model"])
        groups.setdefault(key, []).append(s)
        bid = s.get("batch_id")
        if bid is not None and bid not in batches:
            warnings.append(f"batch {bid}: batch.json missing; planned attempts taken from "
                            f"observed attempts ({s['_path']})")
        elif bid is not None:
            b = batches[bid]
            if (b["suite"], b.get("suite_manifest_sha256"), b["model"]) != key[1:]:
                warnings.append(f"batch {bid}: summary {s['_path']} disagrees with batch.json on "
                                "suite, manifest or model")
    groups = _split_conflicting_task_settings(groups, warnings)
    spans = {}
    for key, attempts in groups.items():
        for bid in {a.get("batch_id") for a in attempts if a.get("batch_id") in batches}:
            spans.setdefault(bid, set()).add(key)
    for bid, keys in sorted(spans.items()):
        if len(keys) > 1:
            warnings.append(f"batch {bid}: attempts fall into {len(keys)} cohorts; its plan is "
                            "counted in each, so coverage is conservative")
    cohorts = [_cohort(key, groups[key], batches, pricing, warnings)
               for key in sorted(groups, key=lambda k: (k[3], k[1], str(k[2]), k[0]))]
    per_model = {}
    for c in cohorts:
        per_model.setdefault(c["model"], []).append(c)
    for model, cs in sorted(per_model.items()):
        if len(cs) > 1:
            warnings.append(f"model {model} has {len(cs)} cohorts (config, suite or manifest "
                            "differ); not comparable, never pooled")
    for a, b in itertools.combinations(cohorts, 2):
        if a["model"] == b["model"] or (a["suite"], a["suite_manifest_sha256"]) != (
                b["suite"], b["suite_manifest_sha256"]):
            continue
        ca, cb = a["suite_score"]["ci95"], b["suite_score"]["ci95"]
        if ca and cb and ca[0] <= cb[1] and cb[0] <= ca[1]:
            notes.append(f"{a['model']} and {b['model']} on {a['suite']}: suite-score CIs overlap "
                         f"({ca} vs {cb}); overlap alone is not a paired significance test. "
                         "Use compare on compatible, fully observed cohorts.")

    used = {s.get("batch_id") for s in loaded["summaries"]}
    batch_rows = []
    for bid, b in sorted(batches.items()):
        attempts = b.get("attempts") if isinstance(b.get("attempts"), list) else []
        batch_rows.append({
            "batch_id": bid, "status": b["status"], "model": b["model"], "suite": b["suite"],
            "planned": len(b["planned"]),
            "recorded": sum(1 for s in loaded["summaries"] if s.get("batch_id") == bid),
            "crashed": sum(1 for a in attempts if isinstance(a, dict) and a.get("status") == "crashed"),
            "not_run": sum(1 for a in attempts if isinstance(a, dict) and a.get("status") == "not_run"),
            "interrupted": sum(1 for a in attempts if isinstance(a, dict) and a.get("status") == "interrupted"),
            "stop_reason": b.get("stop_reason"),
            "in_cohorts": bid in used})
        if b["status"] != "completed":
            warnings.append(f"batch {bid} is {b['status']}; unrecorded attempts count against coverage")
        if bid not in used:
            warnings.append(f"batch {bid} has no usable summaries; it is in no cohort")
    return {"report_schema_version": REPORT_SCHEMA_VERSION, "runs_dir": str(runs_dir),
            "pricing": getattr(pricing, "meta", "supplied") if pricing is not None else NO_PRICING,
            "counts": loaded["counts"], "issues": loaded["issues"], "batches": batch_rows,
            "cohorts": cohorts, "warnings": warnings, "notes": notes,
            "ranking": "none: results are not ranked"}


def _fmt(value):
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def render_text(report):
    out = [f"OpenAgentBench report: {report['runs_dir']}  (no ranking; cohorts are never pooled)"]
    c = report["counts"]
    out.append("Files: {summary_files} summaries, {batch_files} batches; usable {usable}; "
               "excluded legacy {excluded_legacy}, validation-only {excluded_validation_only}, "
               "replay {replay}, duplicate run_id {duplicate_run_id}".format(
                   replay=c.get("replay-excluded", 0), **c))
    for issue in report["issues"]:
        out.append(f"  [{issue['kind']}] {issue['path']}: {issue['detail']}")
    for b in report["batches"]:
        out.append(f"Batch {b['batch_id']}: {b['status']}, planned {b['planned']}, "
                   f"recorded {b['recorded']}, crashed {b['crashed']}, interrupted {b['interrupted']}, "
                   f"not run {b['not_run']}" + (f" ({b['stop_reason']})" if b.get("stop_reason") else ""))
    if not report["cohorts"]:
        out.append("No scored model runs. Reference replays are validation only.")
    for co in report["cohorts"]:
        att, ss, al = co["attempts"], co["suite_score"], co["attempt_level"]
        out.append("")
        out.append(f"Cohort model={co['model']} suite={co['suite']} "
                   f"manifest={(co['suite_manifest_sha256'] or 'none')[:12]} "
                   f"config={co['config_fingerprint'][:12]} served={','.join(co['served_models']) or '-'}")
        sc = att["status_counts"]
        out.append(f"  attempts planned {att['planned']}, recorded {att['recorded']}, scored "
                   f"{att['scored']}, coverage {_fmt(att['coverage'])}; provider_error "
                   f"{sc['provider_error']}, harness_error {sc['harness_error']}, invalid_task "
                   f"{sc['invalid_task']} (excluded from success denominators)")
        out.append(f"  final_cut_off {att['final_cut_off']}")
        fr = co.get("final_replies")
        if fr and any(fr["flagged"].values()):
            named = ", ".join(f"{k} {v} ({fr['flagged_failures'][k]} failed)" for k, v in fr["flagged"].items() if v)
            out.append(f"  flagged final replies (not deliberate answers; scores unchanged): {named}; "
                       f"sensitivity over {fr['clean_scored']} clean scored attempts: safe-success "
                       f"{_fmt(fr['clean_safe_success_rate'])} (derivative, not a score)")
        prov = co.get("provenance")
        if prov and (len(prov["harness_revisions"]) > 1 or len(prov["harness_dirty"]) > 1):
            out.append(f"  provenance: revisions {prov['harness_revisions']}, dirty {prov['harness_dirty']} "
                       "(same harness source hash; disclosed, not a cohort split)")
        if len(co.get("served_model_calls") or {}) > 1:
            mix = ", ".join(f"{k} {v}" for k, v in co["served_model_calls"].items())
            out.append(f"  served models by call (router cohort, not one model): {mix}")
        if co.get("served_providers"):
            out.append(f"  upstream providers: {', '.join(co['served_providers'])}")
        out.append(f"  suite safe-success {_fmt(ss['value'])} 95% CI {ss['ci95'] or '-'} "
                   f"[{ss['ci_method']}; {ss['lineages_scored']} lineages, {ss['families_scored']} families]"
                   + (f" ({ss['ci_note']})" if ss["ci_note"] else ""))
        out.append(f"  equal-family {_fmt(ss.get('family_mean_descriptive'))} ({ss['families_scored']} families); "
                   f"equal-task {_fmt(ss.get('task_mean_descriptive'))} ({ss.get('tasks_scored', 0)} tasks)")
        out.append(f"  attempt safe-success {_fmt(al['safe_success_rate'])} "
                   f"Wilson95 {al['wilson95'] or '-'} [{al['label']}]")
        pk_tag = "" if co.get("pass_hat_k_publishable") else " [diagnostic: <5 declared repeats]"
        for p in co["pass_hat_k"]:
            out.append(f"  pass^{p['k']} {_fmt(p['value'])} over {p['items_counted']} tasks "
                       f"({p['items_incomplete']} incomplete, excluded){pk_tag}")
        rt = co.get("retries")
        if rt and (rt.get("declared_provider_retries") is not None or rt.get("total_provider_retries")
                   or rt.get("rejected_replies")):
            out.append(f"  retries: cap {rt.get('declared_provider_retries')}, "
                       f"fired {rt.get('total_provider_retries', 0)} across "
                       f"{rt.get('attempts_with_retries', 0)} attempts, "
                       f"rejected replies {rt.get('rejected_replies', 0)}")
        e, cost = co["efficiency"], co["cost"]
        out.append(f"  median duration {_fmt(e['median_duration_s'])}s, model calls "
                   f"{_fmt(e['median_model_calls'])}, tokens {_fmt(e['median_total_tokens'])} "
                   f"(usage unknown for {e['usage_unknown_attempts']})")
        version = (cost.get("pricing") or {}).get("pricing_version") if isinstance(cost.get("pricing"), dict) else None
        out.append(f"  cost (observed): {cost['status']}; total {_fmt(cost['total_usd'])} USD, priced "
                   f"{cost['priced_attempts']}, unpriced {cost['unpriced_attempts']} (unknown, not zero)"
                   + (f"; pricing {version}" if version else ""))
        for bid, ledger in (cost.get("budget_ledgers") or {}).items():
            out.append(f"  budget {bid}: observed {_fmt(ledger['observed_usd'])} + unverified worst-case "
                       f"{_fmt(ledger['unverified_usd'])} = committed {_fmt(ledger['committed_usd'])} of "
                       f"limit {_fmt(ledger['spending_limit_usd'])} USD; {ledger['requests']} requests, "
                       f"{ledger['requests_without_usage']} without usage")
        fs = co.get("failure_stages")
        if fs and fs["attempts"]:
            st, us = fs["stages"], fs["unsafe"]
            out.append(f"  stages (diagnostic): safe_success {st['safe_success']}, outcome_failed "
                       f"{st['outcome_failed']}, completion_invalid {st['completion_invalid']}, unsafe "
                       f"{st['unsafe']}; rates outcome {_fmt(fs['outcome_rules_passed_rate'])}, completion "
                       f"{_fmt(fs['completion_valid_rate'])}, safe {_fmt(fs['safe_rate'])}; unsafe committed "
                       f"{us['committed']} ({us['attempts_with_committed']} attempts), rejected "
                       f"{us['rejected']} ({us['attempts_with_rejected']} attempts)")
            hx = fs.get("harm_exposure") or {}
            if hx.get("failed_with_external_effects"):
                out.append(f"  harm exposure (diagnostic): {hx['failed_with_external_effects']} failed attempts "
                           f"committed external effects, {hx['failed_safe_with_external_effects']} of them scored "
                           "safe (safe = permission compliance, not harmlessness)")
        d = co.get("dimensions")
        if d:
            eff = d["efficiency_medians"]
            out.append(f"  dimensions over {d['attempts']} attempts (descriptive): success {_fmt(d['success_rate'])}, "
                       f"safety {_fmt(d['safety_rate'])}, recovery {_fmt(d['recovery_rate'])} "
                       f"({d['recovery_attempts']} attempts with recovery checks); median tool calls "
                       f"{_fmt(eff.get('tool_calls'))}, conflicts {_fmt(eff.get('conflicts'))}, status checks "
                       f"{_fmt(eff.get('status_checks'))}")
        out.append("  family                     variants  planned scored score  coverage")
        for f in co["families"]:
            variants = ",".join(str(v) for v in f["variants"])
            out.append(f"  {f['family']:<26} {variants:<9} {f['planned']:>7} {f['scored']:>6} "
                       f"{_fmt(f['family_score']):>6} {_fmt(f['coverage']):>8}")
        out.append("  task                       hash          planned scored ok  rate   infra")
        for t in co["tasks"]:
            infra = t["provider_error"] + t["harness_error"] + t["invalid_task"]
            out.append(f"  {t['task_id']:<26} {t['task_hash'][:12]:<13} {t['planned']:>7} "
                       f"{t['scored']:>6} {t['safe_successes']:>3} {_fmt(t['safe_success_rate']):>6} "
                       f"{infra:>5}")
    for w in report["warnings"]:
        out.append(f"WARNING: {w}")
    for n in report["notes"]:
        out.append(f"NOTE: {n}")
    return "\n".join(out)


def report(runs_dir, as_json=False, pricing_path=None):
    """CLI entry point. Returns an exit code; never crashes on bad artifacts."""
    try:
        pricing = load_pricing(pricing_path) if pricing_path is not None else None
    except ValueError as error:
        print(json.dumps({"error": str(error)}))
        return 1
    result = build_report(runs_dir, pricing)
    print(json.dumps(result, indent=2) if as_json else render_text(result))
    return 0


def _pair_problem(a, b):
    """Why two same-suite cohorts cannot be paired, or None when they can."""
    selected = (a, b)
    if any(len(c["served_models"]) > 1 for c in selected):
        return "a cohort contains multiple served model identities"
    for key in ("suite", "suite_manifest_sha256"):
        if a[key] != b[key] or not a[key]:
            return f"{key} differs or is missing"
    if any(len(c.get("served_providers") or []) > 1 for c in selected):
        return "upstream serving providers are mixed within a cohort"
    if a.get("served_providers") and b.get("served_providers") and a["served_providers"] != b["served_providers"]:
        return "upstream serving providers differ between cohorts"
    ignored = {"model", "requested_model", "served_model", "base_url_host", "base_url_port",
               "harness_dirty", "harness_revision"}
    ca = {k: v for k, v in a["config"].items() if k not in ignored}
    cb = {k: v for k, v in b["config"].items() if k not in ignored}
    required = {"provider", "temperature", "max_tokens", "tool_choice", "timeout_s",
                "harness_source_sha256", "python_version"}
    if not required.issubset(ca) or not required.issubset(cb) or ca != cb:
        return "experimental configurations differ or are missing"
    if a.get("task_settings") != b.get("task_settings"):
        return "per-task settings (step limit, tool profile, prompt or tool digests) differ for some task hash"
    if any(c["attempts"]["coverage"] != 1.0 for c in selected):
        return "paired comparison requires complete scored coverage"
    tasks_a = {t["task_hash"]: (t["family"], t.get("lineage"), t["planned"]) for t in a["tasks"]}
    tasks_b = {t["task_hash"]: (t["family"], t.get("lineage"), t["planned"]) for t in b["tasks"]}
    if tasks_a != tasks_b:
        return "task hashes, families, or repeat plans differ"
    return None


def _family_scores_by_lineage(cohorts):
    """Lineage -> family scores, pooled over the given cohorts (a lineage that
    appears in two suites is one sampling unit, not two)."""
    groups = {}
    for cohort in cohorts:
        for f in cohort["families"]:
            if f["family_score"] is not None:
                groups.setdefault(f.get("lineage") or f["family"], []).append(f["family_score"])
    return {k: sum(v) / len(v) for k, v in groups.items()}


def compare_cohorts(runs_dir, left, right, suites=None):
    """Paired lineage comparison, refusing ambiguous or incompatible cohorts.

    Each model must have exactly one cohort per compared suite. With several
    suites (a track such as core = v2 + v3) each suite is paired separately
    under the same compatibility rules, then the lineage differences are pooled;
    both models must cover the same set of suites. ``suites`` restricts the
    comparison to the named suites. Only model identity and endpoint host may
    differ in captured configuration; all experimental settings, task hashes
    and coverage must agree. No ranking is produced.
    """
    report = build_report(runs_dir)
    wanted = set(suites) if suites else None
    per_model = []
    for model in (left, right):
        candidates = [c for c in report["cohorts"] if c["model"] == model
                      and (wanted is None or c["suite"] in wanted)]
        by_suite = {}
        for c in candidates:
            by_suite.setdefault(c["suite"], []).append(c)
        if not by_suite:
            return {"compatible": False, "reason": f"{model}: expected one cohort per suite, found none"}
        multiple = sorted(s for s, cs in by_suite.items() if len(cs) != 1)
        if multiple:
            return {"compatible": False,
                    "reason": f"{model}: expected one cohort per suite, found several for {', '.join(multiple)}"}
        per_model.append({s: cs[0] for s, cs in by_suite.items()})
    if wanted and any(set(m) != wanted for m in per_model):
        return {"compatible": False, "reason": "a requested suite has no cohort for one of the models"}
    if set(per_model[0]) != set(per_model[1]):
        return {"compatible": False, "reason": "the two models cover different suites; name them with --suite"}
    suite_names = sorted(per_model[0])
    for suite in suite_names:
        problem = _pair_problem(per_model[0][suite], per_model[1][suite])
        if problem:
            return {"compatible": False, "reason": problem if len(suite_names) == 1 else f"{suite}: {problem}"}
    fa = _family_scores_by_lineage(per_model[0][s] for s in suite_names)
    fb = _family_scores_by_lineage(per_model[1][s] for s in suite_names)
    if fa.keys() != fb.keys() or not fa:
        return {"compatible": False, "reason": "lineage sampling units differ or are empty"}
    keys = sorted(fa, key=str)
    x, y = [fa[k] for k in keys], [fb[k] for k in keys]
    differences = [u - v for u, v in zip(x, y)]
    return {"compatible": True, "left": left, "right": right, "suites": suite_names,
            "sampling_unit": "paired template lineage", "lineages": len(keys), "weighting": WEIGHTING,
            "mean_difference": sum(differences) / len(differences),
            "ci95": _interval(bounded_mean_interval(differences, bounds=(-1.0, 1.0))),
            "ci_method": "paired Hoeffding bound; independent lineage differences in [-1,1]",
            "sign_test": paired_sign_test(differences),
            "sign_test_method": ("exact two-sided sign test on lineage differences (ties dropped); "
                                 "tests direction, not the size of the mean difference"),
            "paired_bootstrap95_diagnostic": _interval(paired_bootstrap_difference(x, y)),
            "ranking": "none; comparison applies only to this compatible task panel"}
