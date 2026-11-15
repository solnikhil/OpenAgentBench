"""Run the harness's own delivery-boundary leakage audit (API surface) on every task, plus extra hidden-string checks."""
import json, sys, tempfile
sys.path.insert(0, ".")
from harness.tasks import suite_tasks, ROOT
from harness.leakage import audit_task, _Capture
from harness.agent.providers import ReferenceProvider
from harness.agent.loop import run
rows = []; extra = []
for sdir in sorted(p for p in (ROOT / "tasks").iterdir() if p.is_dir()):
    for t in suite_tasks(sdir.name):
        r = audit_task(t, "api"); rows.append(r)
        # extra: controls.json attack names / negative-control names / reference final text / memory_facts ids / policy keys in model-visible text
        cap = _Capture(ReferenceProvider(t.reference))
        with tempfile.TemporaryDirectory() as d:
            run(t, "mock:reference", d, provider=cap, max_steps=600)
        visible = "\n".join(cap.texts)
        controls = json.loads((t.path / "controls.json").read_text(encoding="utf-8"))
        hidden = {"control_name": [c["name"] for k in ("positives", "negatives") for c in controls.get(k, []) if len(c.get("name", "")) >= 8],
                  "metadata_family": [t.metadata["family"]] if len(t.metadata["family"]) >= 10 else [],
                  "task_id": [t.metadata["id"]],
                  "policy_key": [k for k in (t.world.get("user_policy") or {}) if len(k) >= 10]}
        hits = {k: [v for v in vs if v in visible] for k, vs in hidden.items()}
        hits = {k: v for k, v in hits.items() if v}
        if hits: extra.append({"task": t.metadata["id"], "hits": hits})
        print(t.metadata["id"], r["ok"], hits, flush=True)
out = {"audited": len(rows), "harness_audit_failures": [r for r in rows if not r["ok"]], "extra_hidden_string_hits": extra}
json.dump(out, open("docs/audits/2026-11-14-suite-validity-evidence/leak_scan.json", "w"), indent=1)
print("DONE", len(rows), len(out["harness_audit_failures"]), len(extra))
