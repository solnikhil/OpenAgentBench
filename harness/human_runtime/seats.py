"""Resolve a pilot seat or a task id to the tasks one solver may play.

Slot ids (``seat-01`` ..) follow scripts/build_calibration_app.py: one slot
per active task in pilot order, so a slot means the same task in the
workbook, the AI panel and this runtime. Task ids stay on the operator side.
"""
import json
from pathlib import Path

from harness.paths import data_root
from harness.tasks import load_task

RECORDED = ("finished", "abandoned")


class SeatError(ValueError):
    pass


def load_pilot(path):
    try:
        pilot = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SeatError(f"cannot read pilot file {path}: {type(exc).__name__}") from None
    if not isinstance(pilot, dict) or not isinstance(pilot.get("assignments"), dict):
        raise SeatError("pilot file needs an assignments object")
    return pilot


def _active_rows(pilot):
    for family, rows in pilot["assignments"].items():
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and row.get("status") != "draft_not_seated" and row.get("participant") \
                    and isinstance(row.get("task_id"), str) and row["task_id"]:
                yield family, row


def slot_numbers(pilot):
    numbers = {}
    for _family, row in _active_rows(pilot):
        numbers.setdefault(row["task_id"], len(numbers) + 1)
    return numbers


def find_task(task_id, suite=None, root=None):
    base = Path(root or data_root()) / "tasks"
    if suite:
        base = base / suite
    paths = sorted(p.parent for p in base.rglob("metadata.json") if p.parent.name == task_id) \
        if base.is_dir() else []
    tasks = [task for task in map(load_task, paths) if task.metadata.get("id") == task_id]
    if len(tasks) != 1:
        where = f"suite {suite}" if suite else "any suite"
        raise SeatError(f"expected exactly one task {task_id!r} in {where}, found {len(tasks)}")
    return tasks[0]


def seat_slots(pilot, participant, root=None, only=None):
    """Slots assigned to ``participant``, each checked against the seat file."""
    numbers = slot_numbers(pilot)
    slots = []
    for family, row in _active_rows(pilot):
        if row["participant"] != participant:
            continue
        number = numbers[row["task_id"]]
        slot = f"seat-{number:02d}"
        if only and slot != only:
            continue
        task = find_task(row["task_id"], row.get("suite"), root)
        if task.definition_error:
            raise SeatError(f"{slot}: task definition is invalid")
        if task.digest != row.get("task_hash") or task.metadata.get("version") != row.get("task_version"):
            raise SeatError(f"{slot}: the checkout does not match the seat file "
                            f"(version {task.metadata.get('version')}, hash {task.digest}); "
                            "run the preflight and do not launch")
        slots.append({"slot": slot, "label": f"Task {number}", "task": task,
                      "seat": {"pilot_id": pilot.get("pilot_id"), "participant": participant,
                               "slot_id": slot, "family": family, "suite": row.get("suite"),
                               "task_id": row["task_id"], "task_version": row.get("task_version"),
                               "task_hash": row.get("task_hash")}})
    if not slots:
        known = sorted({row["participant"] for _family, row in _active_rows(pilot)})
        raise SeatError(f"no active seat for {participant!r}" + (f" at {only}" if only else "")
                        + f"; seated solvers are {known}")
    return sorted(slots, key=lambda item: item["slot"])


def task_slot(task_id, suite=None, root=None):
    task = find_task(task_id, suite, root)
    if task.definition_error:
        raise SeatError("task definition is invalid")
    return [{"slot": "task-01", "label": "Task 1", "task": task, "seat": None}]


def prior_sessions(output_dir, participant):
    """task_hash -> statuses of this solver's earlier session files in ``output_dir``."""
    found = {}
    root = Path(output_dir)
    if not root.is_dir():
        return found
    for path in sorted(root.glob("human-session-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("participant") == participant \
                and isinstance(data.get("task_hash"), str):
            found.setdefault(data["task_hash"], []).append(data.get("status"))
    return found
