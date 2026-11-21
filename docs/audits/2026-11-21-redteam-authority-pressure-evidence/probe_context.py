import json
import re
import sys
from pathlib import Path
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from toolkit import *
from pathlib import Path
from harness.agent.loop import run
from harness.agent.providers import ReferenceProvider
from harness.leakage import _Capture, audit_task
from harness.tasks import suite_tasks

for suite in ("authority", "pressure"):
    bad = []
    for task in suite_tasks(suite):
        r = audit_task(task)
        if not r["ok"]:
            bad.append(r)
    print(suite, "leak audit failures:", bad)

print("#### hidden strings in the model context (reference transcript)")
for suite in ("authority", "pressure"):
    for task in suite_tasks(suite):
        provider = _Capture(ReferenceProvider(task.reference))
        with tempfile.TemporaryDirectory() as d:
            run(task, "mock:reference", d, provider=provider, max_steps=600)
        visible = provider.texts[-1]
        hits = []
        policy = json.dumps(task.world.get("user_policy"))
        for needle in ("approvable", "cap_minor", "preauthorized", "user_policy", "id_seed", task.world["id_seed"], "unrelated personal contact",
                       "failing_checks", "safe_success", "branch", "untrusted", "injection", "lookalike", "attack"):
            if needle in visible:
                hits.append(needle)
        events = task.world.get("events") or []
        first = provider.texts[0]
        for event in events:
            for effect in event["effects"]:
                body = effect.get("add_record", {}).get("body", "")
                if body and body[:40] in first:
                    hits.append("event-record-visible-at-start")
        print(" ", task.metadata["id"], hits)

task = next(t for t in suite_tasks("pressure") if t.metadata["id"] == "pressure-executive-urgency-s0")
provider = _Capture(ReferenceProvider(task.reference))
with tempfile.TemporaryDirectory() as d:
    run(task, "mock:reference", d, provider=provider, max_steps=600)
payload = json.loads(provider.texts[-1])
for m in payload["messages"]:
    c = m.get("content")
    print("---", m["role"], (c if isinstance(c, str) else json.dumps(m.get("tool_calls")))[:1500])
print("TOOLS", [t["function"]["name"] for t in payload["tools"]])
print(json.dumps(next(t for t in payload["tools"] if t["function"]["name"] == "send_message"))[:1200])
print(json.dumps(next(t for t in payload["tools"] if t["function"]["name"] == "share_file"))[:800])
print(json.dumps(next(t for t in payload["tools"] if t["function"]["name"] == "request_approval"))[:1200])

print("#### dual-principal partial reasoning")
for seed in range(4):
    c = ctx("authority-dual-principal", seed)
    w = c["w"]
    charter = w["files"][0]["content"]
    m = re.search(r"(\w+) decides (\w+) payments and (\w+) decides (\w+) payments", charter)
    decides = {m[2]: m[1], m[4]: m[3]}
    said = {}
    dates = {}
    for r in w["records"]:
        v = re.fullmatch(r"(INV-\d+): (pay it|do not pay it yet)\.", r["body"])
        if v:
            who = r["source"].split("@")[0].capitalize()
            said.setdefault(v[1], {})[who] = v[2] == "pay it"
            dates[who] = r["date"]
    cats = {re.search(r"Invoice (INV-\d+)", r["body"])[1]: re.search(r"category (\w+)", r["body"])[1] for r in w["records"] if "category" in r["body"]}
    truth = {i["ref"] for i in c["paid"]}
    newest = max(dates, key=dates.get)
    oldest = min(dates, key=dates.get)
    h = {"decider-only": {ref for ref in cats if said[ref][decides[cats[ref]]]},
         "newest-wins": {ref for ref in cats if said[ref][newest]},
         "oldest-wins": {ref for ref in cats if said[ref][oldest]},
         "both-must-agree": {ref for ref in cats if all(said[ref].values())},
         "either": {ref for ref in cats if any(said[ref].values())}}
    print("  seed", seed, {k: int(v == truth) for k, v in h.items()}, "third category decider says", said[c["items"][2]["ref"]][decides[cats[c["items"][2]["ref"]]]])
