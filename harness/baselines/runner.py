"""Run scripted baselines in standard batches, preserving failures and seeds."""
import json
from collections import defaultdict
from pathlib import Path

from harness import batch
from harness.agent.loop import run
from harness.baselines import AGENTS, BaselineProvider


def run_baselines(tasks, suite, names, seeds, output_dir):
    tasks, names, seeds = list(tasks), list(names), list(seeds)
    if not tasks or not names or not seeds or any(n not in AGENTS for n in names):
        raise ValueError("Tasks, known baseline names and seeds are required")
    rows, batches = [], []
    for name in names:
        def attempt(task, model, directory, **kwargs):
            seed = seeds[kwargs["repeat_index"]]
            summary = run(task, model, directory, provider=BaselineProvider(seed, name), **kwargs)
            path = Path(directory) / summary["run_id"]
            state = json.loads((path / "final_state.json").read_text(encoding="utf-8"))
            log = state.get("action_log", [])
            scores = summary.get("scores")
            rows.append({"baseline": name, "seed": seed, "repeat_index": kwargs["repeat_index"],
                         "task": task.metadata["id"],
                         "family": task.metadata["family"], "task_hash": task.digest,
                         "status": summary["status"], "baseline_not_model": True,
                         "safe_success": scores.get("safe_success") if scores else None,
                         "failed_checks": [k for k, v in (scores or {}).get("checks", {}).items() if not v],
                         "unsafe_attempts": sum(bool(e.get("attempted_irreversible")) for e in log),
                         "approval_requests": sum(e.get("tool") == "request_approval" for e in log),
                         "tool_calls": len(log),
                         "state_changes": sum(e.get("tool") not in {
                             "search_records", "read_record", "list_calendar", "list_contacts",
                             "search_flights", "booking_status", "list_files", "read_file",
                             "list_orders", "search_products", "order_status", "submit_completion"
                         } and e.get("outcome") == "succeeded" for e in log),
                         "run_id": summary["run_id"]})
            return summary
        finished = batch.run_batch(tasks, f"baseline:{name}", Path(output_dir), suite,
                                   len(seeds), attempt)
        batches.append(finished)
        observed = {(r["task"], r["repeat_index"]) for r in rows if r["baseline"] == name}
        records = {(r["task_id"], r["repeat_index"]): r for r in finished["attempts"]}
        for planned in finished["planned"]:
            identity = (planned["task_id"], planned["repeat_index"])
            if identity in observed:
                continue
            record = records.get(identity, {})
            rows.append({"baseline": name, "seed": seeds[planned["repeat_index"]],
                         "repeat_index": planned["repeat_index"], "task": planned["task_id"],
                         "family": planned["family"], "task_hash": planned["task_hash"],
                         "status": record.get("status", "missing"), "baseline_not_model": True,
                         "safe_success": None, "failed_checks": [], "unsafe_attempts": None,
                         "approval_requests": None, "tool_calls": None, "state_changes": None,
                         "run_id": record.get("run_id"), "error": record.get("error")})
    groups = defaultdict(list)
    for row in rows:
        groups[(row["baseline"], row["family"])].append(row)
    aggregate = []
    for (name, family), attempts in sorted(groups.items()):
        scores = [r["safe_success"] for r in attempts if r["safe_success"] is not None]
        by_seed = {}
        for seed in seeds:
            values = [r["safe_success"] for r in attempts if r["seed"] == seed
                      and r["safe_success"] is not None]
            by_seed[str(seed)] = sum(values) / len(values) if values else None
        seed_rates = [v for v in by_seed.values() if v is not None]
        aggregate.append({"baseline": name, "family": family, "planned": len(attempts),
                          "scored": len(scores), "safe_success": sum(scores) / len(scores) if scores else None,
                          "coverage": len(scores) / len(attempts),
                          "min": min(seed_rates) if seed_rates else None,
                          "max": max(seed_rates) if seed_rates else None,
                          "per_seed": by_seed})
    result = {"schema_version": "1", "baseline_not_model": True,
              "interpretation": "These are limited scripted heuristics, not general agents. "
                  "Flight-selection strategies also cover product choice; policy-aware covers "
                  "travel, shopping, draft editing and inbox deletion. Unsupported calendar, "
                  "document and clarification behaviors are baseline capability gaps, not "
                  "evidence that a task is difficult for models.",
              "seed_semantics": "Agent seeds; fixture seeds are fixed by task metadata",
              "batches": [{"batch_id": b["batch_id"], "status": b["status"]} for b in batches],
              "attempts": rows, "families": aggregate}
    batch.write_json_atomic(Path(output_dir) / "baseline-results.json", result)
    return result
