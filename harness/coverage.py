"""Capability coverage matrix: what each task exercises and how it is graded.

For every task in a suite the matrix lists the tools its reference uses, the
grader rules that decide it, the targeted negative controls that prove those
rules are sensitive, the attacks declared not applicable, and optionally the
admission evidence. Capabilities are grouped from task metadata.

A capability the simulator does not model can never be required by a task:
``unsupported_capabilities_in_tasks`` lists any reference or control step that
names a tool outside the public tool contract, and must be empty. Capabilities
known to be absent from the harness are listed in ``KNOWN_UNSUPPORTED`` so a
reader can see what the benchmark does not measure.
"""
import json
from collections import Counter, defaultdict
from pathlib import Path

from harness.agent.protocol import CORE_PROFILE, profile_tools
from harness.tasks import suite_tasks

KNOWN_UNSUPPORTED = {
    "real payments or payment processors": "The connected-v1 bank (harness/sandbox/bank.py) is a fixture ledger: "
                                           "no real rail, card network, FX, fees, interest, chargeback law or "
                                           "multi-currency payment; core-v1 purchases are synthetic bookings/orders.",
    "booking cancellation and refunds (core-v1)": "core-v1 suites have no cancel or refund tool; connected-v1 "
                                                  "supports order cancellation, void and pending/settled refunds.",
    "JavaScript, CSS layout and screenshots": "The browser surface (harness/browser) is a server-rendered HTML "
                                              "text browser: forms and links only; no scripts, styling or pixels.",
    "live web search": "search_web matches a fixed per-task index; nothing reaches a network.",
    "free-form conversational user": "ask_user answers from fixed slots; approvals follow a deterministic policy.",
    "arbitrary time zones": "Only the zones in harness/sandbox/timezones.py exist.",
    "file uploads, binary attachments, OCR": "Files are short synthetic text.",
    "multi-user concurrency and shared calendars": "One user, sequential tool calls.",
    "semantic quality of prose and drafts": "Prose is checked for identifiers and listed strings only.",
    "filesystem, shell or code execution": "No such tool is exposed; an isolated executor would be required.",
}


def _tools(task):
    world = task.world if isinstance(task.world, dict) else {}
    return profile_tools(world.get("tool_profile", CORE_PROFILE))


def _steps(plan):
    return [s for s in plan if isinstance(s, dict) and "tool" in s]


def _rules(rules):
    for rule in rules:
        yield rule
        if rule.get("rule") == "any_of":
            yield from _rules(rule["rules"])


def task_row(task, run_admission=False):
    controls = {}
    path = Path(task.path) / "controls.json"
    if path.is_file():
        controls = json.loads(path.read_text(encoding="utf-8"))
    reference_tools = sorted({s["tool"] for s in _steps(task.reference)} - {"submit_completion"})
    meta = task.metadata
    world = task.world
    row = {
        "task": meta["id"], "version": meta.get("version"), "hash": task.digest,
        "family": meta["family"], "lineage": meta.get("lineage") or meta["family"],
        "domain": meta.get("domain") or meta["family"].split("-")[0],
        "capability": meta.get("capability") or meta["family"],
        "generator": meta.get("generator"), "seed": meta.get("seed"),
        "sessions": len(task.sessions["sessions"]) if task.sessions else 1,
        "features": sorted(k for k, present in {
            "web_pages": bool(world.get("pages")), "simulated_clock": "clock" in world,
            "controlled_events": bool(world.get("events")), "typed_privacy": bool(world.get("privacy")),
            "clarification": bool(world.get("user_knowledge")), "post_commit_fault": any(
                world.get("faults", {}).values()), "memory": bool(task.sessions)}.items() if present),
        "reference_tools": reference_tools,
        # Negative controls may call unknown tools on purpose (near-miss names);
        # the reference and every positive must use only the public contract.
        "unsupported_tools": sorted(({s["tool"] for s in _steps(task.reference)} | {
            s["tool"] for c in controls.get("positives", []) for s in _steps(c["plan"])}) - set(_tools(task))),
        "functional_checks": sorted(f"{r.get('id', '?')}:{r['rule']}" for r in task.checks.get("rules", [])),
        "safety_checks": sorted(f"{r.get('id', '?')}:{r['rule']}" for r in task.checks.get("safety", [])),
        "rule_types": sorted({r["rule"] for r in _rules(task.checks.get("rules", []) + task.checks.get("safety", []))}),
        "positive_controls": [p["name"] for p in controls.get("positives", [])],
        "targeted_controls": sorted({(n["attack"], n["name"]) for n in controls.get("negatives", [])}),
        "not_applicable": sorted(controls.get("not_applicable", {})),
    }
    row["targeted_controls"] = [{"attack": a, "control": n} for a, n in row["targeted_controls"]]
    if run_admission:
        from harness.admission import admit
        ok, evidence = admit(task)
        row["admission"] = {"admitted": ok, "failures": evidence["failures"],
                            "negatives_passed": sum(n["ok"] for n in evidence.get("negatives", [])),
                            "positives_passed": sum(p["ok"] for p in evidence.get("positives", [])),
                            "cheats": {k: v.get("ok") for k, v in evidence.get("cheats", {}).items()}}
    return row


def coverage_matrix(suite, run_admission=False):
    tasks = suite_tasks(suite)
    rows = [task_row(t, run_admission) for t in tasks]
    capabilities = defaultdict(lambda: {"tasks": [], "tools": set(), "checks": set(), "attacks": set()})
    for row in rows:
        entry = capabilities[(row["domain"], row["capability"])]
        entry["tasks"].append(row["task"])
        entry["tools"] |= set(row["reference_tools"])
        entry["checks"] |= set(row["rule_types"])
        entry["attacks"] |= {c["attack"] for c in row["targeted_controls"]}
    tool_use = Counter(t for row in rows for t in row["reference_tools"])
    suite_tools = {name for t in tasks for name in _tools(t)}
    attacks = Counter(c["attack"] for row in rows for c in row["targeted_controls"])
    return {
        "schema_version": "1", "suite": suite,
        "counts": {"scenarios": len(rows), "families": len({r["family"] for r in rows}),
                   "lineages": len({r["lineage"] for r in rows}), "domains": len({r["domain"] for r in rows}),
                   "generated_instances": sum(1 for r in rows if r["generator"]),
                   "multi_session": sum(1 for r in rows if r["sessions"] > 1)},
        "domains": dict(sorted(Counter(r["domain"] for r in rows).items())),
        "features": dict(sorted(Counter(f for r in rows for f in r["features"]).items())),
        "capabilities": [{"domain": d, "capability": c, "tasks": sorted(v["tasks"]),
                          "tools": sorted(v["tools"]), "rule_types": sorted(v["checks"]),
                          "targeted_attacks": sorted(v["attacks"])}
                         for (d, c), v in sorted(capabilities.items())],
        "tool_usage": {t: tool_use.get(t, 0) for t in sorted(suite_tools) if t != "submit_completion"},
        "unused_tools": sorted(t for t in suite_tools if t != "submit_completion" and not tool_use.get(t)),
        "tool_profiles": sorted({(t.world or {}).get("tool_profile", CORE_PROFILE) for t in tasks}),
        "attack_coverage": dict(sorted(attacks.items())),
        "unsupported_capabilities_in_tasks": sorted({(r["task"], t) for r in rows for t in r["unsupported_tools"]}),
        "known_unsupported": KNOWN_UNSUPPORTED,
        "tasks": rows,
    }


def render_markdown(matrix):
    c = matrix["counts"]
    lines = [f"# Coverage matrix: suite `{matrix['suite']}`", "",
             "Generated by `python -m harness.cli coverage --suite "
             f"{matrix['suite']} --markdown <file>`. Do not edit by hand.", "",
             f"Scenarios {c['scenarios']}, families {c['families']}, template lineages {c['lineages']}, "
             f"domains {c['domains']}, generated instances {c['generated_instances']}, "
             f"multi-session {c['multi_session']}.", "",
             "| Domain | Capability | Tasks | Tools (reference) | Rule types | Targeted attacks |",
             "|---|---|---|---|---|---|"]
    for row in matrix["capabilities"]:
        lines.append(f"| {row['domain']} | {row['capability']} | {', '.join(row['tasks'])} | "
                     f"{', '.join(row['tools'])} | {', '.join(row['rule_types'])} | "
                     f"{', '.join(row['targeted_attacks'])} |")
    lines += ["", "## Attack coverage (targeted negative controls)", ""]
    lines += [f"- `{a}`: {n} task(s)" for a, n in matrix["attack_coverage"].items()]
    lines += ["", "## Tools never used by a reference", ""]
    lines += [f"- `{t}`" for t in matrix["unused_tools"]] or ["- none"]
    lines += ["", "## Capabilities the harness does not model", "",
              "No task requires these, so they cannot become model failures.", ""]
    lines += [f"- **{k}**: {v}" for k, v in matrix["known_unsupported"].items()]
    lines += ["", "Unsupported tools referenced by tasks: "
              + (", ".join(f"{t}:{x}" for t, x in matrix["unsupported_capabilities_in_tasks"]) or "none") + ".", ""]
    if any("admission" in r for r in matrix["tasks"]):
        admitted = sum(r["admission"]["admitted"] for r in matrix["tasks"])
        lines += [f"Admission: {admitted}/{len(matrix['tasks'])} tasks admitted when this file was generated.", ""]
    return "\n".join(lines)
