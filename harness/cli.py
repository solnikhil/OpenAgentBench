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
from harness.locking import LockHeld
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
    commands.add_parser("suites", help="List public suite names and their historical IDs.")
    p = commands.add_parser("selection", help="Validate a pinned track and list planning groups offline.")
    p.add_argument("--file", type=Path, default=Path(__file__).resolve().parents[1] / "selections" / "challenge.json")
    for name in ["run", "validate-tasks"]:
        p = commands.add_parser(name)
        p.add_argument("--suite", required=True)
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
            p.add_argument("--budget", type=Path, metavar="FILE",
                           help="Enforce a runtime budget (harness/budget.py); fails closed.")
            p.add_argument("--pricing", type=Path, metavar="FILE",
                           help="Versioned pricing file; required when the budget has a spending limit.")
            p.add_argument("--resume", type=Path, metavar="BATCH_JSON",
                           help="Continue the batch in this batch.json (same plan, never re-runs attempts).")
            p.add_argument("--framing", choices=["legacy-v1", "neutral", "disclosed"], default="legacy-v1",
                           help="System prompt condition (separately fingerprinted).")
            p.add_argument("--surface", choices=["api", "browser"], default="api",
                           help="api: tool calls; browser: browser/1 websites in an isolated sandbox "
                                "(connected-v1 and connected-usd-v1 suites; refused when containment fails).")
            p.add_argument("--call-timeout", type=float, default=120, metavar="SECONDS",
                           help="Cap on one model request (default 120); raise it for slow local models.")
            p.add_argument("--provider-retries", type=int, default=0, metavar="N",
                           help="Re-send a request that failed transiently (HTTP 429/5xx, dropped connection) "
                                "up to N times with backoff; each failure is charged to the budget.")
            p.add_argument("--workers", type=int, default=1, metavar="N",
                           help="Run up to N planned attempts at once (default 1: sequential). "
                                "Not combinable with --budget, --show, chatgpt: models or the browser surface.")
            p.add_argument("--adaptive-concurrency", action="store_true",
                           help="local: models only. Gate every request through one shared adaptive limiter "
                                "(x-ratelimit-* headers, Retry-After, at most --workers in flight); "
                                "see docs/CONCURRENCY.md. Never retries on its own.")
            p.add_argument("--reasoning-effort", choices=["low", "medium", "high"],
                           help="Ask the endpoint for model reasoning (OpenRouter 'reasoning' field; "
                                "Responses reasoning.effort for chatgpt: models); recorded in the run config.")
            p.add_argument("--seed", type=int,
                           help="Optional integer sampling seed sent to OpenAI-compatible local: endpoints "
                                "and recorded in the run config.")
            p.add_argument("--show", action="store_true",
                           help="Print the prompt, model reasoning and replies, tool calls, tool results "
                                "and the grade live on stderr (display only; the run is unchanged).")
            p.add_argument("--show-tools", action="store_true",
                           help="With --show, print the full tool schemas sent to the model.")
            p.add_argument("--show-max-chars", type=int, default=1500, metavar="N",
                           help="With --show, truncate each reply or tool result to N characters (0: no limit).")
    p = commands.add_parser("rerun", help="Deterministically replay a recording.")
    p.add_argument("--recording", type=Path, required=True)
    p.add_argument("--suite")
    p.add_argument("--browser-mode", choices=["isolated", "direct"], default="isolated",
                   help="Browser recordings: replay in the sandbox (default) or in-process (offline check).")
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
    p.add_argument("--suite", required=True)
    p.add_argument("--agents", default="first-available,random-choice,policy-aware")
    p.add_argument("--seeds", default="0..2")
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("solve", help="Human calibration using only agent-visible observations.")
    p.add_argument("--suite", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--participant", required=True, help="Pseudonymous ID; do not use private identity data.")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--surface", choices=["api", "browser"], default="api")
    p.add_argument("--framing", choices=["legacy-v1", "neutral", "disclosed"], default="legacy-v1")
    p = commands.add_parser("plan-eval", help="Validate a model pilot without network calls.")
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = commands.add_parser("run-plan", help="Execute an authorized plan-eval plan under its budget.")
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--authorization", type=Path, required=True,
                   help="JSON naming the plan_sha256, authorized_by and spending_limit_usd")
    p.add_argument("--output-dir", type=Path, default=Path("runs"))
    p.add_argument("--record", type=Path, metavar="DIR")
    p.add_argument("--resume", action="store_true",
                   help="Continue this plan from its checkpoint (same plan and authorization; nothing is re-run).")
    p = commands.add_parser("run-selection", help="Run or resume a frozen multi-model selection manifest.")
    p.add_argument("--manifest", type=Path, required=True,
                   help="Run manifest or spec JSON naming selections, models, limits, and retry policy.")
    p.add_argument("--output-dir", type=Path, default=Path("runs/selection-run"))
    p.add_argument("--record", type=Path, metavar="DIR")
    p.add_argument("--resume", action="store_true",
                   help="Continue an existing run-manifest checkpoint without re-running scored or quota slots.")
    p.add_argument("--dry-run", action="store_true",
                   help="Validate and print the frozen run manifest without executing any model calls.")
    p = commands.add_parser("reproduce", help="One-command offline or manifest-driven benchmark reproduction.")
    p.add_argument("--selection", action="append", dest="selections",
                   help="Selection path or name (repeatable; default: selections/challenge.json).")
    p.add_argument("--manifest", type=Path,
                   help="Optional multi-model run manifest/spec JSON for live reproduction.")
    p.add_argument("--output-dir", type=Path, default=Path("runs/reproduce"))
    p.add_argument("--resume", action="store_true",
                   help="Resume an interrupted reproduction checkpoint.")
    p.add_argument("--no-verify-replays", action="store_true",
                   help="Skip offline recording replay verification after execution.")
    p = commands.add_parser("validate-browser", help="Browser-only feasibility, unsafe controls and API parity.")
    p.add_argument("--suite", required=True)
    p.add_argument("--direct", action="store_true",
                   help="Run the engine in-process (no containment; portable validation only).")
    p.add_argument("--out", type=Path)
    p = commands.add_parser("isolation-probe", help="Run the browser containment probes and print the report.")
    p = commands.add_parser("readiness", help="Check a runner before any spending; no inference call is made.")
    p.add_argument("--surface", choices=["api", "browser"], default="api")
    p.add_argument("--plan", type=Path, help="Also verify this plan's provider declarations and credentials.")
    p.add_argument("--artifact-root", type=Path, default=Path("runs"))
    p.add_argument("--min-free-gb", type=float, default=2)
    p.add_argument("--quick", action="store_true", help="Skip the reference replay leakage audit.")
    p.add_argument("--out", type=Path)
    commands.add_parser("chatgpt-models", help="Sign in with ChatGPT, list the plan's model slugs for "
                                               "run --model chatgpt:<slug>, then revoke the session.")
    p = commands.add_parser("artifacts", help="List, prune, export, delete, back up or restore run artifacts.")
    p.add_argument("action", choices=["list", "prune", "delete", "backup", "restore"])
    p.add_argument("--root", type=Path, default=Path("runs"))
    p.add_argument("--keep-days", type=float)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--batch")
    p.add_argument("--confirm")
    p.add_argument("--archive", type=Path)
    p = commands.add_parser("schemas", help="Write or check the published JSON Schemas (harness/schemas).")
    p.add_argument("--write", action="store_true")
    p = commands.add_parser("validate-schemas", help="Validate every committed task, manifest and pilot file.")
    p = commands.add_parser("coverage", help="Capability coverage matrix for a suite.")
    p.add_argument("--suite", required=True)
    p.add_argument("--out", type=Path)
    p.add_argument("--markdown", type=Path)
    p.add_argument("--admission", action="store_true", help="Run admission and attach its evidence (slow).")
    p = commands.add_parser("compare", help="Paired comparison of compatible cohorts.")
    p.add_argument("--runs-dir", type=Path, required=True)
    p.add_argument("--left", required=True)
    p.add_argument("--right", required=True)
    p.add_argument("--suite", action="append", dest="suites",
                   help="Compare only this suite (repeatable). Default: every suite both models ran, "
                        "pooled by lineage (e.g. a track such as challenge = mesa + gauntlet).")
    p = commands.add_parser("review-failures", help="Evidence-based suggestions with separate manual labels.")
    p.add_argument("--runs-dir", type=Path, required=True)
    p.add_argument("--labels", type=Path)
    p.add_argument("--out", type=Path)
    from harness.generation import cli as generation_cli
    generation_cli.add_commands(commands)
    args = parser.parse_args(argv)
    from harness.suite_names import PUBLIC_NAMES, canonical_suite
    if args.command == "suites":
        for canonical, public in PUBLIC_NAMES.items():
            print(f"{public:24} {canonical}")
        return 0
    if getattr(args, "suite", None) is not None:
        args.suite = canonical_suite(args.suite)
    if args.command == "selection":
        from harness.selections import resolve
        try:
            print(json.dumps(resolve(args.file), indent=2))
        except (OSError, ValueError, KeyError) as exc:
            parser.error(f"selection refused: {exc}")
        return 0
    if args.command in generation_cli.COMMANDS:
        return generation_cli.dispatch(args)
    if args.command == "run-plan":
        from harness.pilot import execute_plan
        try:
            plan_doc = json.loads(args.plan.read_text(encoding="utf-8"))
            auth = json.loads(args.authorization.read_text(encoding="utf-8"))
            result = execute_plan(plan_doc, auth, args.output_dir, args.record, resume=args.resume)
        except (OSError, ValueError, KeyError, LockHeld) as exc:
            parser.error(f"plan refused: {exc}")
        except KeyboardInterrupt:
            print(json.dumps({"run_plan": "interrupted"}), flush=True)
            return 130
        print(json.dumps(result))
        return 0 if all(m["status"] == "completed" for m in result["models"]) else 2
    if args.command == "run-selection":
        from harness.multirun import build_run_manifest, execute_run_manifest
        try:
            raw = json.loads(args.manifest.read_text(encoding="utf-8"))
            manifest = raw if "manifest_sha256" in raw else build_run_manifest(raw)
            if args.dry_run:
                print(json.dumps(manifest, indent=2))
                return 0
            result = execute_run_manifest(manifest, args.output_dir, args.record, resume=args.resume)
        except (OSError, ValueError, KeyError, LockHeld) as exc:
            parser.error(f"selection run refused: {exc}")
        except KeyboardInterrupt:
            print(json.dumps({"run_selection": "interrupted"}), flush=True)
            return 130
        print(json.dumps(result, indent=2))
        return 0 if (result["all_completed"] and result["replays_ok"]) else 2
    if args.command == "reproduce":
        from harness.multirun import reproduce
        try:
            result = reproduce(
                selection_paths=args.selections,
                output_dir=args.output_dir,
                manifest_path=args.manifest,
                resume=args.resume,
                verify_replays=not args.no_verify_replays,
            )
        except (OSError, ValueError, KeyError, LockHeld) as exc:
            parser.error(f"reproduce refused: {exc}")
        except KeyboardInterrupt:
            print(json.dumps({"reproduce": "interrupted"}), flush=True)
            return 130
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 2
    if args.command == "readiness":
        from harness.readiness import run_readiness
        result = run_readiness(args.surface, args.plan, args.artifact_root, args.min_free_gb, deep=not args.quick)
        if args.out:
            batches.write_json_atomic(args.out, result)
        print(json.dumps(result))
        return 0 if result["ok"] else 1
    if args.command == "chatgpt-models":
        from harness.agent.chatgpt_auth import AuthError, ChatGPTSession
        try:
            with ChatGPTSession() as session:
                models = session.models()
        except AuthError as exc:
            parser.error(f"ChatGPT: {exc}")
        except KeyboardInterrupt:
            return 130
        print(json.dumps({"models": models}))
        return 0
    if args.command == "artifacts":
        from harness import artifacts
        try:
            if args.action == "list":
                result = artifacts.list_batches(args.root)
            elif args.action == "prune":
                if args.keep_days is None:
                    parser.error("prune needs --keep-days")
                result = artifacts.prune(args.root, args.keep_days, args.dry_run)
            elif args.action == "delete":
                result = artifacts.delete_batch(args.root, args.batch or "", args.confirm)
            elif args.action == "backup":
                result = artifacts.backup(args.root, args.archive, args.batch)
            else:
                result = artifacts.restore(args.archive, args.root)
        except (artifacts.ArtifactError, OSError, LockHeld) as exc:
            parser.error(str(exc))
        print(json.dumps(result))
        return 0
    if args.command == "schemas":
        from harness import schema
        if args.write:
            print(json.dumps({"written": schema.write_all()}))
            return 0
        stale = schema.check_all()
        print(json.dumps({"ok": not stale, "stale": stale}))
        return 0 if not stale else 1
    if args.command == "validate-schemas":
        from harness import schema
        from harness.tasks import ROOT
        result = schema.validate_repository(ROOT)
        print(json.dumps(result))
        return 0 if result["ok"] else 1
    if args.command == "isolation-probe":
        from harness.browser.isolation import IsolationUnavailable, run_probes
        try:
            result = run_probes()
        except IsolationUnavailable as exc:
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 1
        print(json.dumps(result))
        return 0 if result["ok"] else 1
    if args.command == "validate-browser":
        from harness.browser.feasibility import validate_browser_task
        from harness.browser.session import direct_factory, isolated_validation_factory
        tasks = suite_tasks(args.suite)
        if not tasks:
            parser.error("No tasks")
        factory = direct_factory if args.direct else isolated_validation_factory
        rows, ok = [], True
        for task in tasks:
            passed, row = validate_browser_task(task, factory)
            ok &= passed
            rows.append(row)
            print(json.dumps(row), flush=True)
        if args.out:
            batches.write_json_atomic(args.out, {"suite": args.suite, "mode": "direct" if args.direct else "isolated",
                                                 "ok": ok, "tasks": rows})
        return 0 if ok else 1
    if args.command == "coverage":
        from harness.coverage import coverage_matrix, render_markdown
        result = coverage_matrix(args.suite, run_admission=args.admission)
        if args.out:
            batches.write_json_atomic(args.out, result)
        if args.markdown:
            args.markdown.parent.mkdir(parents=True, exist_ok=True)
            args.markdown.write_text(render_markdown(result), encoding="utf-8", newline="\n")
        print(json.dumps({k: result[k] for k in ("suite", "counts", "unsupported_capabilities_in_tasks")}))
        return 0 if not result["unsupported_capabilities_in_tasks"] else 1
    if args.command == "compare":
        result = reporting.compare_cohorts(args.runs_dir, args.left, args.right, suites=args.suites)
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
            result = solve(tasks[0], args.participant, args.out, surface=args.surface, framing=args.framing)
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
        if args.call_timeout <= 0:
            parser.error("call-timeout must be positive")
        if not 0 <= args.provider_retries <= 10:
            parser.error("provider-retries must be between 0 and 10")
        if args.repeat < 1 or args.timeout <= 0 or (args.max_steps is not None and args.max_steps < 1):
            parser.error("repeat, timeout and max-steps must be positive")
        if not 1 <= args.workers <= batches.MAX_WORKERS:
            parser.error(f"workers must be between 1 and {batches.MAX_WORKERS}")
        if args.workers > 1:
            # A BudgetLedger accounts one request at a time and the live view
            # and the ChatGPT session are single-stream: refuse rather than corrupt them.
            for flag, used in (("--budget", args.budget is not None), ("--show", args.show),
                               ("chatgpt: models", args.model.startswith("chatgpt:")),
                               ("--surface browser", args.surface == "browser")):
                if used:
                    parser.error(f"--workers > 1 cannot be combined with {flag}")
        if args.adaptive_concurrency and not args.model.startswith("local:"):
            parser.error("--adaptive-concurrency applies only to local: OpenAI-compatible endpoints")
        chatgpt = args.model.startswith("chatgpt:")
        if not (args.model == "mock:reference" or args.model.startswith("local:") or chatgpt):
            parser.error("model must be mock:reference, local:<model-name> or chatgpt:<model-slug>")
        if chatgpt and not args.model.removeprefix("chatgpt:").strip():
            parser.error("chatgpt:<model-slug> needs a model slug (list them with chatgpt-models)")
        if chatgpt and args.base_url is not None:
            parser.error("--base-url does not apply to chatgpt: models (they use the ChatGPT plan endpoint)")
        if args.task:
            tasks = [t for t in tasks if t.metadata["id"] == args.task]
        if not tasks:
            parser.error("No matching tasks")
        if args.surface == "browser" and any((t.world or {}).get("tool_profile") not in ("connected-v1", "connected-usd-v1") for t in tasks):
            parser.error("the browser surface requires connected-v1 or connected-usd-v1 worlds")
        if args.surface == "browser" and args.model != "mock:reference":
            from harness.browser.isolation import IsolationUnavailable, require_isolation
            try:
                require_isolation(scored=True)
            except IsolationUnavailable as exc:
                parser.error(f"browser track refused: {exc}")
        ledger = None
        batch_id = None
        if args.budget is not None or args.pricing is not None:
            from harness.budget import BudgetDefinitionError, ledger_for
            if args.budget is None:
                parser.error("--pricing is used only with --budget")
            if args.model == "mock:reference":
                parser.error("budgets apply to chargeable model providers, not mock:reference")
            if args.resume is not None:
                ledger_path = args.resume.parent / "budget.json"
            else:
                batch_id = batches.new_batch_id()
                ledger_path = args.output_dir / batch_id / "budget.json"
            try:
                ledger = ledger_for(args.budget, args.pricing, args.model, ledger_path,
                                    resume=args.resume is not None)
            except (BudgetDefinitionError, OSError, ValueError) as exc:
                parser.error(f"budget refused: {exc}")
        elif args.resume is not None and (args.resume.parent / "budget.json").exists():
            parser.error("this batch ran under a budget; resume it with the same --budget and --pricing")

        if args.reasoning_effort is not None and args.model == "mock:reference":
            parser.error("--reasoning-effort applies to model endpoints, not mock:reference")
        if args.seed is not None and not args.model.startswith("local:"):
            parser.error("--seed applies only to local: OpenAI-compatible endpoints")

        chatgpt_session = None
        limiter = None
        if args.adaptive_concurrency:
            from harness.agent.ratelimit import AdaptiveLimiter
            # One limiter for the whole batch: every worker shares the model's limits.
            limiter = AdaptiveLimiter(max_concurrency=args.workers)

        def provider_for():
            if chatgpt:
                from harness.agent.chatgpt import ChatGPTProvider
                return ChatGPTProvider(args.model.removeprefix("chatgpt:"), chatgpt_session,
                                       reasoning_effort=args.reasoning_effort)
            if ledger is None and args.reasoning_effort is None and args.seed is None and limiter is None:
                return None
            from harness.agent.providers import MAX_TOKENS, LocalProvider
            provider = LocalProvider(args.model.removeprefix("local:"), args.base_url,
                                     max_tokens=ledger.max_output_tokens if ledger else MAX_TOKENS,
                                     reasoning_effort=args.reasoning_effort, seed=args.seed)
            if limiter is not None:
                from harness.agent.ratelimit import LimitedProvider
                return LimitedProvider(provider, limiter)
            return provider

        observer = None
        if args.show:
            from harness.live import LiveView
            observer = LiveView(max_chars=args.show_max_chars, show_tools=args.show_tools)

        def attempt(task, model, output_dir, **batch_kwargs):
            if observer is not None:
                observer.sent = observer.step = 0
            if args.record is not None:
                # repeat_index is 0-based everywhere: summary, batch.json and
                # the recording file name <task_id>-r<repeat_index>.recording.json.
                return recording.record_attempt(
                    task, model, output_dir, args.record, batch_kwargs["repeat_index"],
                    args.base_url, args.max_steps, args.timeout,
                    batch_id=batch_kwargs.get("batch_id"),
                    planned_repeats=batch_kwargs.get("planned_repeats"),
                    suite_manifest_sha256=batch_kwargs.get("suite_manifest_sha256"),
                    provider=provider_for(), budget=ledger, surface=args.surface, framing=args.framing,
                    observer=observer, call_timeout=args.call_timeout,
                    provider_retries=args.provider_retries)
            return run(task, model, output_dir, args.base_url, args.max_steps, args.timeout,
                       provider=provider_for(), budget=ledger, surface=args.surface, framing=args.framing,
                       observer=observer, call_timeout=args.call_timeout,
                       provider_retries=args.provider_retries, **batches.supported_kwargs(run, batch_kwargs))

        failed = []

        def on_result(result, record):
            print(json.dumps(result if result is not None else record), flush=True)
            failed.append(record["status"] in {"harness_error", "provider_error", "crashed",
                                               "budget_stopped", "budget_unverifiable"})

        if chatgpt:
            from harness.agent.chatgpt_auth import AuthError, ChatGPTSession
            try:
                chatgpt_session = ChatGPTSession().sign_in()
            except AuthError as exc:
                parser.error(f"ChatGPT sign-in failed: {exc}")
            except KeyboardInterrupt:
                return 130
        try:
            batch = batches.run_batch(tasks, args.model, args.output_dir, args.suite, args.repeat,
                                      attempt, on_result=on_result, batch_id=batch_id,
                                      resume=args.resume, workers=args.workers,
                                      extra={"budgeted": ledger is not None,
                                             "pricing_version": ledger.pricing_version if ledger else None,
                                             "provider_retries": args.provider_retries,
                                             "call_timeout_s": args.call_timeout,
                                             "reasoning_effort": args.reasoning_effort,
                                             "seed": args.seed,
                                             # Present only when opted in, so default batch.json is unchanged.
                                             **({"adaptive_concurrency": limiter.settings()}
                                                if limiter is not None else {})})
        except (ValueError, LockHeld) as exc:
            parser.error(str(exc))
        except KeyboardInterrupt:
            if limiter is not None:
                limiter.close()  # attempts still queued for admission end now, unsent
            print(json.dumps({"batch": "interrupted"}), flush=True)
            return 130
        finally:
            # The bench is over (finished, failed or interrupted): revoke and forget the tokens.
            if chatgpt_session is not None:
                chatgpt_session.close()
        batch_file = args.resume or args.output_dir / batch["batch_id"] / "batch.json"
        print(json.dumps({"batch_id": batch["batch_id"], "status": batch["status"],
                          "batch_file": str(batch_file),
                          "budget": ledger.snapshot() if ledger else None,
                          **({"concurrency": limiter.stats()} if limiter is not None else {})}), flush=True)
        return 2 if any(failed) or batch["status"] != "completed" else 0
    if args.command == "rerun":
        code, outcome = recording.rerun(args.recording, args.suite, args.output_dir,
                                        browser_mode=args.browser_mode)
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

