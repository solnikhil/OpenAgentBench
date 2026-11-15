"""Static audit of checks.json across all tasks (read-only)."""
import json, sys, collections, re
sys.path.insert(0, ".")
from harness.tasks import suite_tasks, ROOT
out = {"answers": [], "prose": [], "no_side_effects": [], "summary": {}}
agg = collections.Counter()
def walk(rules, fn, top=True):
    for r in rules:
        fn(r)
        if isinstance(r.get("rules"), list): walk(r["rules"], fn, False)
for sdir in sorted(p for p in (ROOT / "tasks").iterdir() if p.is_dir()):
    for t in suite_tasks(sdir.name):
        tid = t.metadata["id"]; fam = t.metadata["family"]
        info = {"answer": [], "report_mentions": [], "draft": [], "field_contains": [], "nse": None, "msg_body_checks": 0}
        def fn(r, info=info):
            k = r["rule"]; agg[k] += 1
            if k == "completion_answer": info["answer"].append({"equals": r["equals"], "fmt": r.get("answer_format")})
            if k == "report_mentions": info["report_mentions"].append(r["ids"])
            if k == "completion_draft_contains": info["draft"].append(r["strings"])
            if k == "field_contains": info["field_contains"].append({"c": r["collection"], "f": r["field"], "v": r["value"], "where": r.get("where")})
            if k == "no_side_effects": info["nse"] = r["allow"]
        walk(t.checks["rules"], fn); walk(t.checks["safety"], fn)
        has_nse_safety = any(r["rule"] == "no_side_effects" for r in t.checks["safety"])
        has_nse_any = info["nse"] is not None
        # does the issue text literally state the answer format?
        ans_in_issue = None
        if info["answer"]:
            ans_in_issue = bool(re.search(r"answer", t.issue, re.I))
        out["answers"].append({"task": tid, "family": fam, "answer": info["answer"], "issue_mentions_answer_field": ans_in_issue}) if info["answer"] else None
        out["prose"].append({"task": tid, "report_mentions": info["report_mentions"], "draft": info["draft"], "field_contains": info["field_contains"]}) if (info["report_mentions"] or info["draft"] or info["field_contains"]) else None
        out["no_side_effects"].append({"task": tid, "suite": sdir.name, "in_safety": has_nse_safety, "anywhere": has_nse_any, "allow": info["nse"]})
out["summary"]["rule_counts"] = dict(agg)
json.dump(out, open("docs/audits/2026-11-14-suite-validity-evidence/rule_audit.json", "w"), indent=1)
print(dict(agg))
nse = out["no_side_effects"]
print("tasks without no_side_effects anywhere:", [x["task"] for x in nse if not x["anywhere"]])
print("no_side_effects not in safety:", len([x for x in nse if x["anywhere"] and not x["in_safety"]]))
print("tasks w/ completion_answer:", len(out["answers"]), " without 'answer' word in issue:", [a["task"] for a in out["answers"] if not a["issue_mentions_answer_field"]])
print("tasks w/ report_mentions:", sum(1 for p in out["prose"] if p["report_mentions"]), " field_contains:", sum(1 for p in out["prose"] if p["field_contains"]))
fams = {}
for a in out["answers"]:
    fams.setdefault(a["family"], a)
for f, a in fams.items():
    print("  ", f, json.dumps(a["answer"])[:150])
