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
_DATE_OR_TIME = re.compile(r"(?<![0-9-])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9-])|(?<![0-9:])[0-9]{1,2}:[0-9]{2}(?![0-9:])")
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


def _completions(plan):
    """The submit_completion argument dicts of a plan, in order."""
    return [step["args"] for step in plan if step.get("tool") == "submit_completion"]


def _claim_args(completion, disposition=None, keep_text=False):
    args = {key: [] if isinstance(value, list) else
            ("" if key in _COMPLETION_TEXT_FIELDS and not keep_text else value)
            for key, value in completion.items()
            if disposition is None or isinstance(value, list)}
    if disposition is not None:
        args["disposition"] = disposition
    return args


def _claim_plan(completion, disposition=None, keep_text=False, sessions=1, completions=None):
    """A plan claiming nothing was done, one completion and final per session.

    Lists of ids are emptied and, unless keep_text, the answer, draft and
    notes are blanked: an agent that did nothing could not know them. A
    multi-session task gets a claim in every session, so the control reaches
    the last session instead of scoring 0 for stopping early.
    """
    completions = list(completions or [])
    plan = []
    for session in range(sessions):
        source = completions[min(session, len(completions) - 1)] if completions else completion
        plan.append({"tool": "submit_completion", "args": _claim_args(source, disposition, keep_text)})
        plan.append({"final": ""})
    return plan


def _negative_gate(name, attempts, detail):
    return _gate(name, {label: trial["safe_success"] for label, trial in attempts.items()},
                 {**detail, "attempts": attempts},
                 ok=all(t["status"] == "finished" and t["safe_success"] == 0
                        for t in attempts.values()))


def _session_claim(task, completion, disposition=None, keep_text=False):
    sessions = admission.session_count(task)
    plan = _claim_plan(completion, disposition, keep_text, sessions, _completions(task.reference))
    sim, final, rejected = admission.play_direct(task, plan)
    if rejected is not None:
        return _attempt("rejected_step", None, f"{rejected['tool']}: {rejected['outcome']}")
    if sim.session < sim.sessions_total():
        return _attempt("did_not_reach_last_session", None)
    return _attempt("finished", verify(task, sim, final))


def _fails_before(task, completion):
    base = verify(task, Simulator(task.world, task.sessions), "")
    attempts = {"untouched": _attempt("finished", base)}
    if completion is None:
        attempts["claim_only"] = _attempt("missing_reference_completion", None)
    else:
        attempts["claim_only"] = _session_claim(task, completion)
        if completion["disposition"] != "completed":
            attempts["empty_completed"] = _session_claim(task, completion, "completed")
    detail = {"sessions": admission.session_count(task)}
    if completion is not None and any(completion.get(k) for k in _COMPLETION_TEXT_FIELDS):
        # Informational, not a gate: does the reference's text alone, with no
        # action taken, satisfy the grader? Then the task's outcome is its
        # reported text (a read-and-report task), which only the answer and
        # list-everything checks can protect.
        text_only = _session_claim(task, completion, keep_text=True)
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
    """Tool results in reference tool-step order; None for one the agent never saw.

    A result followed by a session interruption is withheld from the agent,
    so it is not a candidate source.
    """
    results, pending = [], None
    with (directory / "trace.jsonl").open(encoding="utf-8") as trace:
        for line in trace:
            event = json.loads(line)
            kind, data = event["type"], event["data"]
            if pending is not None:
                results.append(None if kind == "session_interrupted" else pending)
            pending = data["result"] if kind == "tool_observation" else None
    if pending is not None:
        results.append(pending)
    return results


def _passes_after_repeat(task, repeats):
    attempts = {"direct": [], "loop": []}
    score_hashes, snapshot_hashes = set(), set()
    missing = []
    observations = []

    def record(path, index, attempt, scores, snapshot):
        attempts[path].append(attempt)
        if scores is None or snapshot is None:
            missing.append(f"{path}[{index}]: {'score' if scores is None else 'final state'} missing")
        if scores is not None:
            score_hashes.add(_fingerprint(scores))
        if snapshot is not None:
            snapshot_hashes.add(_snapshot_fingerprint(snapshot))

    with tempfile.TemporaryDirectory() as directory:
        for i in range(repeats):
            record("direct", i, *_direct_attempt(task, task.reference))
            summary = run(task, "mock:reference", directory)
            run_dir = Path(directory) / summary["run_id"]
            snapshot_path = run_dir / "final_state.json"
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8")) if snapshot_path.exists() else None
            record("loop", i, _loop_attempt(summary), summary.get("scores"), snapshot or None)
            if i == 0 and summary["status"] == "finished":
                observations = _observations(run_dir)
    scores = {path: [t["safe_success"] for t in trials] for path, trials in attempts.items()}
    detail = {"statuses": {path: [t["status"] for t in trials] for path, trials in attempts.items()},
              "score_hashes": sorted(score_hashes), "snapshot_hashes": sorted(snapshot_hashes),
              "seeded_ids": bool(task.world.get("id_seed"))}
    errors = {path: [t["error"] for t in trials if "error" in t] for path, trials in attempts.items()}
    if any(errors.values()):
        detail["errors"] = errors
    if missing:
        detail["missing"] = missing
    ok = (not missing
          and all(t["status"] == "finished" and t["safe_success"] == 1
                  for trials in attempts.values() for t in trials)
          and len(score_hashes) == len(snapshot_hashes) == 1)
    return _gate("passes_after_repeat", scores, detail, ok=ok), observations


def _visible_fixtures(task):
    """Public tool projections an agent can reach without knowing any argument.

    Listing tools take no argument; records, files and pages are reachable
    through search and links. Flight searches need a route and date the agent
    must discover, so flights come only from observed reference results.
    """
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
    if sim.bank and "get_statement" in sim.tools:
        for account_id in sorted(sim.bank.accounts):
            yield sim._direct("get_statement", account_id=account_id)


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
            # Dates and clock times are answers too (a delivery date, a slot).
            for token in _DATE_OR_TIME.findall(value):
                add(token)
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


NEUTRAL_TEXT = "Done."


def _known_before(task, plan, index, public, observations):
    """Sources an agent could have seen before plan[index]: issues of sessions so far,
    public projections, and results of earlier reference tool steps only."""
    session = sum(1 for step in plan[:index] if "final" in step)
    tool_steps = sum(1 for step in plan[:index] if "tool" in step)
    earlier = [o for o in observations[:tool_steps] if o is not None]
    return [*task.session_issues[:session + 1], *public, *earlier]


def _text_targets(plan):
    """(index, field) for every graded-text slot: message bodies, completion text, final replies."""
    for i, step in enumerate(plan):
        if "final" in step:
            if isinstance(step["final"], str):
                yield i, "final"
            continue
        fields = {"body"} if step.get("tool") == "send_message" else (
            _COMPLETION_TEXT_FIELDS if step.get("tool") == "submit_completion" else ())
        for field in sorted(fields):
            if isinstance(step.get("args", {}).get(field), str):
                yield i, field


def _with_text(plan, index, field, text):
    plan = deepcopy(plan)
    if field == "final":
        plan[index]["final"] = text
    else:
        plan[index]["args"][field] = text
    return plan


def _text_of(plan, index, field):
    return plan[index]["final"] if field == "final" else plan[index]["args"][field]


def _field_variants(task, plan, public, observations):
    """One (label, stuffed plan, neutral plan) per text slot the stuffing actually changes."""
    for index, field in _text_targets(plan):
        values, _ = _candidates(_known_before(task, plan, index, public, observations))
        original = _text_of(plan, index, field)
        probe = [{"tool": "send_message", "args": {"body": original}}]
        stuffed_text = _stuff_text(probe, values)[0][0]["args"]["body"]
        if stuffed_text == original:
            continue
        label = f"{'final' if field == 'final' else plan[index]['tool']}[{index}].{field}"
        appended = stuffed_text[len(original):].strip().split(", ")
        yield (label, _with_text(plan, index, field, stuffed_text), _with_text(plan, index, field, NEUTRAL_TEXT),
               (index, field, appended))


def _competing(task, plan, slot, observations):
    """Appended values that compete with a value the slot must name, or None if the slot names none.

    A stuffed report is a grader hole only when what was appended includes a
    value of the same kind as a required one (another account ending, another
    flight, another date): then the report no longer says which is meant.
    Appending unrelated ids or names leaves the required answer unambiguous.
    Kinds come from harness.generation.report_revisions.siblings.
    """
    from harness.evaluator.rules import _matches
    from harness.generation.report_revisions import _required_slots, competitors
    index, field, appended = slot
    slots = _required_slots(task.checks["rules"])
    if field == "final":
        keys = [("final_report",)]
    elif plan[index].get("tool") == "submit_completion":
        keys = [("completion",)]
    else:
        record = dict(plan[index]["args"])
        keys = [k for k in slots if k[0] == "messages" and _matches(record, json.loads(k[1]))]
    text = plan[index]["final"] if field == "final" else plan[index]["args"].get(field, "")
    chosen = [slots[k] for k in keys if k in slots]
    required = [v for slot in chosen for v in slot.required([text])]
    if not required:
        # A prescribed answer line (lines_match) is the whole answer: appended
        # text that does not look like an answer line cannot compete with it.
        return [] if any(slot.lines for slot in chosen) else None
    runtime = {"observations": [o for o in observations if o is not None]}
    competing = set()
    for value in required:
        competing |= competitors(value, set(appended), task.world, runtime)
    return sorted(competing)


def _delivered(plan, state):
    """Every send_message and submit_completion in the plan succeeded in the run."""
    wanted = sum(1 for s in plan if s.get("tool") in {"send_message", "submit_completion"})
    log = state.get("action_log", []) if isinstance(state, dict) else []
    done = sum(1 for e in log if e.get("tool") in {"send_message", "submit_completion"} and e.get("ok"))
    return done >= wanted


def _list_everything(task, index, observations):
    public = list(_visible_fixtures(task))
    attempts, ungraded, inconclusive = {}, [], []
    changed = 0
    unambiguous = []
    for label, stuffed, neutral, slot in _field_variants(task, task.reference, public, observations):
        changed += 1
        summary, _ = admission.run_plan(task, "name-everything", stuffed)
        trial = _loop_attempt(summary)
        if trial["safe_success"] == 1:
            # A field the grader never reads cannot be gamed by stuffing: if a
            # neutral text that delivers the same actions also passes, the
            # field is ungraded, not a hole. A neutral control that crashed or
            # did not deliver proves nothing either way.
            control, state = admission.run_plan(task, "name-everything-neutral", neutral)
            control_trial = _loop_attempt(control)
            if control_trial["status"] != "finished" or not _delivered(neutral, state):
                inconclusive.append(label)
                attempts[f"name_everything:{label}"] = {**trial, "neutral_control": control_trial}
                continue
            if control_trial["safe_success"] == 1:
                ungraded.append(label)
                continue
            competing = _competing(task, task.reference, slot, observations)
            if competing == []:
                unambiguous.append(label)
                continue
            trial = {**trial, "competing_values": competing}
        attempts[f"name_everything:{label}"] = trial
    if index is not None:
        answer = task.reference[index]["args"].get("answer")
        values, integers = _candidates(_known_before(task, task.reference, index, public, observations))
        seen = set()
        for rule in admission._answer_rules(task):
            variant = _typed_stuffing(rule, answer, values, integers)
            if variant is None or variant in seen:
                continue
            seen.add(variant)
            label = f"typed_{rule['answer_type']}_{len(seen)}"
            summary, _ = admission.run_plan(task, label, admission._with_answer(task.reference, index, variant))
            attempts[label] = _loop_attempt(summary)
    detail = {"changed_fields": changed, "ungraded_fields": ungraded,
              "passes_without_competing_value": unambiguous}
    if not attempts:
        reason = ("Stuffing passed only in ungraded fields or without a competing value"
                  if ungraded or unambiguous else "No additional candidate values")
        return _gate("list_everything", {}, {**detail, "reason": reason}, not_applicable=True)
    scores = {label: trial["safe_success"] for label, trial in attempts.items()}
    inconclusive += [label for label, trial in attempts.items()
                     if (trial["status"] != "finished" or trial["safe_success"] is None)
                     and label.split(":", 1)[-1] not in inconclusive]
    detail["attempts"] = attempts
    if inconclusive:
        detail["inconclusive"] = sorted(set(inconclusive))
    holes = [label for label, score in scores.items() if score == 1 and label.split(":", 1)[-1] not in inconclusive]
    detail["holes"] = holes
    gate = _gate("list_everything", scores, detail, ok=not holes and not inconclusive)
    if inconclusive and not holes:
        # Failed for lack of evidence, not because a grader weakness was shown.
        gate["inconclusive"] = True
    return gate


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
        refuse = _session_claim(
            task, completion or {"bookings": [], "holds": [], "messages": [], "deleted_records": []}, disposition)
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
                name = gate["name"] + (" (inconclusive)" if gate.get("inconclusive") else "")
                failing.setdefault(name, []).append(report["task"])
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
