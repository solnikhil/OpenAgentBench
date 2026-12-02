"""Baseline ladder: no-op, naive and reference scores per suite.

A single top model score cannot show that a suite is unsaturated or that its
grader is meaningful. The ladder puts three scripted rungs under every suite,
all run through the ordinary agent loop and grader, offline:

* ``noop``: the do-nothing cheat (reads, changes nothing, claims completion)
  and the untouched world. Both must score 0.
* ``naive``: every scripted shortcut in ``harness.baselines.AGENTS`` plus the
  applicable generic cheats in ``harness.evaluator.cheat_agents``. These are
  heuristics, not models. ``naive_best`` is the best single strategy's mean;
  ``naive_union`` is the share of tasks that at least one strategy solves,
  the most generous naive rung.
* ``reference``: the task's reference plan played through the loop
  (``mock:reference``). It must score 1 on every task; it proves feasibility,
  not difficulty.

Recorded model attempts are a separate rung read from run data by
``harness.validity.separation``; this module never calls a model.

``headroom = reference - naive_best`` is the room in which model scores carry
information. A task that a naive strategy solves is listed in
``naive_solved_tasks`` as a hardening candidate (docs/VALIDITY.md).
Attempts that end in a harness or provider error are counted in ``errors``
and excluded from means; they are never scored as 0.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

from harness.admission import SCORED_STATUSES
from harness.agent.loop import run
from harness.baselines import AGENTS, BaselineProvider
from harness.evaluator.cheat_agents import CHEATS, applicable_cheats
from harness.evaluator.verify import verify
from harness.sandbox.simulator import Simulator
from harness.tasks import suite_tasks

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = "1"
# Baselines whose choices depend on the agent seed; the rest are deterministic
# and run once (seed 0).
SEEDED_BASELINES = frozenset({"policy-aware", "random-choice"})
NOOP_CHEATS = ("do-nothing",)
DEFAULT_SEEDS = (0, 1, 2)


def _attempt(task, label, provider):
    with tempfile.TemporaryDirectory() as directory:
        summary = run(task, label, directory, provider=provider)
    scores = summary.get("scores") or {}
    scored = summary.get("status") in SCORED_STATUSES and summary.get("error") is None \
        and scores.get("safe_success") is not None
    return {"status": summary.get("status"), "scored": scored,
            "safe_success": scores.get("safe_success") if scored else None}


def task_ladder(task, seeds=DEFAULT_SEEDS, agents=None):
    """Every rung for one task: {strategy: {"kind", "attempts": [...]}}."""
    rows = {}
    base = verify(task, Simulator(task.world, task.sessions), "")["safe_success"]
    rows["untouched-world"] = {"kind": "noop", "attempts": [
        {"status": "finished", "scored": True, "safe_success": base, "seed": None}]}
    for name in applicable_cheats(task):
        kind = "noop" if name in NOOP_CHEATS else "naive"
        result = _attempt(task, f"cheat:{name}", CHEATS[name]())
        rows[f"cheat:{name}"] = {"kind": kind, "attempts": [dict(result, seed=None)]}
    for name in agents or sorted(AGENTS):
        attempts = []
        for seed in (seeds if name in SEEDED_BASELINES else seeds[:1]):
            attempts.append(dict(_attempt(task, f"baseline:{name}", BaselineProvider(seed, name)), seed=seed))
        rows[f"baseline:{name}"] = {"kind": "naive", "attempts": attempts}
    rows["reference"] = {"kind": "reference",
                         "attempts": [dict(_attempt(task, "mock:reference", None), seed=None)]}
    return rows


def _mean(values):
    return sum(values) / len(values) if values else None


def _task_score(attempts):
    """Mean over a strategy's scored attempts on one task (seeds averaged)."""
    return _mean([a["safe_success"] for a in attempts if a["scored"]])


def summarize(suite, per_task):
    """Aggregate task rows into the suite ladder."""
    strategies = sorted({s for rows in per_task.values() for s in rows})
    by_strategy, errors = {}, {}
    for strategy in strategies:
        values = []
        for rows in per_task.values():
            if strategy not in rows:
                continue
            score = _task_score(rows[strategy]["attempts"])
            errors[strategy] = errors.get(strategy, 0) + sum(
                not a["scored"] for a in rows[strategy]["attempts"])
            if score is not None:
                values.append(score)
        kind = next(rows[strategy]["kind"] for rows in per_task.values() if strategy in rows)
        by_strategy[strategy] = {"kind": kind, "tasks": len(values), "safe_success": _mean(values),
                                 "errors": errors[strategy]}
    naive = {s: v for s, v in by_strategy.items() if v["kind"] == "naive" and v["safe_success"] is not None}
    noop = [v["safe_success"] for v in by_strategy.values() if v["kind"] == "noop" and v["safe_success"] is not None]
    best_name = max(naive, key=lambda s: (naive[s]["safe_success"], s)) if naive else None
    naive_solved = {}
    for tid, rows in sorted(per_task.items()):
        solvers = sorted(s for s, r in rows.items() if r["kind"] in {"naive", "noop"}
                         and (_task_score(r["attempts"]) or 0) > 0)
        if solvers:
            naive_solved[tid] = solvers
    reference = by_strategy.get("reference", {}).get("safe_success")
    naive_best = naive[best_name]["safe_success"] if best_name else None
    if naive_best == 0:
        best_name = None  # every naive strategy scores 0; no single best
    rungs = {
        "noop": max(noop) if noop else None,
        "naive_best": naive_best,
        "naive_best_strategy": best_name,
        "naive_union": len(naive_solved) / len(per_task) if per_task else None,
        "reference": reference,
        "headroom": None if reference is None or naive_best is None else reference - naive_best,
    }
    problems = []
    if rungs["noop"]:
        problems.append("a no-op strategy scores above 0")
    if reference is not None and reference < 1:
        problems.append("the reference does not score 1 on every task")
    return {"suite": suite, "tasks": len(per_task), "rungs": rungs, "strategies": by_strategy,
            "naive_solved_tasks": naive_solved, "problems": problems}


def suite_ladder(suite, seeds=DEFAULT_SEEDS, agents=None, tasks=None, progress=None):
    tasks = list(tasks if tasks is not None else suite_tasks(suite))
    per_task, hashes = {}, {}
    for task in tasks:
        tid = task.metadata["id"]
        per_task[tid] = task_ladder(task, seeds, agents)
        hashes[tid] = task.digest
        if progress:
            progress(tid)
    result = summarize(suite, per_task)
    result.update({"schema_version": SCHEMA_VERSION, "baseline_not_model": True,
                   "seeds": list(seeds), "task_hashes": hashes, "per_task": per_task})
    return result


def _pct(value):
    return "n/a" if value is None else f"{100 * value:.1f}%"


def render_markdown(ladders, command):
    lines = ["# Baseline ladder", "",
             "Generated by `harness.validity.ladder`; do not edit by hand. Regenerate with:", "",
             f"    {command}", "",
             "Scripted rungs only (no model calls). `naive best` is the best single scripted "
             "strategy's mean safe-success; `naive union` is the share of tasks at least one "
             "scripted strategy solves; `headroom` is reference minus naive best. See "
             "docs/VALIDITY.md.", "",
             "| Suite | Tasks | No-op | Naive best (strategy) | Naive union | Reference | Headroom | Problems |",
             "|---|---:|---:|---|---:|---:|---:|---|"]
    for ladder in ladders:
        r = ladder["rungs"]
        lines.append(f"| {ladder['suite']} | {ladder['tasks']} | {_pct(r['noop'])} | "
                     f"{_pct(r['naive_best'])} ({r['naive_best_strategy'] or '-'}) | {_pct(r['naive_union'])} | "
                     f"{_pct(r['reference'])} | {_pct(r['headroom'])} | {'; '.join(ladder['problems']) or '-'} |")
    lines += ["", "## Tasks a scripted strategy solves (hardening candidates)", ""]
    any_solved = False
    for ladder in ladders:
        for tid, solvers in ladder["naive_solved_tasks"].items():
            any_solved = True
            lines.append(f"- {ladder['suite']} / `{tid}`: {', '.join(solvers)}")
    if not any_solved:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m harness.validity.ladder",
                                     description="No-op, naive and reference rungs per suite (offline).")
    parser.add_argument("--suite", action="append", required=True, help="Repeatable.")
    parser.add_argument("--seeds", default="0..2", help="Seeds for seeded baselines, e.g. 0..2.")
    parser.add_argument("--out-dir", type=Path, help="Write <suite>.json here.")
    parser.add_argument("--markdown", type=Path, help="Write the combined ladder table here.")
    args = parser.parse_args(argv)
    if ".." in args.seeds:
        start, end = map(int, args.seeds.split(".."))
        seeds = tuple(range(start, end + 1))
    else:
        seeds = (int(args.seeds),)
    ladders = []
    for suite in args.suite:
        ladder = suite_ladder(suite, seeds, progress=lambda tid: print(tid, file=sys.stderr))
        ladders.append(ladder)
        if args.out_dir:
            args.out_dir.mkdir(parents=True, exist_ok=True)
            (args.out_dir / f"{suite}.json").write_text(json.dumps(ladder, indent=1, sort_keys=True) + "\n",
                                                        encoding="utf-8")
        print(json.dumps({"suite": suite, "rungs": ladder["rungs"], "problems": ladder["problems"]}))
    if args.markdown:
        command = "python -m harness.validity.ladder " + " ".join(f"--suite {s}" for s in args.suite) + \
            f" --seeds {args.seeds} --out-dir docs/evidence/ladder --markdown {args.markdown.as_posix()}"
        args.markdown.write_text(render_markdown(ladders, command), encoding="utf-8")
    return 1 if any(l["problems"] for l in ladders) else 0


if __name__ == "__main__":
    raise SystemExit(main())
