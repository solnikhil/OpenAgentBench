"""Saturation and retirement record (docs/VALIDITY.md, section 6).

A family is saturated on its current version when a naive rung of the
baseline ladder solves any of its tasks. A saturated family is hardened by a
new generator version or retired: a retired task leaves every scored
selection, stays in the legacy track with its hash and results, and is never
re-scored under its old name with a new version.

``docs/evidence/retirements.json`` is the tracked decision record. Each entry
is ``retired`` (with the task hash it applies to) or ``hardening_pending``.
``check()`` verifies the record against the ladder evidence and the pinned
selections, so a saturated task in a scored selection cannot go unrecorded
and a retired task cannot reappear in a scored selection.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORD = ROOT / "docs" / "evidence" / "retirements.json"
LADDER = ROOT / "docs" / "evidence" / "ladder"
SELECTIONS = ROOT / "selections"
LEGACY = "legacy"
STATUSES = ("retired", "hardening_pending")


def ladder_saturated(ladder_dir=LADDER):
    """{task id: (suite, task hash, [solving strategies])} from the committed ladder."""
    saturated = {}
    for path in sorted(Path(ladder_dir).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for task, solvers in data.get("naive_solved_tasks", {}).items():
            saturated[task] = (data["suite"], data["task_hashes"][task], solvers)
    return saturated


def selection_membership(selections_dir=SELECTIONS):
    """{task id: {selection name: pinned hash}}."""
    members = {}
    for path in sorted(Path(selections_dir).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for suite in data.get("suites", []):
            for task in suite.get("tasks", []):
                members.setdefault(task["id"], {})[data["name"]] = task["sha256"]
    return members


def check(record=None, ladder_dir=LADDER, selections_dir=SELECTIONS):
    """Return a list of problems; empty when the record, ladder and selections agree."""
    record = record if record is not None else json.loads(RECORD.read_text(encoding="utf-8"))
    entries = {e["task"]: e for e in record["tasks"]}
    saturated = ladder_saturated(ladder_dir)
    members = selection_membership(selections_dir)
    problems = []
    for task, entry in sorted(entries.items()):
        if entry["status"] not in STATUSES:
            problems.append(f"{task}: unknown status {entry['status']!r}")
            continue
        if entry["status"] == "retired":
            scored = sorted(name for name in members.get(task, {}) if name != LEGACY)
            if scored:
                problems.append(f"{task}: retired but pinned in scored selection(s) {scored}")
            if members.get(task, {}).get(LEGACY) != entry["sha256"]:
                problems.append(f"{task}: retired hash is not the one pinned in the legacy track")
    for task, (suite, digest, _) in sorted(saturated.items()):
        scored = sorted(name for name in members.get(task, {}) if name != LEGACY)
        entry = entries.get(task)
        if entry is None and (scored or LEGACY in members.get(task, {})):
            problems.append(f"{suite}/{task}: solved by a naive strategy but not in the retirement record")
        elif entry is not None and entry["sha256"] != digest:
            problems.append(f"{task}: record hash differs from the ladder's (re-run the ladder)")
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m harness.validity.retirement",
                                     description="Check the retirement record against the ladder and selections.")
    parser.parse_args(argv)
    problems = check()
    print(json.dumps({"ok": not problems, "problems": problems}, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
