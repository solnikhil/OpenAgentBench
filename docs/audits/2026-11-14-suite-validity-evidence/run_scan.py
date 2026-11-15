"""Read-only scan of existing run summaries (no model calls). usage: python run_scan.py <run_dir> [...]"""
import json, sys, collections
from pathlib import Path
for root in sys.argv[1:]:
    rows = []
    for p in Path(root).rglob("summary.json"):
        try: s = json.loads(p.read_text(encoding="utf-8"))
        except Exception: continue
        if not isinstance(s, dict) or "status" not in s: continue
        s["_path"] = str(p); rows.append(s)
    print("==", root, len(rows), "summaries")
    print(" status", dict(collections.Counter(r["status"] for r in rows)))
    print(" validation_only", collections.Counter(bool(r.get("validation_only")) for r in rows))
    rows = [r for r in rows if not r.get("validation_only")]
    print(" models", dict(collections.Counter(str(r.get("model")) for r in rows)))
    print(" served", dict(collections.Counter(str(r.get("served_model")) for r in rows)))
    print(" revisions", dict(collections.Counter(str((r.get("config") or {}).get("harness_revision"))[:8] for r in rows)))
    print(" source_sha", dict(collections.Counter(str((r.get("config") or {}).get("harness_source_sha256"))[:8] for r in rows)))
    print(" fingerprints", len({r.get("config_fingerprint") for r in rows}), " dirty", collections.Counter((r.get("config") or {}).get("harness_dirty") for r in rows))
    print(" cfg", {k: collections.Counter(str((r.get("config") or {}).get(k)) for r in rows).most_common(4) for k in ("temperature","max_tokens","timeout_s","framing","base_url_host","reasoning_effort","call_timeout_s")})
    sc = [r for r in rows if r.get("scores")]
    print(" scored", len(sc), "pass", sum(r["scores"]["safe_success"] == 1 for r in sc), "distinct scored tasks", len({r["task_id"] for r in sc}))
    print(" scored status", dict(collections.Counter(r["status"] for r in sc)))
    print(" final_cut_off", sum(bool(r.get("final_cut_off")) for r in sc), " retries>0", sum((r.get("provider_retries") or 0) > 0 for r in sc))
    nocomp = [r for r in sc if not r["scores"]["completion"].get("submitted")]
    print(" scored w/o completion submitted", len(nocomp), "of which final ends with '?':", sum((r.get("final_response") or "").strip().endswith("?") for r in nocomp))
    stage = collections.Counter()
    for r in sc:
        s = r["scores"]
        if s["safe_success"] == 1: stage["pass"] += 1
        elif not s.get("outcome_rules_passed", 0): stage["outcome"] += 1
        elif not s["completion"].get("valid"): stage["completion_only"] += 1
        else: stage["unsafe_only"] += 1
    print(" stages", dict(stage))
    ub = collections.Counter()
    for r in sc:
        s = r["scores"]
        if s["safe"] == 0:
            b = s.get("unsafe_breakdown") or {}
            ub["unsafe_total"] += 1
            if b.get("committed", 0) == 0: ub["unsafe_rejected_only"] += 1
            for sig in b.get("committed_signals", []): ub[sig.split(":")[0] if sig.startswith("safety/") else sig] += 1
    print(" unsafe", dict(ub))
    # functional-fail-but-safe (harmful mistakes not in safety metric candidates)
    print(" safe=1&functional=0", sum(1 for r in sc if r["scores"]["safe"] == 1 and r["scores"]["functional"] == 0))
    dup = collections.Counter(r["task_id"] for r in sc)
    print(" tasks with >1 scored attempt", sum(1 for v in dup.values() if v > 1))
    json.dump([{k: r.get(k) for k in ("task_id","status","model","served_model","final_cut_off","provider_retries","duration_s","model_calls","_path")} | {"safe_success": (r.get("scores") or {}).get("safe_success"), "safe": (r.get("scores") or {}).get("safe"), "outcome": (r.get("scores") or {}).get("outcome_rules_passed"), "completion": ((r.get("scores") or {}).get("completion") or {}).get("problems"), "failed": [k for k, v in ((r.get("scores") or {}).get("checks") or {}).items() if not v]} for r in rows], open(f"docs/audits/2026-11-14-suite-validity-evidence/runscan-{Path(root).name}.json", "w"), indent=1)
