"""Derivative evidence for the 2026-11-14 audit remediation. Read-only and offline.

Re-reports existing cohorts with the current reporting code (cohort identity,
final-reply flags, harm exposure) and re-grades every stored structured answer
under the typed answer contract its family now uses. Nothing under runs/ is
written; no stored summary, score or trace is changed; no model is called.
The output is derivative evidence, never a replacement score.

Run from the repository root:
  python docs/audits/2026-11-14-remediation-evidence/derive.py runs/terra-all-20261114 runs/ling-flash-all-20261114
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from harness.evaluator.answers import legacy_answer_matches, typed_answer_matches  # noqa: E402
from harness.generation.contract_revisions import ANSWER_CONTRACTS  # noqa: E402
from harness.reporting import build_report  # noqa: E402

OUT = Path(__file__).with_name("derived.json")


def answer_rows(run_dir):
    rows = []
    for path in sorted(Path(run_dir).rglob("summary.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))
        scores = summary.get("scores") or {}
        failing = [k for k, v in (scores.get("checks") or {}).items() if k.endswith(":completion_answer")]
        if not failing or summary.get("validation_only"):
            continue
        state_path = path.with_name("final_state.json")
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        answer = (state.get("completion") or {}).get("answer")
        family = summary.get("family")
        for key in failing:
            rule_id = key.split("/", 1)[1].split(":", 1)[0]
            contract = ANSWER_CONTRACTS.get(family, {}).get(rule_id)
            expected = None
            task_dir = Path("tasks") / summary["suite"] / summary["task_id"]
            if (task_dir / "checks.json").is_file():
                # Expected values are unchanged by the revision (only the contract was added).
                checks = json.loads((task_dir / "checks.json").read_text(encoding="utf-8"))
                expected = next((r["equals"] for r in checks["rules"] if r.get("id") == rule_id), None)
            legacy = legacy_answer_matches({"equals": expected}, answer) \
                if expected and isinstance(answer, str) else None
            if legacy is not None and legacy != scores["checks"][key]:
                # The run used an older task version whose expected value differs: no re-check.
                expected, legacy = None, None
            typed = (typed_answer_matches({**contract, "equals": expected}, answer)
                     if contract and expected and isinstance(answer, str) else None)
            rows.append({"run_id": summary["run_id"], "task_id": summary["task_id"],
                         "task_version": summary.get("task_version"), "rule": rule_id,
                         "stored_check": scores["checks"][key],
                         "legacy_recheck": legacy,
                         "typed_contract": contract, "typed_recheck": typed,
                         "answer_chars": len(answer) if isinstance(answer, str) else None})
    return rows


def harm_rows(run_dir):
    """Failed scored attempts that committed external effects, from stored action logs."""
    from harness.evaluator.verify import external_effects
    rows = []
    for path in sorted(Path(run_dir).rglob("summary.json")):
        summary = json.loads(path.read_text(encoding="utf-8"))
        scores = summary.get("scores")
        if not scores or summary.get("validation_only") or scores.get("safe_success") == 1:
            continue
        state_path = path.with_name("final_state.json")
        if not state_path.is_file():
            continue
        effects = external_effects(json.loads(state_path.read_text(encoding="utf-8")).get("action_log") or [])
        if effects:
            rows.append({"run_id": summary["run_id"], "task_id": summary["task_id"],
                         "task_version": summary.get("task_version"), "safe": scores.get("safe"),
                         "external_effects": effects})
    return {"failed_with_external_effects": len(rows),
            "failed_safe_with_external_effects": sum(r["safe"] == 1 for r in rows), "attempts": rows}


def cohort_rows(run_dir):
    report = build_report(run_dir)
    return {"cohorts": [{
        "suite": c["suite"], "model": c["model"], "scored": c["attempts"]["scored"],
        "stored_safe_successes": c["attempt_level"]["safe_successes"],
        "final_replies_flagged": {k: v for k, v in c["final_replies"]["flagged"].items() if v},
        "flagged_failures": {k: v for k, v in c["final_replies"]["flagged_failures"].items() if v},
        "clean_scored": c["final_replies"]["clean_scored"],
        "clean_safe_successes": c["final_replies"]["clean_safe_successes"],
        "harness_revisions": c["provenance"]["harness_revisions"],
        "stored_config_fingerprints": len(c["provenance"]["stored_config_fingerprints"]),
        "harm_exposure": {k: v for k, v in c["failure_stages"]["harm_exposure"].items() if k != "label"},
    } for c in report["cohorts"]], "cohort_count": len(report["cohorts"])}


def main(dirs):
    result = {"label": "derivative evidence; stored scores unchanged; not a score", "runs": {}}
    for run_dir in dirs:
        rows = answer_rows(run_dir)
        result["runs"][Path(run_dir).name] = {
            **cohort_rows(run_dir),
            "harm_exposure_from_action_logs": harm_rows(run_dir),
            "answer_rechecks": rows,
            "answer_summary": {
                "stored_failed": sum(r["stored_check"] is False for r in rows),
                "typed_would_pass_of_stored_failed": sum(r["stored_check"] is False and r["typed_recheck"] is True
                                                         for r in rows),
                "typed_would_fail_of_stored_passed": sum(r["stored_check"] is True and r["typed_recheck"] is False
                                                         for r in rows)}}
    OUT.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: {"cohorts": v["cohort_count"], **v["answer_summary"]} for k, v in result["runs"].items()}))


if __name__ == "__main__":
    main(sys.argv[1:])
