import argparse
import json
from pathlib import Path
from statistics import mean

from harness.reporting import _pair_problem, build_report
from harness.selections import ROOT, resolve


def summarize(cohort, selection):
    suite, = selection["suites"]
    config = cohort["config"]
    if config.get("surface") != "api" or config.get("framing") != "neutral" or \
            config.get("max_tokens") != selection["min_output_tokens_per_call"] or config.get("provider_retries") != 0:
        raise ValueError("expected the Pivot protocol: neutral API, 16384 output tokens and no retries")
    pins = {row["id"]: row["sha256"] for row in suite["tasks"]}
    tasks = {row["task_id"]: row for row in cohort["tasks"]}
    if cohort["suite_manifest_sha256"] != suite["manifest_sha256"] or len(cohort["tasks"]) != len(pins) or \
            {k: v["task_hash"] for k, v in tasks.items()} != pins:
        raise ValueError("results do not match the pinned Pivot tasks")
    repeats = selection["repeats"]
    if any(t["scored"] != repeats or t["planned"] != repeats for t in tasks.values()):
        raise ValueError(f"need {repeats} scored attempts per task; inspect the coverage report")
    families = {}
    for family in sorted({tid.rsplit("-s", 1)[0] for tid in pins}):
        pairs = []
        for seed in (0, 2):
            a, b = [tasks[f"{family}-s{i}"] for i in (seed, seed+1)]
            if a["family"] != family or b["family"] != family:
                raise ValueError(f"{family}: incorrect family label")
            settings = cohort["task_settings"]
            if settings[a["task_hash"]] != settings[b["task_hash"]]:
                raise ValueError(f"{family}: tool or step settings differ within a pair")
            pairs.append({"seeds": [seed, seed+1], "stable": a["safe_successes"] / repeats,
                          "changed": b["safe_successes"] / repeats})
        families[family] = {key: mean(p[key] for p in pairs) for key in ("stable", "changed")}
        families[family]["pairs"] = pairs
    stable = mean(f["stable"] for f in families.values())
    changed = mean(f["changed"] for f in families.values())
    return {"model": cohort["model"], "stable": stable, "changed": changed,
            "drop": stable - changed, "families": families}


def analyze(report, left, right):
    if left == right:
        raise ValueError("choose two distinct models")
    if report["issues"] or report["warnings"]:
        raise ValueError("use a clean, dedicated Pivot run directory; inspect report issues and warnings")
    selected = []
    for name in (left, right):
        rows = [c for c in report["cohorts"] if c["model"] == name and c["suite"] == "pivot"]
        if len(rows) != 1:
            raise ValueError(f"expected exactly one Pivot cohort for {name}")
        selected.append(rows[0])
    problem = _pair_problem(*selected)
    if problem:
        raise ValueError(problem)
    if set(selected[0]["served_models"]) & set(selected[1]["served_models"]):
        raise ValueError("both labels resolved to the same served model")
    path = ROOT / "selections" / "pivot.json"
    resolve(path)
    selection = json.loads(path.read_text(encoding="utf-8"))
    a, b = [summarize(c, selection) for c in selected]
    return {"selection_version": selection["version"], "left": a, "right": b,
            "changed_gap_left_minus_right": a["changed"] - b["changed"],
            "extra_drop_right_minus_left": b["drop"] - a["drop"],
            "scope": "Descriptive only. Five public families; repeated attempts are not independent families."}


def main():
    parser = argparse.ArgumentParser(description="Compare matched stable and changing Pivot jobs.")
    parser.add_argument("--runs-dir", type=Path, required=True)
    parser.add_argument("--left", required=True)
    parser.add_argument("--right", required=True)
    args = parser.parse_args()
    try:
        result = analyze(build_report(args.runs_dir), args.left, args.right)
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
