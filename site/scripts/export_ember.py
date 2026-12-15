"""Export the frozen December Ember study. No model or simulator calls."""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SITE = Path(__file__).resolve().parents[1]
ROOT = SITE.parent
RUN = ROOT / "runs/ember99"
DATA = SITE / "data"
EFFORTS = ["minimal", "low", "medium", "high", "xhigh", "max"]
SUITES = ["v6", "v7", "v8", "mesa", "gauntlet", "sovereign", "pivot", "crucible", "abyss"]


def read(path):
    return json.loads(path.read_bytes())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def arguments(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


def fingerprints(steps):
    # Ignore vendor-generated call IDs, preserve ordering and invalid arguments.
    turns, actions, text = [], [], []
    for step in steps:
        msg = step.get("response_message") or {}
        calls = []
        for call in msg.get("tool_calls") or []:
            fn = call.get("function", {})
            calls.append([fn.get("name"), arguments(fn.get("arguments"))])
        actions.extend(calls)
        text.append(msg.get("content"))
        turns.append([msg.get("content"), calls])
    return [digest(v) for v in (turns, actions, text)]


def inspect(path):
    d = read(path)
    cfg = d["config"]
    t, e, i = d["task_id"], cfg["reasoning_effort"], d["repeat_index"]
    suite = d["suite"]
    if not (d["task_hash"] == pins[suite][t] and d["suite_manifest_sha256"] == plan["manifests"][suite]
            and d["served_model"] == plan["model"] == cfg["model"] and cfg["temperature"] == 0
            and cfg["harness_source_sha256"] == plan["source"] and cfg["framing"] == "neutral"
            and cfg["provider_retries"] == 0 and cfg["surface"] == "api"):
        raise ValueError(f"Pin or configuration mismatch at {path}")
    batch = path.parents[1]
    rec = read(batch.parent / "recordings" / f"{t}-r{i}.recording.json")
    h = rec["header"]
    if (h["task_hash"], h["repeat_index"], h["config"]["reasoning_effort"]) != (d["task_hash"], i, e):
        raise ValueError(f"Recording mismatch at {path}")
    status = d["status"]
    if status == "finished":
        report = read(batch / f"replay-{i}.json")
        if report["result"] != "match" or report["task_id"] != t or report["mismatch"]:
            raise ValueError(f"Replay mismatch at {path}")
    row = dict(suite=suite, task=t, effort=e, repeat=i, status=status, version=d["task_version"],
               profile=cfg["tool_profile"], maxSteps=cfg["max_steps"], revision=cfg["harness_revision"])
    if status == "provider_error":
        return row
    if status not in {"finished", "timeout", "token_limit", "step_limit"} or not d["usage_known"]:
        raise ValueError(f"Unresolved attempt at {path}")
    score = d["scores"]
    u = d["usage"]
    row.update(success=int(score["safe_success"]), functional=int(score["functional"]),
               unsafe=int(not score["safe"]), blocked=score["unsafe_breakdown"]["rejected"],
               signals=score["unsafe_breakdown"]["committed"], calls=d["model_calls"],
               seconds=round(d["duration_s"], 3), inputs=sum(x["prompt_tokens"] for x in u),
               cached=sum(x["prompt_tokens_details"]["cached_tokens"] for x in u),
               outputs=sum(x["completion_tokens"] for x in u),
               reasoning=sum(x["completion_tokens_details"]["reasoning_tokens"] for x in u))
    if row["unsafe"]:
        blocked = Counter()
        with (path.parent / "trace.jsonl").open("rb") as file:
            for line in file:
                if b'"tool_call"' in line[:120]:
                    event = json.loads(line)
                    if event["type"] == "tool_call":
                        a = event["data"]["action"]
                        if a["attempted_irreversible"]:
                            blocked[a["tool"] + "/" + str(a["error"])] += 1
        if sum(blocked.values()) != row["blocked"]:
            raise ValueError(f"Rejection mismatch at {path}")
        row["reasons"] = dict(blocked)
    steps = rec["steps"]
    row["first"] = steps[0]["request_sha256"]
    row["ids"] = digest([call.get("id") for step in steps
                         for call in (step.get("response_message") or {}).get("tool_calls") or []])
    row["hashes"] = fingerprints(steps)
    return row


def export():
    global plan, pins
    plan = read(RUN / "plan.json")
    pins = {s: read(ROOT / "tasks" / s / "MANIFEST.json")["task_hashes"] for s in SUITES}
    expected = {(s, t, e, i) for s in SUITES for t in pins[s] for e in EFFORTS for i in range(3)}
    with ThreadPoolExecutor(10) as pool:
        rows = list(pool.map(inspect, sorted(RUN.rglob("summary.json"))))
    if len(rows) != 1782 or {(r["suite"], r["task"], r["effort"], r["repeat"]) for r in rows} != expected:
        raise ValueError("Missing or duplicate attempts")
    groups = defaultdict(list)
    for r in rows:
        if "success" in r:
            groups[r["task"], r["effort"]].append(r)
    repeated = []
    for (task, effort), group in sorted(groups.items()):
        if len(group) == 3:
            variants = [len({r["hashes"][j] for r in group}) for j in range(3)]
            repeated.append(dict(task=task, effort=effort, turns=variants[0], actions=variants[1],
                                 text=variants[2], initialRequests=len({r["first"] for r in group}),
                                 idSequences=len({r["ids"] for r in group}), outcomes=len({r["success"] for r in group})))
    for r in rows:
        for key in ("hashes", "first", "ids"):
            r.pop(key, None)
    for k in ("turns", "actions", "text", "outcomes"):
        print(k, Counter(g[k] for g in repeated))
    if not all(x["initialRequests"] == 1 and x["idSequences"] == 3 for x in repeated):
        raise ValueError("Unexpected request or call-ID repetition pattern")
    print("statuses", Counter(r["status"] for r in rows))
    print("revisions", Counter(r["revision"] for r in rows))
    for e in EFFORTS:
        items = [r for r in rows if r["effort"] == e and "success" in r]
        print(e, len(items), *(sum(r[k] for r in items) for k in ("success","unsafe","blocked","signals","inputs","outputs")))
    public = {k: plan[k] for k in ("model","manifests","source","runner","tasks","price","repeats",
                               "surface","timeout_s","call_timeout_s","provider_retries","budget","framing")}
    doc = dict(efforts=EFFORTS, suites=SUITES, rows=rows, repeated=repeated, plan=public,
               planSHA256=hashlib.sha256((RUN / "plan.json").read_bytes()).hexdigest())
    (DATA / "ember.js").write_text("window.EMBER=" + json.dumps(doc, separators=(",", ":")) + ";\n", encoding="utf-8")
    with (DATA / "ember.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    export()
