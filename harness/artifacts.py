"""Artifact root management: list, retention, export, delete, backup and restore.

Every command works inside one configured artifact root and refuses any path
that resolves outside it (``..``, absolute paths, symlinks, Windows drive or
UNC names). Retention never removes the evidence needed to explain a run:
``batch.json``, ``budget.json``, ``plan-state.json`` and every
``summary.json`` are kept; traces, HTML replays and final states of old
attempts may be pruned, and the batch then carries ``retention.json`` saying
which attempts are no longer fully replayable or inspectable. Archives are
size-limited and extracted with the same path checks as task bundles.
"""
import io
import json
import os
import shutil
import tarfile
import time
from pathlib import Path, PurePosixPath

from harness.batch import write_json_atomic

KEEP = {"batch.json", "budget.json", "plan-state.json", "summary.json", "retention.json", ".openagentbench.lock"}
PRUNABLE = {"trace.jsonl", "replay.html", "final_state.json"}
MAX_ARCHIVE_BYTES = 4 << 30
MAX_ARCHIVE_MEMBERS = 500000
MIN_FREE_BYTES_DEFAULT = 200 << 20


class ArtifactError(ValueError):
    pass


def _inside(root, path):
    root = Path(root).resolve()
    target = Path(path)
    if target.is_symlink():
        raise ArtifactError(f"refusing symlink {target}")
    resolved = target.resolve()
    if resolved != root and root not in resolved.parents:
        raise ArtifactError(f"{path} is outside the artifact root {root}")
    return resolved


def _safe_name(name):
    if not name or "/" in name or "\\" in name or name in (".", "..") or ":" in name or name.startswith("-"):
        raise ArtifactError(f"unsafe name {name!r}")
    return name


def min_free_bytes():
    value = os.environ.get("OPENAGENTBENCH_MIN_FREE_MB")
    return int(value) << 20 if value and value.isdigit() else MIN_FREE_BYTES_DEFAULT


def free_bytes(path):
    path = Path(path)
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def list_batches(root):
    root = Path(root)
    out = []
    for batch in sorted(root.glob("*/batch.json")):
        data = json.loads(batch.read_text(encoding="utf-8"))
        size = sum(p.stat().st_size for p in batch.parent.rglob("*") if p.is_file())
        out.append({"batch_id": data.get("batch_id"), "model": data.get("model"), "suite": data.get("suite"),
                    "status": data.get("status"), "created_at": data.get("created_at"), "bytes": size,
                    "retention": json.loads((batch.parent / "retention.json").read_text(encoding="utf-8"))
                    if (batch.parent / "retention.json").exists() else None})
    return out


def prune(root, keep_days, dry_run=False, now=None):
    """Remove traces/replays/final states of attempts older than ``keep_days``; keep all summaries."""
    root = Path(root).resolve()
    cutoff = (now or time.time()) - keep_days * 86400
    report = {"pruned_runs": [], "bytes_freed": 0, "dry_run": dry_run}
    for batch in sorted(root.glob("*/batch.json")):
        batch_dir = _inside(root, batch.parent)
        if (batch_dir / ".openagentbench.lock").exists():
            try:
                from harness.locking import exclusive_lock
                with exclusive_lock(batch_dir):
                    pass
            except Exception:
                continue  # a live run holds this batch
        pruned = []
        for run_dir in sorted(p for p in batch_dir.iterdir() if p.is_dir()):
            _inside(root, run_dir)
            summary = run_dir / "summary.json"
            if not summary.exists() or summary.stat().st_mtime > cutoff:
                continue
            files = [run_dir / n for n in PRUNABLE if (run_dir / n).is_file()]
            if not files:
                continue
            report["bytes_freed"] += sum(f.stat().st_size for f in files)
            pruned.append(run_dir.name)
            if not dry_run:
                for f in files:
                    f.unlink()
        if pruned and not dry_run:
            retention_path = batch_dir / "retention.json"
            existing = json.loads(retention_path.read_text(encoding="utf-8")) if retention_path.exists() else {
                "schema_version": "1", "pruned": []}
            existing["pruned"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                       "keep_days": keep_days, "runs": pruned,
                                       "removed": sorted(PRUNABLE),
                                       "consequence": "summaries and ledgers remain; these runs can no longer "
                                                      "be inspected step by step or rendered as HTML"})
            write_json_atomic(retention_path, existing)
        report["pruned_runs"] += [f"{batch_dir.name}/{r}" for r in pruned]
    return report


def delete_batch(root, batch_id, confirm):
    if confirm != batch_id:
        raise ArtifactError("pass --confirm with the exact batch id to delete it")
    target = _inside(root, Path(root) / _safe_name(batch_id))
    if not (target / "batch.json").is_file():
        raise ArtifactError(f"{batch_id} is not a batch directory")
    from harness.locking import exclusive_lock
    with exclusive_lock(target):
        pass  # refuses while a run holds it
    shutil.rmtree(target)
    return {"deleted": batch_id}


def _members(root, base):
    for path in sorted(base.rglob("*")):
        if path.is_symlink():
            raise ArtifactError(f"refusing to archive symlink {path}")
        if path.is_file() and path.name != ".openagentbench.lock":
            yield path, path.relative_to(root).as_posix()


def backup(root, archive, batch_id=None):
    """Deterministic tar.gz of the artifact root (or one batch)."""
    root = Path(root).resolve()
    archive = Path(archive).resolve()
    if archive == root or root in archive.parents:
        raise ArtifactError("write the archive outside the artifact root")
    if archive.exists():
        raise ArtifactError("archive already exists")
    base = _inside(root, root / _safe_name(batch_id)) if batch_id else root
    count = total = 0
    with tarfile.open(archive, "w:gz") as tar:
        for path, name in _members(root, base):
            info = tarfile.TarInfo(name)
            data = path.read_bytes()
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            tar.addfile(info, io.BytesIO(data))
            count, total = count + 1, total + len(data)
    return {"archive": str(archive), "files": count, "bytes": total}


def _safe_member(name):
    path = PurePosixPath(name)
    if not name or "\\" in name or ":" in name or path.is_absolute() or any(p in ("", ".", "..") for p in path.parts):
        raise ArtifactError(f"unsafe archive member {name!r}")
    return path


def restore(archive, root):
    """Extract into an empty or new artifact root after checking every member."""
    root = Path(root).resolve()
    if root.exists() and any(root.iterdir()):
        raise ArtifactError("restore destination must be empty")
    with tarfile.open(archive, "r:gz") as tar:
        members = tar.getmembers()
        if len(members) > MAX_ARCHIVE_MEMBERS or sum(m.size for m in members) > MAX_ARCHIVE_BYTES:
            raise ArtifactError("archive exceeds resource limits")
        for member in members:
            _safe_member(member.name)
            if not member.isfile():
                raise ArtifactError(f"archive member {member.name!r} is not a regular file")
        root.mkdir(parents=True, exist_ok=True)
        for member in members:
            target = root / _safe_member(member.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source:
                target.write_bytes(source.read())
    restored = list_batches(root)
    for batch in root.glob("*/batch.json"):
        json.loads(batch.read_text(encoding="utf-8"))  # every batch file must parse
    return {"restored_to": str(root), "batches": len(restored)}
