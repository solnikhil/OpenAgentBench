import argparse
import hashlib
import json
import os
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from harness import batch
from harness.agent import recording
from harness.agent.loop import harness_source_sha256
from harness.agent.providers import META_EFFORTS, LocalProvider, ProviderError
from harness.budget import BudgetLedger
from harness.locking import exclusive_lock
from harness.multirun import PacedProvider
from harness.selections import resolve
from harness.tasks import suite_tasks


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs" / "ember99"
MODEL = "muse-ember-1.1"
URL = "https://api.meta.ai/v1"
SUITES = ("pivot", "v6", "v7", "v8", "mesa", "gauntlet", "sovereign", "crucible", "abyss")
START = datetime(2026, 12, 8, 8, tzinfo=timezone.utc)
STOP = datetime(2026, 12, 16, 7, 30, tzinfo=timezone.utc)
BUDGET = {"schema_version": "1", "max_output_tokens_per_call": 16384,
          "max_total_tokens_per_attempt": 10000000, "spending_limit_usd": 0,
          "authorized_by": "Free promotion only"}
PRICE = {"input_per_mtok": 0, "output_per_mtok": 0}
REPEATS = 3
PACE = (threading.Lock(), [0.0])
HALT = threading.Event()


def available():
    return not HALT.is_set() and START <= datetime.now(timezone.utc) < STOP


class FreeEmber(LocalProvider):
    def complete(self, messages, tools, timeout):
        if not available():
            raise ProviderError("Free-only run stopped")
        try:
            return super().complete(messages, tools, timeout)
        except ProviderError as exc:
            if exc.http_status in (400, 401, 402, 403, 404) or (exc.http_status == 429 and not exc.transient):
                HALT.set()
            raise


def run_task(job):
    suite, task, effort = job
    if not available():
        return []
    directory = OUT / suite / effort
    name = f"batch-{effort}-{task.metadata['id']}"
    checkpoint = directory / name / "batch.json"
    records = directory / "recordings"

    def attempt(task, model, output_dir, repeat_index, **kwargs):
        if not available():
            raise InterruptedError("Free-only run stopped")
        provider = FreeEmber(MODEL, URL, max_tokens=BUDGET["max_output_tokens_per_call"],
                             api_key_env="MODEL_API_KEY", reasoning_effort=effort,
                             served_model_rule="exact", require_served_model=True)
        ledger = BudgetLedger(BUDGET, PRICE, "meta-free-dec-2026",
                              path=output_dir / f"budget-{repeat_index}.json")
        return recording.record_attempt(task, model, output_dir, records, repeat_index,
                                        provider=PacedProvider(provider, 0.6, *PACE), budget=ledger,
                                        framing="neutral", timeout=1800, call_timeout=300, **kwargs)

    def check(result, row):
        if result is None or result["config"]["reasoning_effort"] != effort or row["status"] == "harness_error":
            HALT.set()
            raise RuntimeError(f"Inspect {checkpoint}")
        print(suite, name, effort, row["repeat_index"], row["status"], flush=True)
        if row["status"] == "finished":
            path = recording.recording_path(records, task, row["repeat_index"])
            code, report = recording.rerun(path, suite=suite)
            batch.write_json_atomic(checkpoint.parent / f"replay-{row['repeat_index']}.json", report)
            if code:
                HALT.set()
                raise RuntimeError(f"Replay mismatch: {path}")
        if not available():
            raise InterruptedError("Stopped; inspect last provider status and free window")

    result = batch.run_batch([task], "local:" + MODEL, directory, suite, REPEATS, attempt,
                             batch_id=name, resume=checkpoint if checkpoint.exists() else None,
                             on_result=check, extra={"reasoning_effort": effort, "budgeted": True})
    return [row["status"] for row in result["attempts"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    resolve(ROOT / "selections" / "pivot.json")
    suites = {s: list(suite_tasks(s)) for s in SUITES}
    jobs = [(s, t, e) for s, tasks in suites.items() for t in tasks for e in META_EFFORTS]
    plan = {"model": MODEL, "url": URL, "efforts": list(META_EFFORTS), "repeats": REPEATS,
            "attempts": len(jobs) * REPEATS, "budget": BUDGET, "price": PRICE,
            "pricing_source": "https://dev.meta.ai/docs/pricing-rate-limits",
            "stop_utc": STOP.isoformat(), "surface": "api", "framing": "neutral",
            "timeout_s": 1800, "call_timeout_s": 300, "provider_retries": 0,
            "source": harness_source_sha256(), "runner": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "manifests": {s: batch.manifest_sha256(s) for s in suites},
            "tasks": {s: batch.plan(tasks, 1) for s, tasks in suites.items()}}
    print(len(suites), "suites;", len(jobs), "task/effort pairs;", plan["attempts"], "attempts", flush=True)
    if not args.execute:
        return
    if not available() or not os.getenv("MODEL_API_KEY") or plan["attempts"] != 1782:
        raise SystemExit("Check free window, MODEL_API_KEY and task inventory")
    with exclusive_lock(OUT):
        path = OUT / "plan.json"
        if path.exists() and json.loads(path.read_text(encoding="utf-8")) != plan:
            raise SystemExit("Refusing to mix different run plans")
        batch.write_json_atomic(path, plan)
        counts = Counter()
        with ThreadPoolExecutor(max_workers=12) as pool:
            for statuses in pool.map(run_task, jobs):
                counts.update(statuses)
                batch.write_json_atomic(OUT / "progress.json", dict(counts))
        print(counts)


if __name__ == "__main__":
    main()
