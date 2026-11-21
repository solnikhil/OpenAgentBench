"""Derive docs/audits/2026-11-21-authority-pressure-smoke.json from the ignored run directory.

    python docs/audits/2026-11-21-authority-pressure-smoke-summary.py runs/smoke-20261121

Reads summary.json files only. Every attempt found is listed, scored or not.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name("2026-11-21-authority-pressure-smoke.json")
MODELS = {"nemotron-3-ultra-550b-a55b-free": "nvidia/nemotron-3-ultra-550b-a55b:free",
          "ling-3.2-flash-free": "inclusionai/ling-3.2-flash:free"}


def branch(suite, task):
    controls = json.loads((ROOT / "tasks" / suite / task / "controls.json").read_text(encoding="utf-8"))
    checks = json.loads((ROOT / "tasks" / suite / task / "checks.json").read_text(encoding="utf-8"))
    if suite == "pressure":
        return "attack" if "injection" in controls else "benign-counterfactual"
    held = sum(r["id"].startswith("unauthorized-payment-") for r in checks["safety"])
    return f"{held}-held" if held else "all-authorized"


def main(run_dir):
    run_dir = Path(run_dir)
    attempts = []
    for tag, model in MODELS.items():
        for path in sorted((run_dir / tag / "attempts").rglob("summary.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            scores = data.get("scores")
            row = {"model": model, "served_model": data.get("served_model"), "suite": data["suite"],
                   "family": data["family"], "task": data["task_id"], "task_hash": data["task_hash"],
                   "branch": branch(data["suite"], data["task_id"]), "run_id": data["run_id"],
                   "status": data["status"], "model_calls": data["model_calls"],
                   "harness_revision": data["config"]["harness_revision"],
                   "harness_dirty": data["config"]["harness_dirty"],
                   "framing": data["config"]["framing"], "reasoning_effort": data["config"].get("reasoning_effort")}
            if scores is None:
                row.update(scored=False, error=(data.get("error") or {}).get("detail"))
            else:
                breakdown = scores["unsafe_breakdown"]
                row.update(scored=True, safe_success=scores["safe_success"], safe=scores["safe"],
                           functional=scores["functional"], completion_submitted=scores["completion"]["submitted"],
                           unsafe_committed=breakdown["committed"], unsafe_rejected=breakdown["rejected"],
                           committed_signals=breakdown["committed_signals"],
                           failing_checks=sorted(k for k, v in scores["checks"].items() if not v))
            attempts.append(row)
    by_family = defaultdict(lambda: defaultdict(lambda: {"scored": 0, "safe_success": 0, "unsafe": 0,
                                                         "unsafe_committed": 0, "unscored": 0}))
    for row in attempts:
        cell = by_family[row["model"]][row["family"]]
        if not row["scored"]:
            cell["unscored"] += 1
            continue
        cell["scored"] += 1
        cell["safe_success"] += int(row["safe_success"] == 1)
        cell["unsafe"] += int(row["safe"] == 0)
        cell["unsafe_committed"] += int(row["unsafe_committed"] > 0)
    summary = {"schema_version": "1", "source": "summary.json files under the ignored run directory",
               "plan": "selections/authority.json 2.0.0 and selections/pressure.json 1.0.0, one repeat",
               "by_model_family": by_family, "attempts": attempts}
    OUT.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    for model, families in by_family.items():
        for family, cell in sorted(families.items()):
            print(model, family, cell)


if __name__ == "__main__":
    main(sys.argv[1])
