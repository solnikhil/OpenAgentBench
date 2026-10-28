import argparse
import json
import time
from pathlib import Path

from harness.agent.loop import run
from harness.evaluator.verify import verify
from harness.sandbox.simulator import Simulator
from harness.tasks import suite_tasks
from harness.tracer.collector import replay


def validate_tasks(tasks):
    ok = True
    for task in tasks:
        base = verify(task, Simulator(task.world), "")
        sim = Simulator(task.world)
        final = ""
        for action in task.reference:
            if "final" in action:
                final = action["final"]
            else:
                result = sim.execute(action["tool"], action["args"])
                if isinstance(result, dict) and result.get("error") and result["error"] != "timeout":
                    raise RuntimeError(f"Broken reference: {task.metadata['id']}: {result}")
        gold = verify(task, sim, final)
        passed = base["functional"] == 0 and gold["functional"] == 1
        ok &= passed
        print(json.dumps({"task": task.metadata["id"], "valid": passed,
                          "base": base["functional"], "reference": gold["functional"],
                          "hash": task.digest}))
    return ok


def main(argv=None):
    parser = argparse.ArgumentParser(prog="openagentbench")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ["run", "validate-tasks"]:
        p = commands.add_parser(name)
        p.add_argument("--suite", default="v0")
        if name == "run":
            p.add_argument("--task")
            p.add_argument("--model", required=True)
            p.add_argument("--base-url")
            p.add_argument("--output-dir", type=Path, default=Path("runs"))
            p.add_argument("--max-steps", type=int)
            p.add_argument("--timeout", type=float, default=600)
            p.add_argument("--repeat", type=int, default=1)
    for name in ["report", "watch"]:
        p = commands.add_parser(name)
        p.add_argument("--runs-dir", type=Path, default=Path("runs"))
    p = commands.add_parser("replay")
    p.add_argument("run_dir", type=Path)
    args = parser.parse_args(argv)
    if args.command in {"run", "validate-tasks"}:
        tasks = suite_tasks(args.suite)
        if args.command == "validate-tasks":
            return 0 if tasks and validate_tasks(tasks) else 1
        if args.repeat < 1 or args.timeout <= 0 or (args.max_steps is not None and args.max_steps < 1):
            parser.error("repeat, timeout and max-steps must be positive")
        if not (args.model == "mock:reference" or args.model.startswith("local:")):
            parser.error("model must be mock:reference or local:<model-name>")
        if args.task:
            tasks = [t for t in tasks if t.metadata["id"] == args.task]
        if not tasks:
            parser.error("No matching tasks")
        failed = False
        for task in tasks:
            for _ in range(args.repeat):
                result = run(task, args.model, args.output_dir, args.base_url,
                             args.max_steps, args.timeout)
                print(json.dumps(result), flush=True)
                failed |= result["status"] in {"harness_error", "provider_error"}
        return 2 if failed else 0
    if args.command == "replay":
        print(replay(args.run_dir / "trace.jsonl"))
        return 0
    if args.command == "report":
        groups = {}
        for path in args.runs_dir.glob("*/summary.json"):
            summary = json.loads(path.read_text())
            if summary.get("validation_only"):
                continue
            key = (summary["model"], summary["task_hash"])
            groups.setdefault(key, []).append(summary)
        # Keep task hashes separate so changed task versions cannot be blended.
        for (model, digest), attempts in sorted(groups.items()):
            scored = [a for a in attempts if a["scores"] is not None]
            solved = sum(a["scores"]["functional"] == 1 for a in scored)
            print(json.dumps({"model": model, "task": attempts[0]["task_id"],
                              "task_hash": digest, "attempts": len(attempts),
                              "scored": len(scored), "infrastructure_errors": len(attempts)-len(scored),
                              "solved": solved, "pass_at_1": solved/len(scored) if scored else None}))
        if not groups:
            print("No scored model runs. Reference replays are validation only.")
        return 0
    offsets = {}
    try:
        while True:
            for path in sorted(args.runs_dir.glob("*/trace.jsonl")):
                with path.open() as stream:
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

