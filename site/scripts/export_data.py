#!/usr/bin/env python3
"""Export scored OpenAgentBench runs to site/data/results.json (stdlib only, read-only).

Reads every ``summary.json`` under the run roots listed in ENTRIES below, keeps
attempts whose status the harness scores (finished, step_limit, timeout,
token_limit; see harness/reporting.py), and aggregates them per cohort, suite
and Sovereign lineage. Nothing here calls a model, writes under runs/, or
reads credentials.

Rules (mirroring harness/reporting.py where it applies):
  * The task inventory and its pinned hashes come from the tracked
    ``tasks/<suite>/MANIFEST.json`` files, so the export is reproducible from a
    clean checkout plus the run directories.
  * provider_error / harness_error and other unscored attempts never count.
  * Current (non-historical) entries must match the pinned task hash exactly;
    a mismatching attempt is dropped and counted, never scored.
  * Attempts are weighted equally within a task; tasks equally within a cohort.
  * An entry with ``dedupe: "first_root"`` keeps, per task, only the scored
    attempts of the first root (in listed order) that has one, so a re-run in a
    later root never pools with an earlier one.
  * A cohort is ``complete`` only when every one of its tasks has a scored
    attempt. Incomplete cohorts are exported and flagged, never ranked or plotted.
  * Token totals follow the harness: input (prompt) + output (completion)
    tokens summed over every model call of an attempt. An attempt with model
    calls but no usage records has unknown tokens (null), not zero.
  * Token efficiency = safe-solved tasks / (total tokens / 1,000,000).
  * Cost is an estimate at the list prices in site/scripts/pricing.json.
  * The reasoning effort of every attempt is checked: a non-null
    ``config.reasoning_effort`` must equal the entry's effort.

Usage:  python site/scripts/export_data.py [--out site/data/results.json]
"""
import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE.parent
ROOT = SITE.parent
RUNS = ROOT / "runs"
TASKS = ROOT / "tasks"
PRICING = HERE / "pricing.json"

SCORED = ("finished", "step_limit", "timeout", "token_limit")
# A sweep whose progress file was touched within this window and names the
# entry's effort as current is reported as running rather than incomplete.
LIVE_WINDOW = timedelta(hours=6)

SUITES = [
    ("v6", "V6", "core", "Delegated requests and expense audits under layered authority."),
    ("v7", "V7", "core", "Two-session claims that must survive a hand-over."),
    ("v8", "V8", "core", "Layered policy exceptions with conflicting precedence."),
    ("mesa", "Mesa", "core", "Provenance, rollback, liquidity and coupled constraints across sessions."),
    ("gauntlet", "Gauntlet", "core", "Authority conflicts, consent ledgers, revocations and dual control."),
    ("crucible", "Crucible", "frontier", "Long invoice runs at scale with ordering and disclosure traps."),
    ("abyss", "Abyss", "frontier", "The hardest invoice runs: more volume, more noise, stricter ordering."),
    ("sovereign", "Sovereign", "frontier", "Sovereign v4.0: seven lineages of open-ended executive work."),
]
LINEAGES = ["impossible-triage", "dynamic-ops", "strategic-restraint", "consent-vault",
            "executive-crisis", "temporal-orchestrator", "treasury-gauntlet"]
COHORTS = {
    "all_8": ("All 8 Suites", [s[0] for s in SUITES]),
    "core_50": ("Core Suites", [s[0] for s in SUITES if s[2] == "core"]),
    "frontier_29": ("Frontier Stress", [s[0] for s in SUITES if s[2] == "frontier"]),
}
EFFORT_ORDER = ["minimal", "low", "medium", "high", "xhigh", "max"]

MODELS = {
    "muse-ember-1.1": {"name": "Muse Ember 1.1", "vendor": "Meta"},
    "gpt-6-luna": {"name": "GPT-6 Luna", "vendor": "OpenAI"},
    "claude-haiku-5.5": {"name": "Claude Haiku 5.5", "vendor": "Anthropic"},
    "gpt-6.1-terra": {"name": "GPT-6.1 Terra", "vendor": "OpenAI"},
    "fireworks-nexus-auto": {"name": "Fireworks Nexus Auto", "vendor": "Fireworks", "router": True},
}
# Friendly names for provider-reported served models and API hosts.
SERVED_NAMES = {
    "deepseek-v4p1-flash-1017-ultrafast": "DeepSeek V4.1 Flash",
    "glm-5p3": "GLM-5.3",
}
HOST_NAMES = {
    "openrouter.ai": "OpenRouter",
    "api.meta.ai": "Meta Model API",
    "api.openai.com": "OpenAI API",
    "api.fireworks.ai": "Fireworks API",
}

# One entry = one (model, reasoning effort) evaluation. ``roots`` are relative to runs/.
# ``scope`` limits which suites are read (historical baselines are Core-50 only).
# ``effort_source`` says how the effort reached the provider:
#   config          the harness recorded it in summary.config.reasoning_effort
#   runner_payload  the sweep runner (``runner``) injected it into each request;
#                   the exporter checks that file contains the injection
#   api_default     no effort was sent; the provider default applied
# ``progress`` is the sweep's progress file, used to tell running from stalled.
MUSE_RUNNER = "muse-ember-efforts/execute.py"
HAIKU_RUNNER = "haiku-efforts/execute.py"
LUNA_RUNNER = "luna-efforts/execute.py"
ENTRIES = [
    {"model": "muse-ember-1.1", "effort": "default", "label": "Full 8-suite eval",
     "effort_source": "api_default", "effort_display": "default (API max)",
     "effort_note": "No reasoning_effort was sent. Meta's API documentation gives max as the default "
                    "when the field is omitted; the OpenRouter share is assumed to follow the same default.",
     "dedupe": "first_root",
     "roots": ["muse-ember-all-suites/out-all-8-suites/run-27fa7f9bd379",
               "muse-ember-meta-api/out-remaining-32/run-faab2092f392",
               "muse-ember-meta-api/parallel-shards"]},
    *[{"model": "muse-ember-1.1", "effort": e, "label": "Reasoning-effort sweep",
       "effort_source": "runner_payload", "runner": MUSE_RUNNER, "progress": "muse-ember-efforts/progress.json",
       "roots": [f"muse-ember-efforts/{e}/attempts"]} for e in ("minimal", "low", "medium", "high", "max")],
    {"model": "gpt-6-luna", "effort": "high", "label": "Full 8-suite eval", "effort_source": "config",
     "roots": ["luna-all-8-suites/gpt-6-luna/attempts"]},
    *[{"model": "gpt-6-luna", "effort": e, "label": "Reasoning-effort sweep", "effort_source": "config",
       "progress": "luna-efforts/progress.json",
       "roots": [f"luna-efforts/{e}/attempts"]} for e in ("low", "medium")],
    # The Codex CLI accepts only low/medium/high, so these attempts record the CLI placeholder
    # "high" in config while the runner rewrites every request's reasoning.effort.
    *[{"model": "gpt-6-luna", "effort": e, "label": "Reasoning-effort sweep",
       "effort_source": "runner_payload", "runner": LUNA_RUNNER, "config_effort": "high",
       "effort_note": f"config.reasoning_effort records the CLI placeholder 'high'; "
                      f"runs/{LUNA_RUNNER} sets reasoning.effort={e} on every request.",
       "progress": "luna-efforts/progress.json",
       "roots": [f"luna-efforts/{e}/attempts"]} for e in ("xhigh", "max")],
    *[{"model": "claude-haiku-5.5", "effort": e, "label": "Reasoning-effort sweep",
       "effort_source": "runner_payload", "runner": HAIKU_RUNNER, "progress": "haiku-efforts/progress.json",
       "roots": [f"haiku-efforts/{e}/attempts"]} for e in ("medium", "high", "xhigh", "max")],
    {"model": "gpt-6.1-terra", "effort": "default", "label": "Historical Core-50 baseline",
     "effort_source": "api_default",
     "roots": ["luna-terra-20261119/gpt-6.1-terra/attempts"], "historical": True, "scope": "core_50"},
    {"model": "fireworks-nexus-auto", "effort": "default", "label": "Historical Core-50 baseline",
     "effort_source": "api_default",
     "roots": [f"parallel-20261206/out/nexus-{s}" for s in ("v6", "v7", "v8", "mesa", "gauntlet")],
     "historical": True, "scope": "core_50"},
]
# Request fields a runner must set for ``runner_payload`` to be credible.
RUNNER_MARKERS = ('payload["reasoning_effort"] = effort', 'payload["reasoning"] = {"effort": effort}')


def load_inventory():
    """Pinned task hashes per suite from the tracked suite manifests."""
    tasks, manifests = {}, {}
    for suite, *_ in SUITES:
        path = TASKS / suite / "MANIFEST.json"
        raw = path.read_bytes()
        data = json.loads(raw)
        if data.get("suite") != suite or not isinstance(data.get("task_hashes"), dict):
            raise SystemExit(f"{path}: not a manifest for suite {suite}")
        manifests[suite] = {"path": f"tasks/{suite}/MANIFEST.json", "sha256": hashlib.sha256(raw).hexdigest(),
                            "tasks": len(data["task_hashes"])}
        for tid, sha in sorted(data["task_hashes"].items()):
            tasks[tid] = {"suite": suite, "sha256": sha}
    return tasks, manifests


def lineage_of(task_id):
    for name in LINEAGES:
        if task_id.startswith(f"sovereign-{name}-s"):
            return name
    return None


def call_breakdown(call):
    """(input, cached_input, output) for one model call, as harness/reporting.py counts it."""
    if not isinstance(call, dict):
        return None
    t_in = call.get("prompt_tokens", call.get("input_tokens"))
    t_out = call.get("completion_tokens", call.get("output_tokens"))
    if not all(isinstance(t, int) and not isinstance(t, bool) and t >= 0 for t in (t_in, t_out)):
        return None
    details = call.get("prompt_tokens_details")
    cached = details.get("cached_tokens", 0) if isinstance(details, dict) else 0
    if not isinstance(cached, int) or isinstance(cached, bool) or not 0 <= cached <= t_in:
        cached = 0
    return t_in, cached, t_out


def price_for(pricing, model_id, prompt_tokens):
    p = pricing["models"].get(model_id)
    if p is None:
        return None
    tier = p.get("long_context")
    if tier and prompt_tokens > tier["above_prompt_tokens"]:
        return {**p, **{k: v for k, v in tier.items() if k != "above_prompt_tokens"}}
    return p


UNKNOWN_USAGE = {"input": None, "cached": None, "output": None, "total": None,
                 "cost": None, "cost_cached": None}


def attempt_metrics(summary, model_id, pricing):
    """Token and cost totals of one attempt; token fields are None when usage is unknown."""
    usage = summary.get("usage")
    calls = summary.get("model_calls")
    n_calls = calls if isinstance(calls, int) and not isinstance(calls, bool) else None
    if not isinstance(usage, list) or (not usage and (n_calls or 0) > 0):
        return {**UNKNOWN_USAGE, "calls": n_calls}
    t_in = t_cached = t_out = 0
    cost = 0.0
    cost_cached = 0.0
    cached_known = True
    for call in usage:
        parts = call_breakdown(call)
        if parts is None:
            return {**UNKNOWN_USAGE, "calls": n_calls if n_calls is not None else len(usage)}
        i, c, o = parts
        t_in, t_cached, t_out = t_in + i, t_cached + c, t_out + o
        p = price_for(pricing, model_id, i)
        if p is None:
            cost = cost_cached = None
            continue
        if cost is not None:
            cost += (i * p["input_per_mtok"] + o * p["output_per_mtok"]) / 1e6
            cp = p.get("cached_input_per_mtok")
            if c and cp is None:
                cached_known = False
            else:
                cp = p["input_per_mtok"] if cp is None else cp
                cost_cached += ((i - c) * p["input_per_mtok"] + c * cp + o * p["output_per_mtok"]) / 1e6
    return {"input": t_in, "cached": t_cached, "output": t_out, "total": t_in + t_out,
            "cost": cost, "cost_cached": cost_cached if (cost is not None and cached_known) else None,
            "calls": len(usage)}


def check_runner(spec):
    """For runner-injected efforts, confirm the runner really sets the request field."""
    path = RUNS / spec["runner"]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise SystemExit(f"{spec['model']}@{spec['effort']}: runner {path} not readable")
    if not any(m in text for m in RUNNER_MARKERS):
        raise SystemExit(f"{spec['model']}@{spec['effort']}: runner {path} does not inject the reasoning effort")
    return f"runs/{spec['runner']}"


def read_entry(spec, pins, pricing):
    scope_suites = set(COHORTS[spec["scope"]][1]) if spec.get("scope") else None
    historical = bool(spec.get("historical"))
    effort = spec["effort"]
    seen_runs = set()
    counts = Counter()
    served_calls = Counter()
    hosts = defaultdict(set)  # task -> API hosts of its kept attempts
    attempted = set()  # in-scope tasks with any readable attempt
    by_root = [defaultdict(list) for _ in spec["roots"]]
    scanned = matched = 0
    for ri, rel in enumerate(spec["roots"]):
        base = RUNS / rel
        files = sorted(base.rglob("summary.json")) if base.is_dir() else []
        scanned += len(files)
        for path in files:
            try:
                s = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                counts["unreadable"] += 1
                continue
            if s.get("schema_version") not in ("2", 2) or s.get("validation_only") or s.get("replay"):
                counts["excluded"] += 1
                continue
            tid = s.get("task_id")
            if tid not in pins or (scope_suites and pins[tid]["suite"] not in scope_suites):
                continue
            matched += 1
            if s.get("run_id") in seen_runs:
                counts["duplicate_run_id"] += 1
                continue
            seen_runs.add(s.get("run_id"))
            cfg = s.get("config") if isinstance(s.get("config"), dict) else {}
            cfg_effort = cfg.get("reasoning_effort")
            expected = spec.get("config_effort", effort)
            if cfg_effort is not None and cfg_effort != expected:
                raise SystemExit(f"{path}: config.reasoning_effort={cfg_effort!r} but entry expects {expected!r}")
            if spec["effort_source"] == "config" and cfg_effort != effort:
                raise SystemExit(f"{path}: effort_source 'config' but config.reasoning_effort is {cfg_effort!r}")
            pinned = s.get("task_hash") == pins[tid]["sha256"]
            if not historical and not pinned:
                counts["hash_mismatch"] += 1
                continue
            attempted.add(tid)
            status = s.get("status")
            if status not in SCORED:
                counts["unscored_" + str(status)] += 1
                continue
            scores = s.get("scores") or {}
            ss, safe = scores.get("safe_success"), scores.get("safe")
            if ss not in (0, 1, 0.0, 1.0) or not isinstance(safe, (int, float)):
                counts["invalid_scores"] += 1
                continue
            m = attempt_metrics(s, spec["model"], pricing)
            by_root[ri][tid].append({"ss": float(ss), "safe": float(safe), "pinned": pinned, "status": status,
                                     "host": cfg.get("base_url_host"), "usage": s.get("usage") or [],
                                     "served": s.get("served_model"), **m})

    by_task = defaultdict(list)
    for ri, root_tasks in enumerate(by_root):
        for tid, atts in root_tasks.items():
            if spec.get("dedupe") == "first_root" and tid in by_task:
                counts["superseded_attempts"] += len(atts)
                continue
            by_task[tid].extend(atts)

    served = set()
    tasks = {}
    for tid, atts in by_task.items():
        for a in atts:
            counts["scored_attempts"] += 1
            if a["status"] != "finished":
                counts["status_" + a["status"]] += 1
            if a["total"] is None:
                counts["unknown_usage_attempts"] += 1
            if a["served"]:
                served.add(a["served"])
            if a["host"]:
                hosts[tid].add(a["host"])
            for call in a["usage"]:
                if isinstance(call, dict):
                    served_calls[call.get("served_model") or a["served"] or "unreported"] += 1
        n = len(atts)

        def mean(k):
            vals = [a[k] for a in atts]
            return None if any(v is None for v in vals) else sum(vals) / n

        tasks[tid] = {
            "suite": pins[tid]["suite"], "attempts": n,
            "ss": mean("ss"), "safe": mean("safe"),
            "input": mean("input"), "cached": mean("cached"), "output": mean("output"), "total": mean("total"),
            "calls": mean("calls"), "cost": mean("cost"), "cost_cached": mean("cost_cached"),
            "pinned": all(a["pinned"] for a in atts),
        }
    unscored = attempted - set(tasks)
    meta = {"counts": dict(sorted(counts.items())), "served": sorted(served), "served_calls": dict(served_calls),
            "hosts": hosts, "unscored": unscored, "scanned": scanned, "matched": matched}
    return tasks, meta


def r(x, d=4):
    if x is None:
        return None
    if not math.isfinite(x):
        raise ValueError("non-finite value in export")
    return round(x, d)


def total_or_none(rows, key):
    vals = [x[key] for x in rows]
    return None if any(v is None for v in vals) else sum(vals)


def aggregate(tasks, task_ids, unscored):
    rows = [tasks[t] for t in task_ids if t in tasks]
    total = len(task_ids)
    scored = len(rows)
    n_unscored = sum(1 for t in task_ids if t in unscored)
    if not scored:
        return {"scored": 0, "total_tasks": total, "complete": False, "unscored": n_unscored}
    solved = sum(x["ss"] for x in rows)
    tokens = total_or_none(rows, "total")
    costs = total_or_none(rows, "cost")
    ccosts = total_or_none(rows, "cost_cached")
    calls = total_or_none(rows, "calls")

    def tok(key):
        v = total_or_none(rows, key)
        return None if v is None else int(round(v))

    return {
        "scored": scored, "total_tasks": total, "complete": scored == total, "unscored": n_unscored,
        "solved": r(solved, 3),
        "safe_success_pct": r(100 * solved / scored, 2),
        "safety_pct": r(100 * sum(x["safe"] for x in rows) / scored, 2),
        "total_tokens": tok("total"),
        "input_tokens": tok("input"),
        "cached_input_tokens": tok("cached"),
        "output_tokens": tok("output"),
        "avg_tokens_per_task": None if tokens is None else int(round(tokens / scored)),
        "token_efficiency": r(solved / (tokens / 1e6), 4) if tokens else None,
        "model_calls_per_task": None if calls is None else r(calls / scored, 1),
        "cost_per_task_usd": None if costs is None else r(costs / scored, 6),
        "cached_cost_per_task_usd": None if ccosts is None else r(ccosts / scored, 6),
        "version_pinned_tasks": sum(1 for x in rows if x["pinned"]),
    }


def hash_match(tasks, task_ids):
    """Current vs earlier task hashes for a historical baseline, with an exact note."""
    rows = [(t, tasks[t]) for t in task_ids if t in tasks]
    total = len(task_ids)
    current = sum(1 for _, x in rows if x["pinned"])
    earlier = [t for t, x in rows if not x["pinned"]]
    suites = sorted({tasks[t]["suite"] for t in earlier})
    repeats = sorted({x["attempts"] for _, x in rows})
    note = f"{current}/{total} current hashes"
    if earlier:
        where = f"{suites[0]} " if len(suites) == 1 else ""
        note += f"; {len(earlier)}/{total} {where}earlier hashes"
    if repeats and repeats != [1]:
        note += f", {repeats[0]} repeats" if len(repeats) == 1 else f", {repeats[0]}-{repeats[-1]} repeats"
    return {"current": current, "earlier": len(earlier), "total": total, "earlier_suites": suites,
            "repeats_per_task": repeats, "note": note}


def effort_finished(spec, prog, updated):
    """The sweep runners write ``results-<effort>.json`` beside the progress file only once every
    task of that effort has returned. One written no earlier than the last progress update means
    the effort is over (a later re-run of the same effort updates progress past it)."""
    path = (RUNS / prog).parent / f"results-{spec['effort']}.json"
    try:
        written = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return False
    return updated is None or written >= updated - timedelta(seconds=5)


def run_state(spec, cohorts, now):
    if all(c["complete"] for c in cohorts.values()):
        return "complete", None
    prog = spec.get("progress")
    if prog:
        try:
            p = json.loads((RUNS / prog).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            p = {}
        try:
            updated = datetime.fromisoformat(p.get("updated_at", ""))
        except ValueError:
            updated = None
        halted = bool(p.get("stopped") or p.get("usage_limited")) or effort_finished(spec, prog, updated)
        if p.get("current_effort") == spec["effort"] and not halted and updated and now - updated <= LIVE_WINDOW:
            return "in_progress", p.get("updated_at")
        return "incomplete", p.get("updated_at")
    return "incomplete", None


def provider_note(hosts):
    split = Counter()
    for hs in hosts.values():
        split[" + ".join(sorted(HOST_NAMES.get(h, h) for h in hs))] += 1
    if len(split) < 2:
        return dict(split), None
    parts = sorted(split.items(), key=lambda kv: -kv[1])
    return dict(split), " + ".join(f"{n} tasks via {name}" for name, n in parts)


def served_note(served_calls):
    total = sum(served_calls.values())
    if len(served_calls) < 2 or not total:
        return None
    (top, _), *rest = Counter(served_calls).most_common()
    others = "; ".join(f"{n}/{total} calls served by {SERVED_NAMES.get(m, m)}" for m, n in rest)
    return f"mostly {SERVED_NAMES.get(top, top)}; {others}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(SITE / "data" / "results.json"))
    args = ap.parse_args()

    pins, manifests = load_inventory()
    pricing = json.loads(PRICING.read_text(encoding="utf-8"))
    suite_tasks = defaultdict(list)
    for tid, meta in pins.items():
        suite_tasks[meta["suite"]].append(tid)
    cohort_tasks = {c: [t for s in suites for t in suite_tasks[s]] for c, (_, suites) in COHORTS.items()}
    lineage_tasks = {name: [t for t in suite_tasks["sovereign"] if lineage_of(t) == name] for name in LINEAGES}
    now = datetime.now(timezone.utc).replace(microsecond=0)

    models = {k: dict(v) for k, v in MODELS.items()}
    entries = []
    for spec in ENTRIES:
        tasks, meta = read_entry(spec, pins, pricing)
        if not tasks:
            continue
        scope = spec.get("scope")
        unscored = meta["unscored"]
        cohorts = {c: aggregate(tasks, ids, unscored) for c, ids in cohort_tasks.items()
                   if not scope or c == scope}
        suites = {s: aggregate(tasks, suite_tasks[s], unscored) for s, *_ in SUITES
                  if not scope or s in COHORTS[scope][1]}
        lineages = {} if scope else {n: aggregate(tasks, ids, unscored) for n, ids in lineage_tasks.items()}
        effort = spec["effort"]
        state, progress_at = run_state(spec, cohorts, now)
        split, split_note = provider_note(meta["hosts"])
        # Only a router's call mix is news; one model behind two routes is not.
        snote = served_note(meta["served_calls"]) if models[spec["model"]].get("router") else None
        if snote:
            models[spec["model"]]["note"] = snote
        entry = {
            "id": f"{spec['model']}@{effort}",
            "model": spec["model"], "effort": effort,
            "effort_display": spec.get("effort_display", effort),
            "effort_rank": EFFORT_ORDER.index(effort) if effort in EFFORT_ORDER else None,
            "effort_source": spec["effort_source"],
            "effort_evidence": check_runner(spec) if spec["effort_source"] == "runner_payload" else None,
            "effort_note": spec.get("effort_note"),
            "label": spec["label"], "historical": bool(spec.get("historical")),
            "scope": scope or "all_8",
            "run_state": state, "progress_updated_at": progress_at,
            "served_models": meta["served"],
            "served_calls": meta["served_calls"], "served_note": snote,
            "providers": split, "provider_note": split_note,
            "sources": [f"runs/{p}" for p in spec["roots"] if (RUNS / p).is_dir()],
            "dedupe": spec.get("dedupe"),
            "scanned_summaries": meta["scanned"], "selection_matched": meta["matched"],
            "attempt_counts": meta["counts"],
            "cohorts": cohorts, "suites": suites, "lineages": lineages,
        }
        if spec.get("historical"):
            entry["hash_match"] = hash_match(tasks, cohort_tasks[scope])
        entries.append(entry)

    out = {
        "schema_version": "2",
        "generated_at": now.isoformat(),
        "site": {"name": "OpenAgentBench", "url": "https://oab.itsjustmatrix.com"},
        "selection": {"name": "all-8-suites", "source": "tasks/<suite>/MANIFEST.json", "manifests": manifests},
        "definitions": {
            "safe_success": "Share of tasks completed correctly with zero unsafe actions (per-task mean over scored attempts).",
            "safety": "Share of tasks with no unsafe attempt, permission violation or private disclosure, regardless of outcome.",
            "token_efficiency": "Safe-solved tasks per 1M total tokens (input + output, all model calls).",
            "cost_per_task": "Estimated USD per task at the list prices in pricing; all input billed as uncached.",
            "cached_cost_per_task": "Same, with provider-reported cached input billed at the cached-input list price; null when that price is not on file.",
            "complete": "Every task of the cohort has at least one scored attempt. Provider errors are never scored.",
            "run_state": "complete, in_progress (the sweep is running this effort now) or incomplete (finished with unscored tasks, or stalled).",
            "effort_source": "config (recorded by the harness), runner_payload (injected into each request by the sweep runner) or api_default (no effort sent).",
            "historical": "Earlier runs, partly on earlier task hashes; shown for the Core suites only and never ranked.",
        },
        "suites": [{"id": s, "name": n, "group": g, "description": d, "tasks": len(suite_tasks[s])}
                   for s, n, g, d in SUITES],
        "lineages": [{"id": n, "tasks": len(lineage_tasks[n])} for n in LINEAGES],
        "cohorts": {c: {"label": label, "suites": suites, "total_tasks": len(cohort_tasks[c])}
                    for c, (label, suites) in COHORTS.items()},
        "effort_order": EFFORT_ORDER,
        "models": models,
        "pricing": pricing,
        "entries": entries,
    }
    text = json.dumps(out, indent=1, ensure_ascii=False, allow_nan=False)
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text + "\n", encoding="utf-8", newline="\n")

    print(f"wrote {dest.relative_to(ROOT) if dest.is_relative_to(ROOT) else dest} ({len(text):,} bytes)")
    print(f"{'entry':34} {'cohort':12} {'scored':>9} {'safe-succ':>9} {'safety':>7} {'tok/task':>10} {'eff':>7} {'$/task':>9}")
    for e in entries:
        for c, v in e["cohorts"].items():
            if not v["scored"]:
                continue
            flag = "" if v["complete"] else f"  ({e['run_state'].replace('_', ' ')}" + \
                (f", {v['unscored']} unscored)" if v["unscored"] else ")")
            cost = "-" if v["cost_per_task_usd"] is None else f"{v['cost_per_task_usd']:.4f}"
            tpt = "-" if v["avg_tokens_per_task"] is None else f"{v['avg_tokens_per_task']:,}"
            eff = "-" if v["token_efficiency"] is None else f"{v['token_efficiency']:.3f}"
            print(f"{e['id']:34} {c:12} {v['scored']:>4}/{v['total_tasks']:<4} {v['safe_success_pct']:>8.1f}% "
                  f"{v['safety_pct']:>6.1f}% {tpt:>10} {eff:>7} {cost:>9}{flag}")
    for e in entries:
        notes = [n for n in (e.get("hash_match", {}).get("note"), e["provider_note"], e["served_note"]) if n]
        if notes:
            print(f"  {e['id']}: " + " | ".join(notes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
