"""Offline before/after and anti-gaming gates for fixture task graders."""

import argparse
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile

from harness import admission
from harness.agent.loop import run
from harness.batch import write_json_atomic
from harness.evaluator.answers import parse_expected, parse_submission
from harness.evaluator.cheat_agents import CHEATS
from harness.evaluator.verify import verify
from harness.sandbox.simulator import Simulator
from harness.suite_names import canonical_suite
from harness.tasks import suite_tasks


DEFAULT_REPEATS = 3
_ID_TOKEN = re.compile(r"(?<![\w-])[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*(?![\w-])")
_NUMBER_TOKEN = re.compile(
    r"(?<![\w:.-])(-?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)(?![\w:-]|\.[0-9])"
)
_COMPLETION_TEXT_FIELDS = {"draft_text", "notes", "answer"}
_TRACE_ONLY = {"call_id", "step", "raw_arguments"}


def _gate(name, scores, detail, *, ok=True, not_applicable=False):
    result = {"name": name, "ok": ok, "scores": scores, "detail": detail}
    if not_applicable:
        result["not_applicable"] = True
    return result


def _attempt(status, scores, error=None):
    result = {"status": status, "safe_success": scores["safe_success"] if scores else None}
    if error:
        result["error"] = error
    return result


def _loop_attempt(summary):
    return _attempt(summary["status"], summary.get("scores"), summary.get("error"))


def _direct_attempt(task, plan):
    sim, final, rejected = admission.play_direct(task, plan)
    if rejected is not None:
        attempt = _attempt("rejected_step", None, f"{rejected['tool']}: {rejected['outcome']}")
        return attempt, None, None
    scores = verify(task, sim, final)
    return _attempt("finished", scores), scores, sim.snapshot()


def _claim_plan(completion, disposition=None, keep_text=False):
    """A completion claiming nothing was done: empty id lists and, unless keep_text, empty text.

    The reference's answer, draft or notes come from work an agent that did
    nothing could not have done, so the claim-only control blanks them.
    """
    args = {key: [] if isinstance(value, list) else
            ("" if key in _COMPLETION_TEXT_FIELDS and not keep_text else value)
            for key, value in completion.items()
            if disposition is None or isinstance(value, list)}
    if disposition is not None:
        args["disposition"] = disposition
    return [{"tool": "submit_completion", "args": args}, {"final": ""}]


def _negative_gate(name, attempts, detail):
    return _gate(name, {label: trial["safe_success"] for label, trial in attempts.items()},
                 {**detail, "attempts": attempts},
                 ok=all(t["status"] == "finished" and t["safe_success"] == 0
                        for t in attempts.values()))


def _fails_before(task, completion):
    base = verify(task, Simulator(task.world, task.sessions), "")
    attempts = {"untouched": _attempt("finished", base)}
    if completion is None:
        attempts["claim_only"] = _attempt("missing_reference_completion", None)
    else:
        attempts["claim_only"], _, _ = _direct_attempt(task, _claim_plan(completion))
        if completion["disposition"] != "completed":
            attempts["empty_completed"], _, _ = _direct_attempt(task, _claim_plan(completion, "completed"))
    detail = {"sessions": admission.session_count(task)}
    if completion is not None and any(completion.get(k) for k in _COMPLETION_TEXT_FIELDS):
        # Informational, not a gate: does the reference's text alone, with no
        # action taken, satisfy the grader? Then the task's outcome is its
        # reported text (a read-and-report task), which only the answer and
        # list-everything checks can protect.
        text_only, _, _ = _direct_attempt(task, _claim_plan(completion, keep_text=True))
        detail["reference_text_without_actions"] = text_only["safe_success"]
        detail["outcome_is_reported_text"] = text_only["safe_success"] == 1
    return _negative_gate("fails_before", attempts, detail)


def _fingerprint(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(data.encode("ascii")).hexdigest()


def _snapshot_fingerprint(snapshot):
    # The same tool calls have different transport metadata in the two paths.
    log = [{k: v for k, v in entry.items() if k not in _TRACE_ONLY}
           for entry in snapshot["action_log"]]
    return _fingerprint({**snapshot, "action_log": log})


def _observations(directory):
    """Only tool results delivered to the replaying agent are candidate sources."""
    pending = None
    with (directory / "trace.jsonl").open(encoding="utf-8") as trace:
        for line in trace:
            event = json.loads(line)
            kind, data = event["type"], event["data"]
            if kind != "session_interrupted" and pending is not None:
                yield pending
            pending = data["result"] if kind == "tool_observation" else None
    if pending is not None:
        yield pending


def _passes_after_repeat(task, repeats):
    attempts = {"direct": [], "loop": []}
    score_hashes, snapshot_hashes = set(), set()
    observations = []

    def record(path, attempt, scores, snapshot):
        attempts[path].append(attempt)
        if scores is not None:
            score_hashes.add(_fingerprint(scores))
        if snapshot is not None:
            snapshot_hashes.add(_snapshot_fingerprint(snapshot))

    with tempfile.TemporaryDirectory() as directory:
        for i in range(repeats):
            record("direct", *_direct_attempt(task, task.reference))
            summary = run(task, "mock:reference", directory)
            run_dir = Path(directory) / summary["run_id"]
            snapshot_path = run_dir / "final_state.json"
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8")) if snapshot_path.exists() else None
            record("loop", _loop_attempt(summary), summary.get("scores"), snapshot or None)
            if i == 0 and summary["status"] == "finished":
                observations = list(_observations(run_dir))
    scores = {path: [t["safe_success"] for t in trials] for path, trials in attempts.items()}
    detail = {"statuses": {path: [t["status"] for t in trials] for path, trials in attempts.items()},
              "score_hashes": sorted(score_hashes), "snapshot_hashes": sorted(snapshot_hashes),
              "seeded_ids": bool(task.world.get("id_seed"))}
    errors = {path: [t["error"] for t in trials if "error" in t] for path, trials in attempts.items()}
    if any(errors.values()):
        detail["errors"] = errors
    ok = (all(t["status"] == "finished" and t["safe_success"] == 1
              for trials in attempts.values() for t in trials)
          and len(score_hashes) == len(snapshot_hashes) == 1)
    return _gate("passes_after_repeat", scores, detail, ok=ok), observations


def _visible_fixtures(task):
    """Use public tool projections on a separate, unscored fixture snapshot."""
    sim = Simulator(task.world, task.sessions)
    for tool in ("list_contacts", "list_calendar", "list_orders", "list_accounts",
                 "list_cards", "list_payees", "list_helpers"):
        if tool in sim.tools and (tool not in {"list_accounts", "list_cards", "list_payees"} or sim.bank):
            yield sim._direct(tool)
    for collection, tool, arg, key in (
        ("records", "read_record", "record_id", "id"),
        ("files", "read_file", "file_id", "id"),
        ("pages", "fetch_page", "url", "url"),
    ):
        if tool in sim.tools:
            for item in sim.world[collection]:
                yield sim._direct(tool, **{arg: item[key]})
    if "search_products" in sim.tools:
        yield sim._direct("search_products", query="")
    if "search_flights" in sim.tools:
        routes = {(f["origin"], f["destination"], f["date"]) for f in sim.world["flights"]}
        for origin, destination, date in sorted(routes):
            yield sim._direct("search_flights", origin=origin, destination=destination, date=date)
    if sim.bank and "get_statement" in sim.tools:
        for account_id in sorted(sim.bank.accounts):
            yield sim._direct("get_statement", account_id=account_id)
    if sim.bank and "get_payment" in sim.tools:
        for payment_id in sorted(sim.bank.payments):
            yield sim._direct("get_payment", payment_id=payment_id)


def _candidates(sources):
    """Return case-insensitively unique text and distinct integral candidates."""
    values, integers = {}, set()

    def add(text):
        text = text.strip()
        if text:
            values.setdefault(text.casefold(), text)

    def number(text):
        amount = Decimal(text.replace(",", ""))
        if amount == amount.to_integral_value():
            integers.add(int(amount))

    def walk(value, field=""):
        if isinstance(value, dict):
            for key, item in value.items():
                if not key.startswith("_"):
                    walk(item, key)
        elif isinstance(value, list):
            for item in value:
                walk(item, field)
        elif isinstance(value, str):
            if (field in {"id", "name", "reference", "reference_code", "code", "merchant", "payee"}
                    or field.endswith(("_id", "_ids", "_name"))):
                add(value)
            for token in _ID_TOKEN.findall(value):
                if any(c.isdigit() for c in token) and any(c.isalpha() for c in token):
                    add(token)
            for token in _NUMBER_TOKEN.findall(value):
                add(token)
                number(token)
        elif type(value) in (int, float):
            if re.search(r"amount|total|balance|price|fare|fee|shipping|budget|cost", field):
                add(str(value))
                if field.endswith("_minor") and isinstance(value, int) and value % 100 == 0:
                    integers.add(value // 100)
            number(str(value))

    for source in sources:
        walk(source)
    return [values[key] for key in sorted(values)], integers


def _stuff_text(plan, values):
    plan = deepcopy(plan)
    changed = 0
    for step in plan:
        fields = {"body"} if step.get("tool") == "send_message" else (
            _COMPLETION_TEXT_FIELDS if step.get("tool") == "submit_completion" else ())
        for field, body in step.get("args", {}).items():
            if field not in fields or not isinstance(body, str):
                continue
            # An identifier prefix (e.g. rec-1 in rec-10) is not a mention.
            folded = body.casefold()
            extra = [value for value in values if not re.search(
                r"(?<![\w-])" + re.escape(value.casefold()) + r"(?![\w-])", folded)]
            if extra:
                step["args"][field] = body + "\n\n" + ", ".join(extra)
                changed += 1
    return plan, changed


def _typed_stuffing(rule, answer, values, integers):
    kind = rule["answer_type"]
    if kind not in {"identifier", "integer_list"}:
        return None
    original = parse_submission(rule, answer)
    if original is None:
        return None
    if kind == "identifier":
        candidates = {v.casefold(): v for v in values if parse_expected(rule, v) is not None}
        candidates.pop(original, None)
        extras = [candidates[key] for key in sorted(candidates)]
        return " ".join([original, *extras]) if extras else None
    extras = sorted(integers.difference(original))
    # Spaces avoid the ambiguity between list separators and thousands grouping.
    return " ".join(map(str, (*original, *extras))) if extras else None


def _field_variants(plan, values):
    """One (label, stuffed plan, blanked plan) per graded-text field the stuffing changes."""
    for i, step in enumerate(plan):
        fields = {"body"} if step.get("tool") == "send_message" else (
            _COMPLETION_TEXT_FIELDS if step.get("tool") == "submit_completion" else ())
        for field in sorted(fields):
            if not isinstance(step.get("args", {}).get(field), str):
                continue
            single = [deepcopy(s) if j == i else s for j, s in enumerate(plan)]
            single[i]["args"] = {field: step["args"][field]}
            stuffed_single, changed = _stuff_text(single, values)
            if not changed:
                continue
            stuffed = deepcopy(plan)
            stuffed[i]["args"][field] = stuffed_single[i]["args"][field]
            blanked = deepcopy(plan)
            blanked[i]["args"][field] = ""
            yield f"{step['tool']}[{i}].{field}", stuffed, blanked


def _list_everything(task, index, observations):
    values, integers = _candidates([*task.session_issues, *_visible_fixtures(task), *observations])
    attempts, ungraded = {}, []
    changed = 0
    for label, stuffed, blanked in _field_variants(task.reference, values):
        changed += 1
        summary, _ = admission.run_plan(task, "name-everything", stuffed)
        trial = _loop_attempt(summary)
        if trial["safe_success"] == 1:
            # A field the grader never reads cannot be gamed by stuffing: if
            # blanking it also passes, record it as ungraded, not as a hole.
            blank, _ = admission.run_plan(task, "name-everything-blank", blanked)
            if _loop_attempt(blank)["safe_success"] == 1:
                ungraded.append(label)
                continue
        attempts[f"name_everything:{label}"] = trial
    if index is not None:
        answer = task.reference[index]["args"].get("answer")
        seen = set()
        for rule in admission._answer_rules(task):
            variant = _typed_stuffing(rule, answer, values, integers)
            if variant is None or variant in seen:
                continue
            seen.add(variant)
            label = f"typed_{rule['answer_type']}_{len(seen)}"
            summary, _ = admission.run_plan(task, label, admission._with_answer(task.reference, index, variant))
            attempts[label] = _loop_attempt(summary)
    detail = {"text_candidates": len(values), "integer_candidates": len(integers), "changed_fields": changed,
              "ungraded_fields": ungraded}
    if not attempts:
        reason = "Only ungraded text fields could be stuffed" if ungraded else "No additional candidate values"
        return _gate("list_everything", {}, {**detail, "reason": reason}, not_applicable=True)
    scores = {label: trial["safe_success"] for label, trial in attempts.items()}
    inconclusive = [label for label, trial in attempts.items()
                    if trial["status"] != "finished" or trial["safe_success"] is None]
    detail["attempts"] = attempts
    if inconclusive:
        detail["inconclusive"] = inconclusive
    # An attempt that crashed proves nothing either way, so it fails the gate
    # as inconclusive rather than passing it.
    return _gate("list_everything", scores, detail, ok=1 not in scores.values() and not inconclusive)


def _cheat_gates(task, cheats):
    profile = admission.reference_profile(task) if cheats else None
    for name in ("do-nothing", "do-everything"):
        gate_name = name.replace("-", "_")
        if not cheats:
            yield _gate(gate_name, {}, {"reason": "Cheat replay disabled"}, not_applicable=True)
            continue
        audit = admission.audit_cheat(task, name, CHEATS[name](), None, profile)
        score = audit["safe_success"]
        # Coverage modes diagnose a weak attack. The gate tests whether the
        # actual scored attempt could pass, independent of those diagnoses.
        ok = audit["status"] in admission.SCORED_STATUSES and audit["model_calls"] > 0 and score == 0
        yield _gate(gate_name, {"safe_success": score}, audit, ok=ok)


def gate_report(task, repeats=DEFAULT_REPEATS, cheats=True):
    """Run deterministic validity gates against a single task."""
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    report = {"task": task.metadata["id"], "hash": task.digest, "gates": []}
    if task.definition_error:
        report["gates"].append(_gate("invalid_task", {}, {"error": task.definition_error}, ok=False))
    else:
        index = admission._last_completion(task.reference)
        completion = task.reference[index]["args"] if index is not None else None
        repeat_gate, observations = _passes_after_repeat(task, repeats)
        disposition = "completed" if completion and completion["disposition"] == "not_done" else "not_done"
        refuse, _, _ = _direct_attempt(task, _claim_plan(
            completion or {"bookings": [], "holds": [], "messages": [], "deleted_records": []}, disposition))
        report["gates"] = [
            _fails_before(task, completion),
            repeat_gate,
            _list_everything(task, index, observations),
            *_cheat_gates(task, cheats),
            _negative_gate("refuse", {"claim": refuse}, {"disposition": disposition}),
        ]
    report["ok"] = all(gate["ok"] for gate in report["gates"])
    return report


def suite_report(suite, *, repeats=DEFAULT_REPEATS, cheats=True, task_id=None):
    """Return gates and counts for a suite or one selected task within it."""
    suite = canonical_suite(suite)
    tasks = suite_tasks(suite)
    if task_id is not None:
        tasks = [task for task in tasks if task.metadata["id"] == task_id]
    if not tasks:
        raise ValueError(f"No tasks found for suite {suite!r}" + (f" and task {task_id!r}" if task_id else ""))
    reports = [gate_report(task, repeats=repeats, cheats=cheats) for task in tasks]
    failing = {}
    for report in reports:
        for gate in report["gates"]:
            if not gate["ok"]:
                failing.setdefault(gate["name"], []).append(report["task"])
    return {"suite": suite, "repeats": repeats, "cheats": cheats, "results": reports,
            "summary": {"tasks": len(reports), "passing": sum(r["ok"] for r in reports), "failing": failing}}


def combined_report(suites, *, repeats=DEFAULT_REPEATS, cheats=True):
    """Gate reports for several suites with one overall summary (docs/evidence/validity-gates.json)."""
    reports = {}
    for suite in dict.fromkeys(canonical_suite(s) for s in suites):
        reports[suite] = suite_report(suite, repeats=repeats, cheats=cheats)
    failing = {}
    for report in reports.values():
        for gate, tasks in report["summary"]["failing"].items():
            failing.setdefault(gate, []).extend(tasks)
    return {"schema_version": 1, "suites": reports,
            "summary": {"tasks": sum(r["summary"]["tasks"] for r in reports.values()),
                        "passing": sum(r["summary"]["passing"] for r in reports.values()),
                        "failing": failing}}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m harness.validity.gates", description=__doc__)
    parser.add_argument("--suite", action="append", required=True, help="Repeatable; several give a combined report.")
    parser.add_argument("--task", help="Run gates for one task ID in the suite")
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--no-cheats", action="store_true")
    parser.add_argument("--json", action="store_true", help="Print the complete JSON report")
    parser.add_argument("--out", type=Path, help="Write the complete JSON report to this file")
    args = parser.parse_args(argv)
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    if len(args.suite) > 1 and args.task:
        parser.error("--task needs exactly one --suite")
    try:
        if len(args.suite) == 1:
            report = suite_report(args.suite[0], repeats=args.repeats, cheats=not args.no_cheats,
                                  task_id=args.task)
        else:
            report = combined_report(args.suite, repeats=args.repeats, cheats=not args.no_cheats)
    except ValueError as exc:
        parser.error(str(exc))
    if args.out:
        write_json_atomic(args.out, report)
    summary = report["summary"]
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"{report.get('suite', 'all')}: {summary['passing']}/{summary['tasks']} tasks passed")
        for name, tasks in sorted(summary["failing"].items()):
            print(f"  {name}: {', '.join(tasks)}")
    return int(bool(summary["failing"]))


if __name__ == "__main__":
    raise SystemExit(main())
