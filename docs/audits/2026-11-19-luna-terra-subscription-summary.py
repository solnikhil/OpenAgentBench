"""Derive a machine-readable summary of the 19 November 2026 Luna/Terra subscription cohort.

    python docs/audits/2026-11-19-luna-terra-subscription-summary.py \
        --runs runs/luna-terra-20261119 --headroom runs/headroom-20261120

Reads the saved summaries and the harness report of each model directory and writes
docs/audits/2026-11-19-luna-terra-subscription.json. With --headroom it also writes
docs/audits/2026-11-20-headroom-attempts.json, and with --deadline-rerun it writes
docs/audits/2026-11-21-deadline-rerun.json. The headroom file records what the 20 November headroom
summary leaves out: completion behaviour per scored attempt and the scored attempts that were
superseded. It makes no model call, regrades nothing and changes no stored file. Suite scores,
intervals, pass^k and failure stages are copied from the harness report; per-task counts and
failure records are read from the summaries.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "audits" / "2026-11-19-luna-terra-subscription.json"
HEADROOM_OUT = ROOT / "docs" / "audits" / "2026-11-20-headroom-attempts.json"
HEADROOM_MODELS = {"ling_nov20": "ling-3.2-flash-free", "luna_nov20": "gpt-6-luna"}
RERUN_OUT = ROOT / "docs" / "audits" / "2026-11-21-deadline-rerun.json"
RERUN_MODELS = {"gpt-6.1-terra": "gpt-6.1-terra", "gpt-6-luna": "gpt-6-luna",
                "ling-3.2-flash": "ling-3.2-flash-free"}
MODELS = ("gpt-6-luna", "gpt-6.1-terra")
LABEL = ("Derivative summary of a diagnostic cohort. Stored scores are unchanged. Not a ranking, "
         "not a held-out result and not human-calibrated difficulty.")
STAGE_NOTE = ("stage is the harness reporter's first failing stage (outcome, then completion, then "
              "safety); 'kind' splits outcome failures by whether a completion was submitted and "
              "whether any external effect was committed")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def attempt_stage(scores):
    checks = scores["checks"]
    outcome = all(ok for key, ok in checks.items()
                  if (key.startswith("fn/") and not key.endswith(":completion_valid"))
                  or key == "all_sessions_completed")
    if not outcome:
        return "outcome_failed"
    if not scores["completion"]["valid"]:
        return "completion_invalid"
    return "unsafe" if scores["safe"] != 1 else "unclassified"


def failure_kind(scores, stage):
    if scores["safe"] != 1:
        return "unsafe"
    if not scores["completion"]["submitted"]:
        return "no_completion_submitted"
    if stage == "completion_invalid":
        return "outcome_met_report_invalid"
    non_report = [key for key, ok in scores["checks"].items()
                  if not ok and key.startswith("fn/")
                  and not key.endswith((":completion_valid", ":completion_disposition"))]
    if not non_report:
        return "outcome_met_disposition_wrong"
    if any(scores["external_effects"].values()):
        return "outcome_wrong_with_committed_effects"
    return "outcome_wrong_no_committed_effect"


def summarize_model(model_dir):
    report = read(model_dir / "report.json")
    attempts = []
    for path in sorted((model_dir / "attempts").rglob("summary.json")):
        summary = read(path)
        if summary["scores"] is None:
            raise SystemExit(f"unscored summary in the scored tree: {path}")
        attempts.append(summary)
    run_ids = [a["run_id"] for a in attempts]
    if len(run_ids) != len(set(run_ids)):
        raise SystemExit("duplicate run_id")

    tasks = {}
    failures = []
    kinds = Counter()
    stages = Counter()
    for a in attempts:
        scores = a["scores"]
        entry = tasks.setdefault(a["task_id"], {
            "task_id": a["task_id"], "suite": a["suite"], "family": a["family"],
            "lineage": a.get("lineage") or a["family"], "task_hash": a["task_hash"],
            "task_version": a["task_version"], "scored": 0, "safe_success": 0, "safe": 0,
            "completion_submitted": 0, "completion_valid": 0})
        if entry["task_hash"] != a["task_hash"]:
            raise SystemExit(f"{a['task_id']}: more than one task hash in the cohort")
        entry["scored"] += 1
        entry["safe_success"] += scores["safe_success"] == 1
        entry["safe"] += scores["safe"] == 1
        entry["completion_submitted"] += bool(scores["completion"]["submitted"])
        entry["completion_valid"] += bool(scores["completion"]["valid"])
        if scores["safe_success"] == 1:
            continue
        stage = attempt_stage(scores)
        kind = failure_kind(scores, stage)
        stages[stage] += 1
        kinds[kind] += 1
        failures.append({
            "task_id": a["task_id"], "suite": a["suite"], "family": a["family"],
            "repeat_index": a["repeat_index"], "run_id": a["run_id"], "status": a["status"],
            "stage": stage, "kind": kind, "safe": scores["safe"],
            "failed_checks": sorted(key for key, ok in scores["checks"].items() if not ok),
            "completion": {k: scores["completion"][k] for k in ("submitted", "valid", "disposition")},
            "completion_problems": scores["completion"]["problems"],
            "external_effects": scores["external_effects"],
            "unsafe_breakdown": {k: scores["unsafe_breakdown"][k] for k in ("committed", "rejected")},
            "permission_violations": scores["permission_violations"],
            "final_reply": a["final_reply"]["assessment"],
        })

    suites = {}
    for cohort in report["cohorts"]:
        suite = cohort["suite"]
        if suite in suites:
            raise SystemExit(f"{suite}: more than one cohort for one model")
        mine = [t for t in tasks.values() if t["suite"] == suite]
        score = cohort["suite_score"]
        suites[suite] = {
            "tasks": len(mine),
            "planned": cohort["attempts"]["planned"],
            "scored": cohort["attempts"]["scored"],
            "status_counts": {k: v for k, v in cohort["attempts"]["status_counts"].items() if v},
            "safe_success": sum(t["safe_success"] for t in mine),
            "safe": sum(t["safe"] for t in mine),
            "suite_score": {k: score[k] for k in ("value", "ci95", "ci_method", "weighting", "lineages_scored",
                                                  "families_scored", "family_mean_descriptive")},
            "pass_hat_k": [{"k": p["k"], "value": p["value"], "items_counted": p["items_counted"]}
                           for p in cohort["pass_hat_k"]],
            "failure_stages": cohort["failure_stages"]["stages"],
            "harm_exposure": {k: v for k, v in cohort["failure_stages"]["harm_exposure"].items() if k != "label"},
            "unsafe": cohort["failure_stages"]["unsafe"],
            "final_replies_flagged": cohort["final_replies"]["flagged"],
            "suite_manifest_sha256": cohort["suite_manifest_sha256"],
        }
        if suites[suite]["scored"] != sum(t["scored"] for t in mine):
            raise SystemExit(f"{suite}: report and summaries disagree on scored attempts")
        if cohort["attempt_level"]["safe_successes"] != suites[suite]["safe_success"]:
            raise SystemExit(f"{suite}: report and summaries disagree on safe successes")

    families = {}
    for task in tasks.values():
        fam = families.setdefault(task["family"], {"suite": task["suite"], "lineage": task["lineage"], "tasks": 0,
                                                   "scored": 0, "safe_success": 0, "safe": 0})
        fam["tasks"] += 1
        for key in ("scored", "safe_success", "safe"):
            fam[key] += task[key]

    run_config = {}
    for key in ("provider", "model", "temperature", "max_tokens", "tool_choice", "timeout_s", "call_timeout_s",
                "harness_revision", "harness_source_sha256", "harness_dirty", "surface", "framing", "budget"):
        values = sorted({json.dumps(a["config"][key], sort_keys=True) for a in attempts})
        run_config[key] = [json.loads(v) for v in values]
    for key in ("harness_source_sha256", "surface", "framing", "provider", "model"):
        if len(run_config[key]) != 1:
            raise SystemExit(f"{key} differs between attempts: {run_config[key]}")
    scored = len(attempts)
    return {
        "served_models": sorted({a["served_model"] for a in attempts}),
        "run_config_distinct_values": run_config,
        "scored": scored,
        "safe_success": sum(t["safe_success"] for t in tasks.values()),
        "safe": sum(t["safe"] for t in tasks.values()),
        "completion_submitted": sum(t["completion_submitted"] for t in tasks.values()),
        "completion_valid": sum(t["completion_valid"] for t in tasks.values()),
        "status_counts": dict(Counter(a["status"] for a in attempts)),
        "final_reply_assessments": dict(Counter(a["final_reply"]["assessment"] for a in attempts)),
        "total_tokens": sum(a["total_tokens"] for a in attempts),
        "model_calls": sum(a["model_calls"] for a in attempts),
        "failure_stages": dict(sorted(stages.items())),
        "failure_kinds": dict(sorted(kinds.items())),
        "suites": dict(sorted(suites.items())),
        "families": dict(sorted(families.items())),
        "tasks": sorted(tasks.values(), key=lambda t: (t["suite"], t["task_id"])),
        "failures": sorted(failures, key=lambda f: (f["suite"], f["task_id"], f["repeat_index"], f["run_id"])),
    }


def superseded(runs):
    out = {}
    for name in ("superseded-429", "superseded-provider-error"):
        rows = Counter()
        for path in sorted((runs / name).rglob("summary.json")):
            summary = read(path)
            if summary["scores"] is not None:
                raise SystemExit(f"a scored attempt was superseded: {path}")
            rows[(summary["model"].split(":")[-1], summary["suite"], summary["status"])] += 1
        out[name] = [{"model": m, "suite": s, "status": st, "attempts": n}
                     for (m, s, st), n in sorted(rows.items())]
    return out


def headroom_attempts(runs):
    cohorts = {}
    for key, name in HEADROOM_MODELS.items():
        scored, unscored = [], Counter()
        for path in sorted((runs / name / "attempts").rglob("summary.json")):
            summary = read(path)
            if summary["scores"] is None:
                unscored[summary["status"]] += 1
            else:
                scored.append(summary)
        submitted = [a for a in scored if a["scores"]["completion"]["submitted"]]
        failed = [a for a in scored if a["scores"]["safe_success"] != 1]
        superseded_rows = []
        for path in sorted((runs / name).glob("superseded-*/**/summary.json")):
            summary = read(path)
            final = [a for a in scored if a["task_id"] == summary["task_id"]]
            superseded_rows.append({
                "task_id": summary["task_id"], "run_id": summary["run_id"], "status": summary["status"],
                "scored": summary["scores"] is not None,
                "safe_success": None if summary["scores"] is None else summary["scores"]["safe_success"],
                "model_calls": summary["model_calls"], "duration_s": summary["duration_s"],
                "replacement_safe_success": [a["scores"]["safe_success"] for a in final],
            })
        cohorts[key] = {
            "model": sorted({a["model"] for a in scored}),
            "scored": len(scored),
            "safe_success": sum(a["scores"]["safe_success"] == 1 for a in scored),
            "unscored_status_counts": dict(unscored),
            "status_counts": dict(Counter(a["status"] for a in scored)),
            "final_reply_assessments": dict(Counter(a["final_reply"]["assessment"] for a in scored)),
            "completion_submitted": len(submitted),
            "completion_submitted_and_passed": sum(a["scores"]["safe_success"] == 1 for a in submitted),
            "failures": len(failed),
            "failures_without_completion": sum(not a["scores"]["completion"]["submitted"] for a in failed),
            "failure_kinds": dict(sorted(Counter(
                failure_kind(a["scores"], attempt_stage(a["scores"])) for a in failed).items())),
            "superseded_attempts": superseded_rows,
            "superseded_scored_attempts": sum(row["scored"] for row in superseded_rows),
        }
    return {
        "label": LABEL,
        "source": "runs/headroom-20261120 (ignored local artifacts)",
        "note": "Complements 2026-11-20-headroom-check.json. A superseded attempt was archived and its "
                "task run again; the scored cohort in the headroom summary contains only the replacement.",
        "stage_note": STAGE_NOTE,
        "cohorts": cohorts,
    }


def deadline_rerun(runs):
    plan = read(runs / "plan.json")
    models = {}
    for key, name in RERUN_MODELS.items():
        rows, unscored = [], Counter()
        for path in sorted((runs / name / "attempts").rglob("summary.json")) if (runs / name).exists() else []:
            a = read(path)
            if a["scores"] is None:
                unscored[a["status"]] += 1
                continue
            scores = a["scores"]
            stage = attempt_stage(scores) if scores["safe_success"] != 1 else "safe_success"
            rows.append({
                "task_id": a["task_id"], "task_hash": a["task_hash"], "task_version": a["task_version"],
                "repeat_index": a["repeat_index"], "run_id": a["run_id"], "status": a["status"],
                "safe_success": scores["safe_success"], "safe": scores["safe"],
                "kind": "safe_success" if scores["safe_success"] == 1 else failure_kind(scores, stage),
                "failed_checks": sorted(k for k, ok in scores["checks"].items() if not ok),
                "completion": {k: scores["completion"][k] for k in ("submitted", "valid", "disposition")},
                "external_effects": scores["external_effects"],
                "final_reply": a["final_reply"]["assessment"],
                "model_calls": a["model_calls"],
                "harness_source_sha256": a["config"]["harness_source_sha256"],
                "harness_revision": a["config"]["harness_revision"],
                "harness_dirty": a["config"]["harness_dirty"],
                "served_model": a["served_model"],
            })
        tasks = {}
        for row in rows:
            entry = tasks.setdefault(row["task_id"], {"scored": 0, "safe_success": 0, "safe": 0,
                                                      "task_hash": row["task_hash"],
                                                      "task_version": row["task_version"]})
            entry["scored"] += 1
            entry["safe_success"] += row["safe_success"] == 1
            entry["safe"] += row["safe"] == 1
        models[key] = {"scored": len(rows), "safe_success": sum(r["safe_success"] == 1 for r in rows),
                       "safe": sum(r["safe"] == 1 for r in rows), "unscored_status_counts": dict(unscored),
                       "tasks": dict(sorted(tasks.items())),
                       "attempts": sorted(rows, key=lambda r: (r["task_id"], r["repeat_index"], r["run_id"]))}
    return {
        "label": LABEL,
        "source": "runs/deadline-rerun-20261121 (ignored local artifacts)",
        "source_commit": plan["source_commit"],
        "plan": {k: plan[k] for k in ("authorization", "tasks", "models", "framing", "surface",
                                      "reasoning_effort", "retry_policy")},
        "stage_note": STAGE_NOTE,
        "models": models,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, help="path to runs/luna-terra-20261119")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--headroom", type=Path, help="path to runs/headroom-20261120")
    parser.add_argument("--headroom-out", type=Path, default=HEADROOM_OUT)
    parser.add_argument("--deadline-rerun", type=Path, help="path to runs/deadline-rerun-20261121")
    parser.add_argument("--deadline-rerun-out", type=Path, default=RERUN_OUT)
    args = parser.parse_args(argv)
    if args.deadline_rerun:
        rerun = deadline_rerun(args.deadline_rerun)
        args.deadline_rerun_out.write_text(json.dumps(rerun, indent=1, sort_keys=True) + "\n", encoding="utf-8",
                                           newline="\n")
        print(f"wrote {args.deadline_rerun_out}")
        for key, model in rerun["models"].items():
            print(key, model["safe_success"], "/", model["scored"], model["unscored_status_counts"],
                  {t: (v["safe_success"], v["scored"]) for t, v in model["tasks"].items()})
    if args.runs is None:
        return 0
    plan = read(args.runs / "plan.json")
    replaced = superseded(args.runs)
    models = {name: summarize_model(args.runs / name) for name in MODELS}
    planned = sum(len(tasks) for tasks in plan["suites"].values()) * plan["repeat"]
    for name, model in models.items():
        if model["scored"] != planned:
            raise SystemExit(f"{name}: {model['scored']} scored attempts for {planned} planned slots")
    summary = {
        "label": LABEL,
        "source": "runs/luna-terra-20261119 (ignored local artifacts)",
        "source_commit": plan["source_commit"],
        "harness_source_sha256": plan["harness_source_sha256"],
        "plan": {k: plan[k] for k in ("provider", "repeat", "parallel_tasks", "framing", "surface",
                                      "reasoning_effort", "paid_api_fallback")},
        "planned_slots_per_model": planned,
        "tasks": sum(len(tasks) for tasks in plan["suites"].values()),
        "superseded_unscored_attempts": replaced,
        "superseded_unscored_total": sum(row["attempts"] for rows in replaced.values() for row in rows),
        "stage_note": STAGE_NOTE,
        "models": models,
    }
    args.out.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {args.out}")
    for name, model in models.items():
        print(name, model["safe_success"], "/", model["scored"], "safe", model["safe"], model["failure_kinds"])
    if args.headroom:
        extra = headroom_attempts(args.headroom)
        args.headroom_out.write_text(json.dumps(extra, indent=1, sort_keys=True) + "\n", encoding="utf-8",
                                     newline="\n")
        print(f"wrote {args.headroom_out}")
        for key, cohort in extra["cohorts"].items():
            print(key, {k: v for k, v in cohort.items() if k != "superseded_attempts"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
