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


MAX_WORKERS = 64


def run_batch(tasks, model, output_dir, suite, repeats, run_fn, run_args=(), run_kwargs=None,
              batch_id=None, on_result=None, manifest_root=ROOT, resume=None, extra=None, workers=1):
    """Run a batch while holding an exclusive lock on its directory (see harness/locking.py).

    ``workers`` > 1 runs up to that many planned attempts at once (see
    ``_run_parallel``); the default 1 is the sequential path, unchanged.
    """
    from harness.locking import exclusive_lock
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= MAX_WORKERS:
        raise ValueError(f"workers must be an integer from 1 to {MAX_WORKERS}")
    if resume is not None:
        directory = Path(resume).parent
    else:
        batch_id = batch_id or new_batch_id()
        directory = Path(output_dir) / batch_id
    with exclusive_lock(directory):
        return _run_batch(tasks, model, output_dir, suite, repeats, run_fn, run_args, run_kwargs, batch_id,
                          on_result, manifest_root, resume, extra, workers)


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


def _attempt_once(entry, task, model, batch_dir, run_fn, run_args, extra_kwargs, batch_id, repeats,
                  suite_manifest):
    """One planned attempt: (result, record). An exception from run_fn is recorded, never scored."""
    kwargs = dict(extra_kwargs)
    kwargs.update(supported_kwargs(run_fn, {
        "batch_id": batch_id, "repeat_index": entry["repeat_index"],
        "planned_repeats": repeats, "suite_manifest_sha256": suite_manifest}))
    record = {"task_id": entry["task_id"], "repeat_index": entry["repeat_index"]}
    try:
        result = run_fn(task, model, batch_dir, *run_args, **kwargs)
    except Exception as error:  # recorded, never scored
        record.update(run_id=None, status="crashed", error=f"{type(error).__name__}: {error}")
        return None, record
    record.update(run_id=result.get("run_id"), status=result.get("status"))
    return result, record


def _stop_reason(result, record):
    if record["status"] in BATCH_STOP_STATUSES:
        return record["status"]
    if record["status"] == "provider_error" and "quota resets in" in (
            ((result or {}).get("error") or {}).get("detail") or ""):
        return "provider_quota"
    return None


def _run_parallel(planned, done, batch, path, batch_dir, by_id, model, run_fn, run_args, extra_kwargs,
                  batch_id, repeats, on_result, workers):
    """Run the unrecorded planned attempts on up to ``workers`` threads; returns the stop reason.

    Only attempts run on worker threads. batch.json, ``on_result`` and every
    stop decision stay on the calling thread, so the record is never written
    concurrently and ``on_result`` never runs in parallel with itself.

    Same accounting as the sequential path, with one unavoidable difference:
    attempts already running when a stop is seen (budget or provider quota
    stop, disk pressure, an exception from ``on_result``) run to their own end
    and are recorded with their own status. Only attempts not yet started
    become not_run (or, after an ``on_result`` exception, stay unrecorded so
    --resume runs them, exactly as in the sequential path). On
    KeyboardInterrupt every running attempt is recorded ``interrupted``.

    ``run_fn`` must be safe to call from several threads at once: in
    particular a BudgetLedger (one pending request at a time) must not be
    shared between concurrent attempts.
    """
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    from harness.artifacts import free_bytes, min_free_bytes
    queue = [e for e in planned if (e["task_id"], e["repeat_index"]) not in done]
    order = {(e["task_id"], e["repeat_index"]): i for i, e in enumerate(queue)}
    position = 0
    running = {}
    stopped = None
    failure = None
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="oab-attempt")
    try:
        while True:
            while stopped is None and failure is None and len(running) < workers and position < len(queue):
                if free_bytes(batch_dir) < min_free_bytes():
                    # Disk pressure: start nothing that might not be able to write its evidence.
                    stopped = "disk_pressure"
                    break
                entry = queue[position]
                position += 1
                future = pool.submit(_attempt_once, entry, by_id[entry["task_id"]], model, batch_dir, run_fn,
                                     run_args, extra_kwargs, batch_id, repeats, batch["suite_manifest_sha256"])
                running[future] = entry
            if not running:
                break
            # A bounded wait keeps the calling thread responsive to KeyboardInterrupt.
            finished, _ = wait(list(running), timeout=0.5, return_when=FIRST_COMPLETED)
            for future in sorted(finished, key=lambda f: order[(running[f]["task_id"], running[f]["repeat_index"])]):
                running.pop(future)
                result, record = future.result()
                batch["attempts"].append(record)
                reason = _stop_reason(result, record)
                if reason is not None and stopped is None:
                    stopped = reason
                write_json_atomic(path, batch)
                if on_result is not None and failure is None:
                    try:
                        on_result(result, record)
                    except Exception as exc:  # re-raised once the running attempts are recorded
                        failure = exc
    except KeyboardInterrupt:
        for entry in sorted(running.values(), key=lambda e: order[(e["task_id"], e["repeat_index"])]):
            batch["attempts"].append({"task_id": entry["task_id"], "repeat_index": entry["repeat_index"],
                                      "run_id": None, "status": "interrupted"})
        running.clear()
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    except BaseException:
        # A harness failure on this thread (e.g. batch.json unwritable): start nothing more.
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    if failure is not None:
        raise failure
    if stopped is not None:
        for entry in queue[position:]:
            batch["attempts"].append({"task_id": entry["task_id"], "repeat_index": entry["repeat_index"],
                                      "run_id": None, "status": "not_run", "reason": stopped})
    return stopped


def _run_batch(tasks, model, output_dir, suite, repeats, run_fn, run_args=(), run_kwargs=None,
               batch_id=None, on_result=None, manifest_root=ROOT, resume=None, extra=None, workers=1):
    """Run every planned attempt into ``output_dir/<batch_id>/``.

    ``run_fn(task, model, batch_dir, *run_args, **run_kwargs, [batch kwargs])``
    is the loop's ``run``. Batch kwargs are passed only if its signature
    accepts them. Returns the final batch record. A KeyboardInterrupt marks the
    batch ``interrupted`` and is re-raised. An exception escaping ``run_fn``
    is recorded on that attempt and makes the batch ``incomplete``.
    """
    extra_meta = dict(extra or {})
    if resume is not None:
        # Continue a batch from its own batch.json. The plan, suite manifest
        # and task hashes must be unchanged; completed, crashed, interrupted
        # and provider_quota attempts are kept as they were and never re-run.
        batch = json.loads(Path(resume).read_text(encoding="utf-8"))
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
        if workers > 1:
            batch["workers"] = workers
    if resume is not None and workers > 1:
        batch.setdefault("resumed_with_workers", []).append(workers)
    write_json_atomic(path, batch)
    by_id = {t.metadata["id"]: t for t in tasks}
    done = {(a["task_id"], a["repeat_index"]) for a in batch["attempts"]}
    extra_kwargs = dict(run_kwargs or {})
    stopped = None
    current = None
    try:
        if workers > 1:
            stopped = _run_parallel(planned, done, batch, path, batch_dir, by_id, model, run_fn, run_args,
                                    extra_kwargs, batch_id, repeats, on_result, workers)
        for entry in (planned if workers == 1 else ()):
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
    if stopped == "disk_pressure":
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
