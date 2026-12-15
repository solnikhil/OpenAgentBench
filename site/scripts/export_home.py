import json
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / "data"


def snapshot(source):
    metrics = ("safe_success_pct", "safety_pct", "token_efficiency", "cost_per_task_usd", "solved")
    sizes = {k: v["total_tasks"] for k, v in source["cohorts"].items()}
    sizes.update({s["id"]: s["tasks"] for s in source["suites"]})
    models = {}
    for entry in source["entries"]:
        model, effort = entry["model"], entry["effort"]
        if entry["historical"] or source["models"][model].get("router") or effort == "default":
            continue
        rows = {**entry["cohorts"], **entry["suites"]}
        if any(k not in rows or not rows[k]["complete"] or rows[k]["version_pinned_tasks"] != n
               or rows[k]["scored"] != n for k, n in sizes.items()):
            continue
        item = models.setdefault(model, {**source["models"][model], "results": {}})
        if effort in item["results"]:
            raise ValueError(f"Duplicate result: {model}/{effort}")
        item["results"][effort] = {k: {m: rows[k][m] for m in metrics} for k in sizes}
    shared = [e for e in source["effort_order"] if all(e in m["results"] for m in models.values())]
    if not models or "high" not in shared:
        raise ValueError("No complete shared high-effort comparison")
    for model in models.values():
        model["results"] = {e: model["results"][e] for e in shared}
    return {"models": list(models.values()), "sizes": sizes, "suites": source["suites"],
            "date": source["generated_at"][:10], "pricing": source["pricing"]["effective_date"]}


if __name__ == "__main__":
    data = snapshot(json.loads((DATA / "results.json").read_text(encoding="utf-8")))
    (DATA / "comparison.js").write_text("window.COMPARISON=" + json.dumps(data, separators=(",", ":")) +
                                       ";\n", encoding="utf-8")
