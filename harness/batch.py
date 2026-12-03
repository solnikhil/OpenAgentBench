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
# An attempt that ends with one of these stops the whole batch: the remaining
# planned attempts are recorded as not_run, never silently dropped.
BATCH_STOP_STATUSES = frozenset({"budget_stopped", "budget_unverifiable"})
from harness.paths import data_root  # noqa: E402
ROOT = data_root()
_BATCH_KWARGS = ("batch_id", "repeat_index", "planned_repeats", "suite_manifest_sha256")


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def manifest_file_sha256(path):
    """The single suite-manifest digest: sha256 of the bytes with CRLF normalized to LF.

    Batches, run summaries and selection pins (harness.selections) all use it.
    """
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def manifest_sha256(suite, root=ROOT):
    """manifest_file_sha256 of tasks/<suite>/MANIFEST.json, or None."""
    path = Path(root) / "tasks" / suite / "MANIFEST.json"
    if not path.is_file():
        return None
    return manifest_file_sha256(path)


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


def _fsync_dir(directory):
    """Best-effort fsync of the parent directory on POSIX after atomic replace."""
    if os.name == "nt" or not hasattr(os, "O_DIRECTORY"):
        return
    try:
        dfd = os.open(str(directory), os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(dfd)
    except OSError:
        pass
    finally:
        os.close(dfd)


def write_json_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            from harness.redact import scrub
            stream.write(scrub(json.dumps(data, indent=2, allow_nan=False, default=repr)) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        replace_with_retry(temp, path)
        _fsync_dir(path.parent)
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
              batch_id=None, on_result=None, manifest_root=ROOT, resume=None, extra=None, on_locked=None,
              ready=None):
    """Run a batch while holding an exclusive lock on its directory (see harness/locking.py).

    ``on_locked`` runs once the lock is held and before anything is read or
    written: the place to open state, such as a resumed ledger, that must not
    be touched while another process owns the batch.
    """
    from harness.locking import exclusive_lock
    if resume is not None:
        directory = Path(resume).parent
    else:
        batch_id = batch_id or new_batch_id()
        directory = Path(output_dir) / batch_id
    with exclusive_lock(directory):
        if on_locked is not None:
            on_locked()
        return _run_batch(tasks, model, output_dir, suite, repeats, run_fn, run_args, run_kwargs, batch_id,
                          on_result, manifest_root, resume, extra, ready)


def batch_file_for_resume(batch_dir):
    """batch.json of a batch to continue, or None when the batch never started.

    A runner checkpoints the batch id before run_batch writes batch.json. A
    process killed in between leaves an id without a plan: no attempt can have
    run, so the batch starts under that id. Attempt directories without a plan
    are refused, because starting again would re-run them.
    """
    batch_dir = Path(batch_dir)
    path = batch_dir / "batch.json"
    if path.is_file():
        return path
    if batch_dir.is_dir() and any(p.is_dir() for p in batch_dir.iterdir()):
        raise ValueError(f"cannot resume: {batch_dir} holds attempts but no batch.json")
    return None


def retry_policy_text(provider_retries=0):
    if provider_retries and provider_retries > 0:
        return (f"Up to {provider_retries} transient provider retries per model call with backoff; "
                "each retry is logged and charged to the budget. Scored, crashed, interrupted, "
                "provider-quota and budget-stopped attempts are retained and never re-run by --resume.")
    return ("No automatic retries. Scored, crashed, interrupted, provider-quota and budget-stopped "
            "attempts are retained and are never re-run by --resume.")


def _recover_orphaned_summaries(batch_dir, batch):
    """Adopt any summary.json written before a crash between attempt finish and batch.json update."""
    recorded = {(a["task_id"], a["repeat_index"]) for a in batch["attempts"]}
    planned_keys = {(p["task_id"], p["repeat_index"]): p["task_hash"] for p in batch["planned"]}
    recovered = 0
    for summary_path in sorted(Path(batch_dir).glob("*/summary.json")):
        try:
            data = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("batch_id") != batch["batch_id"]:
            continue
        key = (data.get("task_id"), data.get("repeat_index"))
        if key in recorded or key not in planned_keys:
            continue
        if data.get("task_hash") and data["task_hash"] != planned_keys[key]:
            continue
        batch["attempts"].append({"task_id": key[0], "repeat_index": key[1],
                                  "run_id": data.get("run_id"), "status": data.get("status")})
        recorded.add(key)
        recovered += 1
    return recovered


def _run_batch(tasks, model, output_dir, suite, repeats, run_fn, run_args=(), run_kwargs=None,
               batch_id=None, on_result=None, manifest_root=ROOT, resume=None, extra=None, ready=None):
    """Run every planned attempt into ``output_dir/<batch_id>/``.

    ``run_fn(task, model, batch_dir, *run_args, **run_kwargs, [batch kwargs])``
    is the loop's ``run``. Batch kwargs are passed only if its signature
    accepts them. Returns the final batch record. A KeyboardInterrupt marks the
    batch ``interrupted`` and is re-raised. An exception escaping ``run_fn``
    is recorded on that attempt and makes the batch ``incomplete``.

    ``ready``, if given, is called before each attempt; when it returns False
    (a self-hosted endpoint that went away) the batch stops cleanly: the rest
    of the plan is kept as ``not_run`` with reason ``endpoint_unavailable``,
    the batch is ``incomplete`` and ``--resume`` runs those attempts later.
    """
    extra_meta = dict(extra or {})
    if resume is not None:
        # Continue a batch from its own batch.json. The plan, suite manifest
        # and task hashes must be unchanged; completed, crashed, interrupted
        # and provider_quota attempts are kept as they were and never re-run.
        try:
            batch = json.loads(Path(resume).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            batch = None
        if not isinstance(batch, dict) or not all(
                k in batch for k in ("batch_id", "planned", "attempts", "model", "suite", "suite_manifest_sha256")):
            raise ValueError(f"cannot resume: {resume} is unreadable or not a batch file")
        batch_id = batch["batch_id"]
        batch_dir = Path(resume).parent
        path = Path(resume)
        planned = plan(tasks, repeats)
        if batch["planned"] != planned or batch["model"] != model or batch["suite"] != suite \
                or batch["suite_manifest_sha256"] != manifest_sha256(suite, manifest_root):
            raise ValueError("cannot resume: the plan, model, suite or manifest changed")
        batch.setdefault("resumed_at", []).append(_now())
        # Keep provider_quota and budget-stopped not_run rows intact; only
        # reopen slots that never started or paused on disk_pressure.
        batch["attempts"] = [
            a for a in batch["attempts"]
            if a.get("status") != "not_run" or a.get("reason") == "provider_quota"
        ]
        _recover_orphaned_summaries(batch_dir, batch)
        batch["status"] = "running"
        batch.pop("stop_reason", None)  # a pause that the resume is ending
    else:
        batch_id = batch_id or new_batch_id()
        batch_dir = Path(output_dir) / batch_id
        path = batch_dir / "batch.json"
        planned = plan(tasks, repeats)
        retries_cap = extra_meta.get("provider_retries", 0)
        batch = {"schema_version": BATCH_SCHEMA_VERSION, "batch_id": batch_id,
                 "created_at": _now(), "suite": suite,
                 "suite_manifest_sha256": manifest_sha256(suite, manifest_root),
                 "model": model, "repeats": repeats, "planned": planned,
                 "status": "running", "attempts": [],
                 "provider_retries": retries_cap,
                 "retry_policy": retry_policy_text(retries_cap)}
        batch.update(extra_meta)
    write_json_atomic(path, batch)
    by_id = {t.metadata["id"]: t for t in tasks}
    done = {(a["task_id"], a["repeat_index"]) for a in batch["attempts"]}
    extra_kwargs = dict(run_kwargs or {})
    stopped = None
    current = None
    try:
        for entry in planned:
            if (entry["task_id"], entry["repeat_index"]) in done:
                continue
            if stopped is not None:
                batch["attempts"].append({"task_id": entry["task_id"], "repeat_index": entry["repeat_index"],
                                          "run_id": None, "status": "not_run", "reason": stopped})
                continue
            from harness.artifacts import free_bytes, min_free_bytes
            if free_bytes(batch_dir) < min_free_bytes():
                # Disk pressure: stop before an attempt that might not be able
                # to write its evidence; the rest of the plan stays not_run.
                stopped = "disk_pressure"
                batch["attempts"].append({"task_id": entry["task_id"], "repeat_index": entry["repeat_index"],
                                          "run_id": None, "status": "not_run", "reason": stopped})
                continue
            if ready is not None and not ready():
                stopped = "endpoint_unavailable"
                batch["attempts"].append({"task_id": entry["task_id"], "repeat_index": entry["repeat_index"],
                                          "run_id": None, "status": "not_run", "reason": stopped})
                continue
            current = entry
            kwargs = dict(extra_kwargs)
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
            current = None
            if record["status"] in BATCH_STOP_STATUSES:
                stopped = record["status"]
            elif record["status"] == "provider_error" and "quota resets in" in (
                    (result.get("error") or {}).get("detail") or ""):
                stopped = "provider_quota"
            write_json_atomic(path, batch)
            if on_result is not None:
                on_result(result, record)
    except KeyboardInterrupt:
        if current is not None:
            batch["attempts"].append({"task_id": current["task_id"], "repeat_index": current["repeat_index"],
                                      "run_id": None, "status": "interrupted"})
        batch.update(status="interrupted", finished_at=_now())
        write_json_atomic(path, batch)
        raise
    if stopped in ("disk_pressure", "endpoint_unavailable"):
        batch.update(status="incomplete", stop_reason=stopped, finished_at=_now())
        write_json_atomic(path, batch)
        return batch
    if stopped is not None:
        batch.update(status="provider_quota" if stopped == "provider_quota" else "budget_stopped",
                     stop_reason=stopped, finished_at=_now())
        write_json_atomic(path, batch)
        return batch
    if any(a.get("status") == "not_run" and a.get("reason") == "provider_quota" for a in batch["attempts"]):
        batch.update(status="provider_quota", stop_reason="provider_quota", finished_at=_now())
        write_json_atomic(path, batch)
        return batch
    complete = (len(batch["attempts"]) == len(planned)
                and all(a["status"] not in ("crashed", "interrupted", "not_run") for a in batch["attempts"]))
    batch.update(status="completed" if complete else "incomplete", finished_at=_now())
    write_json_atomic(path, batch)
    return batch
