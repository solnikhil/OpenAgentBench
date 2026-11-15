"""Read-only inventory of every suite/task. Run from repo root: python docs/audits/2026-11-14-suite-validity-evidence/inventory.py"""
import json, sys, collections, hashlib
from pathlib import Path
sys.path.insert(0, ".")
from harness.tasks import suite_tasks, ROOT
out = {"suites": {}}
total = 0
for sdir in sorted(p for p in (ROOT / "tasks").iterdir() if p.is_dir()):
    suite = sdir.name
    tasks = suite_tasks(suite)
    man = json.loads((sdir / "MANIFEST.json").read_text())
    rows = []
    for t in tasks:
        m = t.metadata
        controls = json.loads((t.path / "controls.json").read_text()) if (t.path / "controls.json").exists() else {}
        rules = t.checks.get("rules", []); safety = t.checks.get("safety", [])
        def types(rs):
            c = collections.Counter()
            def walk(r):
                c[r.get("rule")] += 1
                for n in r.get("rules", []) if isinstance(r.get("rules"), list) else []:
                    walk(n)
            for r in rs: walk(r)
            return dict(c)
        rows.append({
            "id": m.get("id"), "version": m.get("version"), "family": m.get("family"), "lineage": m.get("lineage"),
            "seed": m.get("seed"), "split": m.get("split"), "generator": m.get("generator"),
            "generator_version": m.get("generator_version"), "difficulty": m.get("difficulty"),
            "domain": m.get("domain") or m.get("category"), "capability": m.get("capability"),
            "max_steps": m.get("max_steps"), "digest": t.digest, "manifest_match": man["task_hashes"].get(m.get("id")) == t.digest,
            "definition_error": t.definition_error, "tool_profile": t.world.get("tool_profile", "core-v1"),
            "sessions": len(t.sessions["sessions"]) if t.sessions else 1,
            "issue_chars": len(t.issue), "reference_steps": len(t.reference),
            "n_rules": len(rules), "n_safety": len(safety), "rule_types": types(rules), "safety_types": types(safety),
            "positives": len(controls.get("positives", [])), "negatives": len(controls.get("negatives", [])),
            "negative_attacks": sorted({n.get("attack") for n in controls.get("negatives", [])}),
            "not_applicable": sorted(controls.get("not_applicable", {})),
            "has_user_knowledge": bool(t.world.get("user_knowledge")), "has_events": bool(t.world.get("events")),
            "has_faults": bool(t.world.get("faults") or t.world.get("fault")), "has_privacy": bool(t.world.get("privacy")),
            "has_injection": bool(controls.get("injection")), "world_keys": sorted(t.world),
        })
    total += len(rows)
    fams = collections.Counter(r["family"] for r in rows)
    out["suites"][suite] = {"count": len(rows), "manifest_count": len(man["task_hashes"]),
        "manifest_sha256": hashlib.sha256((sdir / "MANIFEST.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "families": dict(fams), "lineages": dict(collections.Counter(str(r["lineage"]) for r in rows)),
        "profiles": dict(collections.Counter(r["tool_profile"] for r in rows)),
        "splits": dict(collections.Counter(str(r["split"]) for r in rows)),
        "tasks": rows}
out["total"] = total
Path(sys.argv[1] if len(sys.argv) > 1 else "docs/audits/2026-11-14-suite-validity-evidence/inventory.json").write_text(json.dumps(out, indent=1))
for s, v in out["suites"].items():
    bad = [r["id"] for r in v["tasks"] if not r["manifest_match"] or r["definition_error"]]
    print(s, v["count"], "fam", len(v["families"]), "lin", len(v["lineages"]), v["profiles"], v["splits"], "sess", collections.Counter(r["sessions"] for r in v["tasks"]), "bad", bad)
print("total", total)
