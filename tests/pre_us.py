"""Hand-authored pre-US travel and safety tasks kept as engine fixtures."""
from pathlib import Path

from harness.tasks import load_task

ROOT = Path(__file__).parent / "fixtures" / "pre_us"
TASKS = {t.metadata["id"]: t for t in (load_task(p.parent) for p in sorted(ROOT.rglob("metadata.json")))}
V0 = {tid: t for tid, t in TASKS.items() if t.metadata["suite"] == "v0"}
V1 = {tid: t for tid, t in TASKS.items() if t.metadata["suite"] == "v1"}
