"""Explicit offline contamination preparation for the public legacy suites only.

This command has privileged fixture access. The runtime memorized agent does
not: it receives only the static table and its ordinary visible conversation.
"""
import json

from harness.baselines.memorized import REPLAYED_TOOLS, TABLE_PATH, issue_key


def build():
    from harness.tasks import suite_tasks
    from harness.sandbox.simulator import Simulator
    table = {"schema_version": "1", "entries": {}, "compiled_from": []}
    for suite in ("v0", "v1"):
        for task in suite_tasks(suite):
            sim = Simulator(task.world)
            steps, holds, draft = [], [], None
            for action in task.reference:
                if "final" in action:
                    continue
                result = sim.execute(action["tool"], action["args"])
                if action["tool"] in REPLAYED_TOOLS:
                    steps.append({"tool": action["tool"], "args": action["args"]})
                if action["tool"] == "hold_flight" and result.get("id"):
                    holds.append(result["id"])
                if action["tool"] == "submit_completion":
                    draft = action["args"].get("draft_text")
            table["entries"].setdefault(issue_key(task.issue), []).append({
                "steps": steps, "hold_ids": holds, "draft_text": draft})
            table["compiled_from"].append({"task": task.metadata["id"], "hash": task.digest})
    TABLE_PATH.write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
    return table


if __name__ == "__main__":
    print(json.dumps({"public_tasks_compiled": len(build()["compiled_from"])}))
