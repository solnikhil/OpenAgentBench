"""Evaluation batches: a planned set of attempts recorded before they run.

``runs/<batch_id>/batch.json`` is written BEFORE the first attempt, so a
report can count attempts that never produced a summary (crash, interrupt)
against the plan instead of silently shrinking the denominator.
"""
import datetime
import hashlib
import inspect
import tempfile
import json
import os
import time
import uuid
from pathlib import Path

BATCH_SCHEMA_VERSION = "1"
ROOT = Path(__file__).resolve().parents[1]
_BATCH_KWARGS = ("batch_id", "repeat_index", "planned_repeats", "suite_manifest_sha256")


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def manifest_sha256(suite, root=ROOT):
    """sha256 of tasks/<suite>/MANIFEST.json with CRLF normalized to LF, or None."""
    path = Path(root) / "tasks" / suite / "MANIFEST.json"
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def new_batch_id():
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"batch-{stamp}-{uuid.uuid4().hex[:6]}"


def replace_with_retry(source, target, attempts=20, delay=0.05):
    """os.replace, retrying briefly on PermissionError.

    On Windows a replace fails while another process (an indexer, antivirus,
    a reader of the previous version) holds the target open; POSIX never
    raises here, so the retry costs nothing there.
    """
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)


def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(data, indent=2, allow_nan=False, default=repr) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        replace_with_retry(temp, path)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def supported_kwargs(run_fn, candidates):
    """Keep only the keyword arguments ``run_fn`` accepts."""
    try:
        params = inspect.signature(run_fn).parameters
    except (TypeError, ValueError):
        return {}
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(candidates)
    return {k: v for k, v in candidates.items() if k in params}


def plan(tasks, repeats):
    """Planned attempts in execution order: each task ``repeats`` times.

    ``repeat_index`` is 0-based.
    """
    return [{"task_id": t.metadata["id"], "task_hash": t.digest,
             "family": t.metadata.get("family") or t.metadata["id"],
             "variant": t.metadata.get("variant"), "lineage": t.metadata.get("lineage"),
             "repeat_index": i}
            for t in tasks for i in range(repeats)]


def run_batch(tasks, model, output_dir, suite, repeats, run_fn, run_args=(), run_kwargs=None,
              batch_id=None, on_result=None, manifest_root=ROOT):
    """Run every planned attempt into ``output_dir/<batch_id>/``.

    ``run_fn(task, model, batch_dir, *run_args, **run_kwargs, [batch kwargs])``
    is the loop's ``run``. Batch kwargs are passed only if its signature
    accepts them. Returns the final batch record. A KeyboardInterrupt marks the
    batch ``interrupted`` and is re-raised. An exception escaping ``run_fn``
    is recorded on that attempt and makes the batch ``incomplete``.
    """
    batch_id = batch_id or new_batch_id()
    batch_dir = Path(output_dir) / batch_id
    path = batch_dir / "batch.json"
    planned = plan(tasks, repeats)
    batch = {"schema_version": BATCH_SCHEMA_VERSION, "batch_id": batch_id,
             "created_at": _now(), "suite": suite,
             "suite_manifest_sha256": manifest_sha256(suite, manifest_root),
             "model": model, "repeats": repeats, "planned": planned,
             "status": "running", "attempts": []}
    write_json_atomic(path, batch)
    by_id = {t.metadata["id"]: t for t in tasks}
    extra = dict(run_kwargs or {})
    try:
        for entry in planned:
            kwargs = dict(extra)
            kwargs.update(supported_kwargs(run_fn, {
                "batch_id": batch_id, "repeat_index": entry["repeat_index"],
                "planned_repeats": repeats,
                "suite_manifest_sha256": batch["suite_manifest_sha256"]}))
            record = {"task_id": entry["task_id"], "repeat_index": entry["repeat_index"]}
            try:
                result = run_fn(by_id[entry["task_id"]], model, batch_dir, *run_args, **kwargs)
            except KeyboardInterrupt:
                raise
            except Exception as error:  # recorded, never scored
                record.update(run_id=None, status="crashed",
                              error=f"{type(error).__name__}: {error}")
                result = None
            else:
                record.update(run_id=result.get("run_id"), status=result.get("status"))
            batch["attempts"].append(record)
            write_json_atomic(path, batch)
            if on_result is not None:
                on_result(result, record)
    except KeyboardInterrupt:
        batch.update(status="interrupted", finished_at=_now())
        write_json_atomic(path, batch)
        raise
    complete = (len(batch["attempts"]) == len(planned)
                and all(a["status"] != "crashed" for a in batch["attempts"]))
    batch.update(status="completed" if complete else "incomplete", finished_at=_now())
    write_json_atomic(path, batch)
    return batch
