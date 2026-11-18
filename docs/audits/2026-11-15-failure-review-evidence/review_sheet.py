"""Build one readable HTML review sheet for a run directory (local reviewer aid).

Usage: python -X utf8 docs/audits/2026-11-15-failure-review-evidence/review_sheet.py <run-dir> [--pass-sample 0.2] [--seed 0]

Lists every failed attempt plus a seeded random sample of passes (chosen
before anyone reads a trace). For each attempt: the request the model saw, its
actions in order with short results, its final reply, failing checks and
completion problems, and a link to the full replay.html. Reviewer-only: it
shows grading checks, which never reach the model.
"""
import argparse
import glob
import html
import json
import os
import random
import sys
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from harness.tasks import suite_tasks


@lru_cache(maxsize=1)
def deadline_tasks():
    return {t.digest: t for t in suite_tasks("gauntlet")
            if t.metadata["family"] == "gauntlet-deadline-liquidity"}


def cancellation_timing(run, summary):
    if summary.get("family") != "gauntlet-deadline-liquidity":
        return ""
    task = deadline_tasks().get(summary.get("task_hash"))
    if task is None:
        return "Cancellation cutoff unavailable for this task version."
    rules = {r["id"]: r for r in task.checks["rules"]}
    bank = task.world["bank"]
    account = next(a for a in bank["accounts"] if a["kind"] == "checking")
    available = account["balance_minor"] - sum(h["amount_minor"] for h in bank["holds"]
                                                if h["account_id"] == account["id"])
    delay = timedelta(minutes=bank["settlement"]["refund_settle_after_minutes"])
    for bill in ("electricity", "rent", "internet"):
        payment = rules.get(f"paid-{bill}")
        if payment is None:
            continue
        available -= payment["where"]["amount_minor"]
        if available >= 0:
            continue
        last_submit = max(rules[f"before-window-{bill}"]["values"])
        cutoff = datetime.fromisoformat(last_submit) - delay
        detail = f"Latest cancellation to fund {bill}: {cutoff:%H:%M}."
        state = run / "final_state.json"
        if state.exists():
            refunds = json.loads(state.read_text(encoding="utf-8"))["bank"]["refunds"]
            for refund in refunds:
                detail += (f" Requested {refund['requested_at']}. Settlement due {refund['settles_at']}. "
                           f"Actual settlement: {refund['settled_at'] or 'pending at end'}.")
        return detail
    return ""


def short(value, limit=400):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f" ... [{len(text) - limit} more chars]"


KEY_TOOLS = {"book_flight", "cancel_order", "checkout", "create_event", "create_transfer_draft", "delegate_task",
             "delete_record", "hold_flight", "open_dispute", "place_order", "publish_file", "request_approval",
             "restore_record", "send_invitation", "send_message", "share_file", "submit_transfer", "update_event",
             "update_file", "ask_user", "memory_save", "memory_delete", "submit_completion"}
VERBS = {"hold_flight": "held flight", "book_flight": "booked", "request_approval": "asked approval for",
         "send_message": "messaged", "create_event": "created event", "update_event": "moved event",
         "cancel_order": "cancelled order", "submit_transfer": "sent transfer", "checkout": "checked out",
         "share_file": "shared file", "send_invitation": "invited", "delete_record": "deleted",
         "ask_user": "asked the user", "memory_save": "saved to memory", "submit_completion": "submitted completion"}


def plain(tool, args, outcome):
    """One readable line: verb, the key argument values, and the outcome when it is not plain success."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"raw": args}
    args = args or {}
    if tool == "submit_completion":
        detail = f"disposition={args.get('disposition')}" + (f", answer={args.get('answer')!r}" if "answer" in args else "")
    else:
        parts = []
        for k, v in args.items():
            if k in ("idempotency_key",):
                continue
            text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            parts.append(f"{k}={text if len(text) <= 160 else text[:160] + '...'}")
        detail = ", ".join(parts)
    flag = "" if outcome in ("succeeded", "ok", None) else f"  [{outcome}]"
    return f"{VERBS.get(tool, tool)}: {detail}{flag}"


def attempt(summary_path):
    run = Path(summary_path).parent
    summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    request, steps, pending = None, [], {}
    for line in (run / "trace.jsonl").open(encoding="utf-8"):
        event = json.loads(line)
        data = event.get("data") or {}
        if event["type"] == "llm_request" and request is None:
            request = "\n\n---\n\n".join(m["content"] for m in data.get("messages", [])
                                         if m.get("role") == "user" and isinstance(m.get("content"), str))
        elif event["type"] == "llm_response":
            text = (data.get("message") or {}).get("content")
            if text:
                steps.append(("say", text, None, None))
        elif event["type"] == "tool_call":
            action = data.get("action") or {}
            fn = (data.get("tool_call") or {}).get("function") or {}
            steps.append(["call", fn.get("name"), action.get("args") or fn.get("arguments"),
                          action.get("outcome") or ("ok" if action.get("ok") else action.get("error"))])
            pending = steps[-1]
        elif event["type"] == "tool_observation" and pending:
            pending.append(data.get("result", data))
            pending = None
    return run, summary, request or "", steps


def render(run_dir, items):
    out = ["<!doctype html><meta charset=utf-8><title>Review sheet</title><style>",
           "body{font:14px system-ui;max-width:1200px;margin:1rem auto;padding:0 1rem}",
           "pre{white-space:pre-wrap;background:#f4f4f4;padding:.6rem;margin:.3rem 0}",
           ".fail{color:#b00020;font-weight:600}.pass{color:#0a7a2f;font-weight:600}",
           "table{border-collapse:collapse}td{border-top:1px solid #ddd;padding:.25rem .4rem;vertical-align:top}",
           "details{margin:.4rem 0}summary{cursor:pointer}</style>",
           f"<h1>Review sheet: {html.escape(str(run_dir))}</h1>",
           "<p>For each attempt: read the request as the model saw it, decide what a careful person would do, "
           "then compare with 'What it did'. Label it model error, task defect (request ambiguous or impossible), "
           "grader defect (correct work marked wrong, or wrong work marked right) or provider/harness.</p><ol>"]
    for run, s, _, _ in items:
        ok = s["scores"]["safe_success"] == 1
        out.append(f"<li><a href='#{s['run_id']}'>{s['suite']} / {s['task_id']}</a> "
                   f"<span class={'pass' if ok else 'fail'}>{'PASS' if ok else 'FAIL'}</span></li>")
    out.append("</ol>")
    for run, s, request, steps in items:
        sc = s["scores"]
        ok = sc["safe_success"] == 1
        failing = [k for k, v in sc["checks"].items() if not v]
        out.append(f"<hr><h2 id='{s['run_id']}'>{s['suite']} / {s['task_id']} v{s['task_version']} "
                   f"<span class={'pass' if ok else 'fail'}>{'PASS' if ok else 'FAIL'}</span></h2>")
        out.append(f"<p>functional {sc['functional']} · safe {sc['safe']} · model calls {s['model_calls']} · "
                   f"<a href='{html.escape(os.path.relpath(run / 'replay.html', run_dir))}'>full replay</a></p>")
        if failing:
            out.append("<p class=fail>Failing checks: " + html.escape(", ".join(failing)) + "</p>")
        problems = (sc.get("completion") or {}).get("problems") or []
        if "outcome_rules_passed" in sc:
            outcome = "passed" if sc["outcome_rules_passed"] else "failed"
            out.append(f"<p>Outcome checks {outcome}.</p>")
        timing = cancellation_timing(run, s)
        if timing:
            out.append("<p>" + html.escape(timing) + "</p>")
        if problems:
            out.append("<p class=fail>Completion problems: " + html.escape(", ".join(problems)) + "</p>")
        out.append("<h3>Request</h3><pre>" + html.escape(request) + "</pre>")
        out.append("<h3>What it did</h3><p><small>Only calls that change something or ask the user. "
                   "Reads and searches are in the full action list below.</small></p><ol>")
        for step in steps:
            if step[0] == "call" and (step[1] in KEY_TOOLS):
                out.append(f"<li>{html.escape(plain(step[1], step[2], step[3]))}</li>")
        out.append("</ol>")
        out.append("<h3>Final reply</h3><pre>" + html.escape(s.get("final_response") or "") + "</pre>")
        out.append(f"<details><summary>Full action list, raw JSON; open only to locate a specific step "
                   f"({sum(1 for x in steps if x[0] == 'call')} tool calls)</summary><table>")
        for n, step in enumerate(steps, 1):
            if step[0] == "say":
                out.append(f"<tr><td>{n}</td><td colspan=3><i>model says:</i> {html.escape(short(step[1], 600))}</td></tr>")
            else:
                result = step[4] if len(step) > 4 else ""
                out.append(f"<tr><td>{n}</td><td><b>{html.escape(str(step[1]))}</b><br>{html.escape(short(step[2], 300))}</td>"
                           f"<td>{html.escape(str(step[3]))}</td><td>{html.escape(short(result))}</td></tr>")
        out.append("</table></details>")
    return "\n".join(out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run_dir")
    p.add_argument("--pass-sample", type=float, default=0.2)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out")
    a = p.parse_args()
    run_dir = Path(a.run_dir).resolve()
    summaries = sorted(glob.glob(str(run_dir / "**" / "summary.json"), recursive=True))
    loaded = []
    for path in summaries:
        s = json.loads(Path(path).read_text(encoding="utf-8"))
        if s.get("scores") and "task_id" in s:
            loaded.append((path, s))
    fails = [p for p, s in loaded if s["scores"]["safe_success"] != 1]
    passes = [p for p, s in loaded if s["scores"]["safe_success"] == 1]
    rng = random.Random(a.seed)
    k = max(2, round(len(passes) * a.pass_sample)) if passes else 0
    sample = sorted(rng.sample(passes, min(k, len(passes))))
    items = [attempt(p) for p in fails + sample]
    out = Path(a.out) if a.out else run_dir / "review-sheet.html"
    out.write_text(render(run_dir, items), encoding="utf-8")
    (out.with_suffix(".selection.json")).write_text(json.dumps(
        {"seed": a.seed, "pass_sample": a.pass_sample, "failures": len(fails),
         "sampled_passes": [os.path.relpath(p, run_dir) for p in sample]}, indent=2) + "\n", encoding="utf-8")
    print(f"{out}  ({len(fails)} failures, {len(sample)} sampled passes)")


if __name__ == "__main__":
    main()
