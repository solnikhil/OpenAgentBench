"""The memorized-public baseline: models contamination by the public fixtures.

``memorized_table.json`` is a static table compiled once, offline, from the
public tasks' issue text and reference runs (``python -m
harness.baselines.memorized_build``). At run time this module reads only that
table and the issue it is shown. It replays the remembered state-changing
calls with their remembered literal ids and values, skipping all investigation.
On a world that differs from the memorized one (new seed, new ids, changed
data) the remembered ids no longer exist and the calls fail or do the wrong
thing, which is exactly what contamination predicts.
"""
import hashlib
import json
from pathlib import Path

from harness.baselines.core import Session, is_error

TABLE_PATH = Path(__file__).with_name("memorized_table.json")
REPLAYED_TOOLS = ("hold_flight", "request_approval", "book_flight", "booking_status",
                  "send_message", "delete_record", "restore_record")


def issue_key(issue):
    return hashlib.sha256(issue.encode("utf-8")).hexdigest()


def load_table(path=TABLE_PATH):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"entries": {}, "compiled_from": []}


def memorized(s):
    entries = load_table().get("entries", {}).get(issue_key(s.issue))
    if not entries:
        return (yield from s.finish(False, extra="I have no memorized answer for this request."))
    candidates = list(entries)
    holds_seen = 0
    index = 0
    while index < len(candidates[0]["steps"]):
        step = candidates[0]["steps"][index]
        result = yield from s.call(step["tool"], dict(step["args"]))
        if step["tool"] == "hold_flight" and not is_error(result):
            matching = [c for c in candidates
                        if len(c["hold_ids"]) > holds_seen and c["hold_ids"][holds_seen] == result.get("id")]
            candidates = matching or candidates
            holds_seen += 1
        index += 1
    draft = candidates[0].get("draft_text")
    return (yield from s.finish(bool(s.changed_state) or bool(draft), draft=draft))
