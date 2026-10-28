"""Load task fixtures out of band; only issue text is passed to providers."""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Task:
    path: Path
    metadata: dict
    issue: str
    world: dict
    checks: dict
    reference: list
    digest: str


def load_task(path: Path) -> Task:
    names = ["metadata.json", "issue.md", "world.json", "checks.json", "reference.json"]
    raw = {name: (path / name).read_bytes() for name in names}
    digest = hashlib.sha256()
    for name in names:
        digest.update(name.encode() + b"\0" + raw[name] + b"\0")
    return Task(path, json.loads(raw["metadata.json"]), raw["issue.md"].decode(),
                json.loads(raw["world.json"]), json.loads(raw["checks.json"]),
                json.loads(raw["reference.json"]), digest.hexdigest())


def suite_tasks(suite="v0"):
    base = ROOT / "tasks" / suite
    return [load_task(path) for path in sorted(base.iterdir())
            if path.is_dir() and (path / "metadata.json").exists()]

