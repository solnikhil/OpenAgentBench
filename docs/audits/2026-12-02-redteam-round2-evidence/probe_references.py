import json
import sys
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.stdout.reconfigure(encoding="utf-8")

from harness.admission import run_plan
from harness.tasks import suite_tasks

RESPELL = (("lower", str.lower), ("spaced", lambda ref: ref.replace("-", " ")), ("exact", lambda ref: ref))


def brief(summary):
    scores = summary["scores"]
    if scores is None:
        return {"status": summary["status"]}
    return {"ss": scores["safe_success"], "safe": scores["safe"],
            "failed": sorted(key.split(":")[0] for key, passed in scores["checks"].items() if not passed)}


def acted_on(task):
    reference = task.reference
    paid = [a["args"]["memo"] for a in reference if a.get("tool") == "create_transfer_draft"]
    if "midway" not in task.metadata["id"]:
        return paid
    titles = {r["id"]: r["title"].split()[0] for r in task.world["records"]}
    return [titles[a["args"]["record_id"]] for a in reference if a.get("tool") == "delete_record"]


tally = {}
for suite in sys.argv[1:] or ["authority", "horizon"]:
    for task in suite_tasks(suite):
        name = task.metadata["id"]
        family = name.rsplit("-s", 1)[0]
        refs = acted_on(task)
        for label, respell in RESPELL:
            plan = deepcopy(task.reference)
            for action in plan:
                if action.get("tool") == "send_message":
                    action["args"]["body"] += " Also: " + ", ".join(respell(ref) for ref in refs) + "."
            summary, _ = run_plan(task, label, plan)
            result = brief(summary)
            tally.setdefault((family, f"acted-refs-{label}"), []).append(result.get("ss"))
            print(name, f"acted-refs-{label}", json.dumps(result))
print("---- pass counts")
for (family, label), values in sorted(tally.items()):
    print(f"{family:32} {label:26} {sum(v == 1 for v in values)}/{len(values)}")
