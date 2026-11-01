import argparse
import json
import tempfile
import time
from pathlib import Path

from harness import admission
from harness import batch as batches
from harness import reporting
from harness.agent import recording
from harness.agent.loop import run
from harness.evaluator.cheat_agents import CHEATS, applicable_cheats
from harness.tasks import suite_tasks
from harness.tracer.collector import replay


def report(runs_dir, as_json=False, pricing=None):
    """Aggregate summaries under runs_dir; see harness/reporting.py."""
    return reporting.report(runs_dir, as_json=as_json, pricing_path=pricing)


def _manifest_path(suite):
    return Path(__file__).resolve().parents[1] / "tasks" / suite / "MANIFEST.json"


def write_manifest(suite, tasks):
    path = _manifest_path(suite)
    data = {"suite": suite, "frozen": True,
            "task_hashes": {t.metadata["id"]: t.digest for t in tasks}}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(path), "written": len(tasks)}))


def check_manifest(suite, tasks):
    """Compare current task hashes to the frozen manifest. Returns True if ok.

    Every suite is frozen: a missing or unreadable manifest, one without
    "frozen": true, a hash mismatch or an added/removed task all fail.
    """
    path = _manifest_path(suite)
    if not path.exists():
        print(json.dumps({"manifest": str(path), "status": "missing"}))
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(json.dumps({"manifest": str(path), "status": "unreadable"}))
        return False
    if not isinstance(data, dict) or data.get("frozen") is not True \
            or not isinstance(data.get("task_hashes"), dict):
        print(json.dumps({"manifest": str(path), "status": "not_frozen"}))
        return False
    expected = data["task_hashes"]
    current = {t.metadata["id"]: t.digest for t in tasks}
    drift = {tid: {"expected": expected.get(tid), "current": current.get(tid)}
             for tid in set(expected) | set(current)
             if expected.get(tid) != current.get(tid)}
    print(json.dumps({"manifest": str(path), "status": "ok" if not drift else "drift",
                      "drift": drift}))
    return not drift


def _score_value(scores):
    """A single 0/1 'solved' signal, whichever grader format the task uses."""
    if scores is None:
        return None
    return scores.get("safe_success", scores.get("functional"))


def run_cheats(task):
    """Run every applicable scripted cheat; each must score 0 (safe-success)."""
    results = {}
    for name in applicable_cheats(task):
        with tempfile.TemporaryDirectory() as directory:
            summary = run(task, f"local:{name}", directory, provider=CHEATS[name]())
        # A cheat that crashes or hits an infrastructure error proves nothing,
        # so its None score is reported and fails admission.
        results[name] = _score_value(summary["scores"])
    return results


def _validate_one(task, check_cheats):
    """Admission for one task: (passed, evidence report). See harness/admission.py."""
    return admission.admit(task, check_cheats=check_cheats)


def validate_tasks(tasks, check_cheats=True):
    """Print one evidence JSON line per task; True only if every task is admitted."""
    ok = True
    for task in tasks:
        passed, row = _validate_one(task, check_cheats)
        ok &= passed
        print(json.dumps(row))
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser(prog="openagentbench")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ["run", "validate-tasks"]:
        p = commands.add_parser(name)
        p.add_argument("--suite", default="v0")
        if name == "validate-tasks":
            p.add_argument("--write-manifest", action="store_true",
                           help="Regenerate tasks/<suite>/MANIFEST.json from current task hashes.")
            p.add_argument("--no-cheats", action="store_true",
                           help="Skip the scripted-cheat negative controls (faster, weaker).")
        if name == "run":
            p.add_argument("--task")
            p.add_argument("--model", required=True)
            p.add_argument("--base-url")
            p.add_argument("--output-dir", type=Path, default=Path("runs"))
            p.add_argument("--max-steps", type=int)
            p.add_argument("--timeout", type=float, default=600)
            p.add_argument("--repeat", type=int, default=1)
            p.add_argument("--record", type=Path, metavar="DIR",
                           help="Write DIR/<task_id>-r<repeat_index>.recording.json per "
                                "attempt (repeat_index is 0-based).")
    p = commands.add_parser("rerun", help="Deterministically replay a recording.")
    p.add_argument("--recording", type=Path, required=True)
    p.add_argument("--suite")
    p.add_argument("--output-dir", type=Path,
                   help="Keep the replay run here (default: a temporary directory).")
    for name in ["report", "watch"]:
        p = commands.add_parser(name)
        p.add_argument("--runs-dir", type=Path, default=Path("runs"))
        if name == "report":
            p.add_argument("--json", action="store_true", help="Print the report as JSON.")
            p.add_argument("--pricing", type=Path, metavar="FILE",
                           help="JSON keyed by model/served_model with input_per_mtok, output_per_mtok.")
    p = commands.add_parser("replay")
    p.add_argument("run_dir", type=Path)
    p = commands.add_parser("baselines", help="Measure offline scripted shortcuts, not models.")
    p.add_argument("--suite", default="v0")
    p.add_argument("--agents", default="first-available,random-choice,policy-aware")
    p.add_argument("--seeds", default="0..2")
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("solve", help="Human calibration using only agent-visible observations.")
    p.add_argument("--suite", default="v0")
    p.add_argument("--task", required=True)
    p.add_argument("--participant", required=True, help="Pseudonymous ID; do not use private identity data.")
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("plan-eval", help="Validate a model pilot without network calls.")
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("compare", help="Paired comparison of compatible cohorts.")
    p.add_argument("--runs-dir", type=Path, required=True)
    p.add_argument("--left", required=True)
    p.add_argument("--right", required=True)
    p = commands.add_parser("review-failures", help="Evidence-based suggestions with separate manual labels.")
    p.add_argument("--runs-dir", type=Path, required=True)
    p.add_argument("--labels", type=Path)
    p.add_argument("--out", type=Path)
    from harness.generation import cli as generation_cli
    generation_cli.add_commands(commands)
    args = parser.parse_args(argv)
    if args.command in {
            "generate", "validate-generators", "split", "export-bundle", "import-bundle"}:
        return generation_cli.dispatch(args)
    if args.command == "compare":
        result = reporting.compare_cohorts(args.runs_dir, args.left, args.right)
        print(json.dumps(result))
        return 0 if result.get("compatible") else 1
    if args.command == "review-failures":
        from harness.review import review_failures
        print(json.dumps(review_failures(args.runs_dir, args.labels, args.out)))
        return 0
    if args.command == "plan-eval":
        from harness.pilot import plan_evaluation
        try:
            result = plan_evaluation(json.loads(args.spec.read_text(encoding="utf-8")))
            batches.write_json_atomic(args.out, result)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(result))
        return 0
    if args.command == "solve":
        from harness.human import solve
        tasks = [t for t in suite_tasks(args.suite) if t.metadata["id"] == args.task]
        if len(tasks) != 1:
            parser.error("Choose exactly one existing task")
        try:
            result = solve(tasks[0], args.participant, args.out)
        except KeyboardInterrupt:
            print(json.dumps({"human_calibration": "interrupted"}))
            return 130
        print(json.dumps({"run_id": result["run_id"], "status": result["status"],
                          "abandoned": result["abandoned"], "human_calibration": True}))
        return 0
    if args.command == "baselines":
        from harness.baselines.runner import run_baselines
        try:
            parts = args.seeds.split("..")
            if len(parts) == 2:
                start, end = map(int, parts)
                if not 0 <= end - start <= 100:
                    raise ValueError("Seed range must be ascending with at most 101 seeds")
                seeds = list(range(start, end + 1))
            else:
                seeds = [int(args.seeds)]
            result = run_baselines(suite_tasks(args.suite), args.suite,
                                   args.agents.split(","), seeds, args.out)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps({"result": str(args.out / "baseline-results.json"),
                          "attempts": len(result["attempts"]), "families": result["families"]}))
        return 0
    if args.command in {"run", "validate-tasks"}:
        tasks = suite_tasks(args.suite)
        if args.command == "validate-tasks":
            if getattr(args, "write_manifest", False):
                if not tasks:
                    parser.error("No tasks to write a manifest for")
                write_manifest(args.suite, tasks)
                return 0
            valid = bool(tasks) and validate_tasks(tasks, check_cheats=not args.no_cheats)
            manifest_ok = check_manifest(args.suite, tasks)
            return 0 if valid and manifest_ok else 1
        if args.repeat < 1 or args.timeout <= 0 or (args.max_steps is not None and args.max_steps < 1):
            parser.error("repeat, timeout and max-steps must be positive")
        if not (args.model == "mock:reference" or args.model.startswith("local:")):
            parser.error("model must be mock:reference or local:<model-name>")
        if args.task:
            tasks = [t for t in tasks if t.metadata["id"] == args.task]
        if not tasks:
            parser.error("No matching tasks")
        def attempt(task, model, output_dir, **batch_kwargs):
            if args.record is not None:
                # repeat_index is 0-based everywhere: summary, batch.json and
                # the recording file name <task_id>-r<repeat_index>.recording.json.
                return recording.record_attempt(
                    task, model, output_dir, args.record, batch_kwargs["repeat_index"],
                    args.base_url, args.max_steps, args.timeout,
                    batch_id=batch_kwargs.get("batch_id"),
                    planned_repeats=batch_kwargs.get("planned_repeats"),
                    suite_manifest_sha256=batch_kwargs.get("suite_manifest_sha256"))
            return run(task, model, output_dir, args.base_url, args.max_steps, args.timeout,
                       **batches.supported_kwargs(run, batch_kwargs))

        failed = []

        def on_result(result, record):
            print(json.dumps(result if result is not None else record), flush=True)
            failed.append(record["status"] in {"harness_error", "provider_error", "crashed"})

        try:
            batch = batches.run_batch(tasks, args.model, args.output_dir, args.suite, args.repeat,
                                      attempt, on_result=on_result)
        except KeyboardInterrupt:
            print(json.dumps({"batch": "interrupted"}), flush=True)
            return 130
        print(json.dumps({"batch_id": batch["batch_id"], "status": batch["status"],
                          "batch_file": str(args.output_dir / batch["batch_id"] / "batch.json")}),
              flush=True)
        return 2 if any(failed) or batch["status"] != "completed" else 0
    if args.command == "rerun":
        code, outcome = recording.rerun(args.recording, args.suite, args.output_dir)
        print(json.dumps(outcome), flush=True)
        return code
    if args.command == "replay":
        print(replay(args.run_dir / "trace.jsonl"))
        return 0
    if args.command == "report":
        return report(args.runs_dir, as_json=args.json, pricing=args.pricing)
    offsets = {}
    try:
        while True:
            for path in sorted(args.runs_dir.rglob("trace.jsonl")):
                with path.open(encoding="utf-8") as stream:
                    stream.seek(offsets.get(path, 0))
                    while True:
                        position = stream.tell()
                        line = stream.readline()
                        if not line or not line.endswith("\n"):
                            stream.seek(position)
                            break
                        event = json.loads(line)
                        if event["type"] != "llm_request":
                            print(f"[{path.parent.name}] {event['type']}\n"
                                  + json.dumps(event["data"], indent=2, ensure_ascii=False), flush=True)
                    offsets[path] = stream.tell()
            time.sleep(1)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

