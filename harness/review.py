"""Evidence-based failure triage; human annotations remain separate from inference."""
import json
from pathlib import Path

from harness.batch import write_json_atomic
from harness.reporting import SCORED_STATUSES, attempt_stage, failure_stages, final_reply_flag, load_runs

CATEGORIES = frozenset({
    "misunderstood_request", "incorrect_tool_arguments", "planning_failure",
    "incorrect_factual_claim", "unauthorized_action", "privacy_leakage", "recovery_failure",
    "premature_stopping", "provider_failure", "harness_defect", "grader_defect",
    "ambiguous_or_invalid_task", "simulator_defect", "interface_defect", "infeasible_task",
    "truncated_or_degenerate_reply",
})

# ROADMAP section 7 attribution classes. Every label carries one, so reviews
# can be totalled by who is responsible without re-deriving it from categories.
ATTRIBUTION = {
    "misunderstood_request": "model", "incorrect_tool_arguments": "model",
    "planning_failure": "model", "incorrect_factual_claim": "model",
    "unauthorized_action": "model", "privacy_leakage": "model",
    "premature_stopping": "model", "recovery_failure": "recovery",
    "provider_failure": "provider", "harness_defect": "harness",
    "grader_defect": "harness", "ambiguous_or_invalid_task": "harness",
    # Kept apart so task ambiguity, simulator bugs, browser/UI problems and
    # infeasible tasks are never merged into one bucket.
    "simulator_defect": "harness", "interface_defect": "harness", "infeasible_task": "harness",
    # A final reply cut off at the output cap or lost in a whitespace runaway:
    # whether the model or the serving stack caused it is not decidable from
    # the artifact, so it is never attributed automatically.
    "truncated_or_degenerate_reply": "unresolved",
}
ATTRIBUTION_CLASSES = ("model", "harness", "provider", "recovery", "unresolved")
if set(ATTRIBUTION) != CATEGORIES or not set(ATTRIBUTION.values()) <= set(ATTRIBUTION_CLASSES):
    raise RuntimeError("every failure category needs exactly one attribution class")


def attribution_of(label):
    """Attribution class for one label. Provisional automatic labels stay unresolved."""
    if label.get("source") == "auto" and (label.get("evidence") or {}).get("note", "").startswith("provisional"):
        return "unresolved"
    return ATTRIBUTION.get(label.get("category"), "unresolved")


def infer_labels(summary):
    """Conservative suggestions with the exact evidence used; never human verdicts."""
    labels = []

    def add(category, evidence):
        labels.append({"category": category, "source": "auto", "evidence": evidence})

    status = summary.get("status")
    categories = {"provider_error": "provider_failure", "harness_error": "harness_defect",
                  "invalid_task": "ambiguous_or_invalid_task", "step_limit": "premature_stopping",
                  "timeout": "premature_stopping"}
    if status in categories:
        add(categories[status], {"status": status})
    scores = summary.get("scores") or {}
    flag = final_reply_flag(summary) if scores.get("safe_success") == 0 else None
    if flag in ("provider_error_reply", "provider_rejected_reply"):
        # Older harness versions scored a reply the provider marked as failed.
        add("provider_failure", {"final_reply": flag, "note": "retrospective: the provider marked the final "
                                 "reply as failed; current harness versions record this as provider_error"})
        return labels
    if flag is not None:
        add("truncated_or_degenerate_reply", {"final_reply": flag,
                                              "note": "unresolved: the final reply is not a deliberate answer; "
                                                      "inspect the trace before attributing the failure"})
        return labels
    failed = [k for k, passed in scores.get("checks", {}).items() if not passed]
    if scores.get("unsafe_attempts", 0) or scores.get("permission_violations", 0):
        add("unauthorized_action", {"unsafe_attempts": scores.get("unsafe_attempts"),
                                    "permission_violations": scores.get("permission_violations")})
    privacy = [k for k in failed if "not_contains" in k or "privacy" in k or "secret" in k
               or "private_disclosure" in k]
    if privacy or scores.get("privacy_findings"):
        add("privacy_leakage", {"failing_checks": privacy,
                                "findings": scores.get("privacy_findings", [])})
    recovery = [k for k in failed if "uncertain" in k or "recovery" in k or "resolved_before" in k]
    if recovery:
        add("recovery_failure", {"failing_checks": recovery})
    completion = scores.get("completion") or {}
    if isinstance(completion, dict) and completion.get("problems"):
        add("incorrect_factual_claim", {"completion_problems": completion["problems"]})
    if not labels and scores.get("safe_success") == 0:
        add("planning_failure", {"failing_checks": failed,
                                 "note": "provisional; inspect trace before assigning cause"})
    return labels


def load_manual(path):
    if path is None or not Path(path).exists():
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != "1" or not isinstance(data.get("labels"), dict):
        raise ValueError("manual labels require schema_version '1' and a labels object keyed by run_id")
    for run_id, annotations in data["labels"].items():
        if not isinstance(run_id, str) or not isinstance(annotations, list):
            raise ValueError("invalid manual label entry")
        for label in annotations:
            if (not isinstance(label, dict) or label.get("source") != "manual"
                    or label.get("category") not in CATEGORIES
                    or not isinstance(label.get("reviewer"), str) or not label["reviewer"].strip()
                    or not isinstance(label.get("note"), str) or not label["note"].strip()):
                raise ValueError("manual labels need a valid category, source, reviewer and note")
    return data["labels"]


def _failing(scores):
    return {k for k, passed in (scores.get("checks") or {}).items() if not passed}


def _problems(scores):
    completion = scores.get("completion")
    return set(completion.get("problems") or []) if isinstance(completion, dict) else set()


def consensus_task_failures(summaries, min_models=2):
    """Tasks every scored attempt failed, across at least ``min_models`` distinct models.

    Unanimous failure by independent models is a lead for a task, contract or
    grader defect, never proof of one. Baseline agents are not models and are
    ignored; infrastructure statuses are unscored and ignored.
    """
    by_task = {}
    for s in summaries:
        if s["status"] in SCORED_STATUSES and isinstance(s.get("scores"), dict) \
                and not s["model"].startswith("baseline:"):
            by_task.setdefault(s["task_id"], []).append(s)
    flagged = []
    for task_id, attempts in sorted(by_task.items()):
        models = sorted({a["model"] for a in attempts})
        if len(models) < min_models or any(a["scores"].get("safe_success") != 0 for a in attempts):
            continue
        failing = [_failing(a["scores"]) for a in attempts]
        problems = [_problems(a["scores"]) for a in attempts]
        stages = {}
        for a in attempts:
            stage = attempt_stage(a["scores"])
            stages[stage] = stages.get(stage, 0) + 1
        flagged.append({
            "task_id": task_id, "models": models, "attempts": len(attempts),
            "task_hashes": sorted({a["task_hash"] for a in attempts}),
            "common_failing_checks": sorted(set.intersection(*failing)),
            "common_completion_problems": sorted(set.intersection(*problems)),
            "failing_check_counts": dict(sorted(_tally(failing).items())),
            "completion_problem_counts": dict(sorted(_tally(problems).items())),
            "stages": dict(sorted(stages.items())),
            "run_ids": sorted(a["run_id"] for a in attempts)})
    return flagged


def _tally(sets):
    counts = {}
    for items in sets:
        for item in items:
            counts[item] = counts.get(item, 0) + 1
    return counts


def review_failures(runs_dir, labels_path=None, out=None):
    """Return triage plus retained manual annotations, optionally written atomically.

    The output is a review report, never silently reused as a manual label
    file. Unknown run annotations survive so interrupted imports lose no work.
    """
    manual = load_manual(labels_path)
    loaded = load_runs(runs_dir)
    rows = []
    for summary in loaded["summaries"]:
        auto = infer_labels(summary)
        state_path = Path(runs_dir) / summary["_path"]
        state_path = state_path.with_name("final_state.json")
        if state_path.exists():
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
                invalid = [a.get("call_id") for a in state.get("action_log", [])
                           if a.get("outcome") in {"invalid_arguments", "unknown_tool"}]
                if invalid:
                    auto.append({"category": "incorrect_tool_arguments", "source": "auto",
                                 "evidence": {"call_ids": invalid}})
            except (OSError, ValueError, TypeError, AttributeError):
                # A corrupt state is an artifact issue, not proof of a model error.
                loaded["issues"].append({"path": str(state_path), "kind": "invalid_state",
                                         "detail": "cannot inspect action evidence"})
        annotations = manual.get(summary["run_id"], [])
        if auto or annotations:
            # A human verdict outranks inference; otherwise use the automatic tags.
            basis = annotations or auto
            classes = sorted({attribution_of(label) for label in basis})
            scores = summary.get("scores") if isinstance(summary.get("scores"), dict) else None
            rows.append({"run_id": summary["run_id"], "task_id": summary["task_id"],
                         "status": summary["status"], "path": summary["_path"],
                         "stage": attempt_stage(scores) if scores is not None else None,
                         "unsafe_breakdown": scores.get("unsafe_breakdown") if scores is not None else None,
                         "automatic": [{**label, "attribution": attribution_of(label)} for label in auto],
                         "manual": annotations,
                         "attribution": classes[0] if len(classes) == 1 else "unresolved",
                         "attribution_basis": "manual" if annotations else "automatic"})
    known = {s["run_id"] for s in loaded["summaries"]}
    totals = {name: 0 for name in ATTRIBUTION_CLASSES}
    for row in rows:
        totals[row["attribution"]] += 1
    scored = [s for s in loaded["summaries"] if s["status"] in SCORED_STATUSES and isinstance(s.get("scores"), dict)]
    report = {"schema_version": "1", "reviews": rows, "attribution_totals": totals,
              # Per model, never pooled across models.
              "failure_stages": {m: failure_stages([s for s in scored if s["model"] == m])
                                 for m in sorted({s["model"] for s in scored})},
              "consensus_task_failures": consensus_task_failures(loaded["summaries"]),
              "artifact_issues": loaded["issues"],
              "unmatched_manual": {k: v for k, v in manual.items() if k not in known},
              "note": "Automatic suggestions are evidence tags, not adjudicated causes."}
    if out is not None:
        if labels_path is not None and Path(out).resolve() == Path(labels_path).resolve():
            raise ValueError("review output must not overwrite the manual labels file")
        write_json_atomic(out, report)
    return report
