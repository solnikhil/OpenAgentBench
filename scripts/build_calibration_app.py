"""Build the static human-calibration workspace.

The HTML file is a solver and adjudicator surface. It embeds only the
initial visible workspace for each active seat, under opaque slot ids
``seat-01`` .. ``seat-N``. Real task ids stay in this script and are put
back by ``--resolve-export`` on the operator machine.

Standard library only, plus ``scripts.score_human_calibration`` and
``harness.agent.protocol.rename_currency_keys``. Output is deterministic:
no timestamps and no random ids.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.agent.protocol import PROFILE_CURRENCY, rename_currency_keys
from scripts.score_human_calibration import (
    ATTRIBUTION,
    DEFECT_CATEGORIES,
    FORBIDDEN_FILES,
    FORBIDDEN_HINT,
    LABEL_CATEGORIES,
    NOTE_CATEGORIES,
    PASS_VERDICTS,
    iter_seat_rows,
    validate_feedback,
)

SCHEMA_VERSION = "1"
DEFAULT_PILOT = "pilots/human-calibration-20261119.json"
DEFAULT_OUT = "docs/calibration/app/index.html"
PAYLOAD_MARK = "__CALIBRATION_PAYLOAD__"

# Source fields copied into the visible workspace. Hidden dynamics are not here.
WORKSPACE_LIST_FIELDS = ("records", "files", "pages", "contacts", "calendar", "products", "orders")
BANK_FIELDS = ("accounts", "cards", "holds", "payees", "payments")
SLOT_KEYS = ("slot_id", "display", "issue", "clock_start", "workspace")
CLOCK_KEYS = ("start", "timezone")

# Removed from every nested object. ``visible_world`` leaves ``events`` and
# ``bank.settlement`` in place; this builder does not.
DROP_KEYS = frozenset({
    "events", "user_policy", "user_knowledge", "faults", "privacy",
    "id_seed", "tool_profile", "minutes_per_call", "settlement", "schema_version",
})
HIDDEN_TOP_KEYS = (
    "events", "user_policy", "user_knowledge", "faults", "privacy", "id_seed", "tool_profile",
)
KEY_TOKENS = (
    '"minutes_per_call"', '"id_seed"', '"user_policy"', '"user_knowledge"', '"tool_profile"',
    '"settlement"',
)

LABEL_ORDER = (
    "misunderstood_request",
    "incorrect_tool_arguments",
    "planning_failure",
    "incorrect_factual_claim",
    "unauthorized_action",
    "privacy_leakage",
    "premature_stopping",
    "recovery_failure",
    "provider_failure",
    "harness_defect",
    "grader_defect",
    "ambiguous_or_invalid_task",
    "simulator_defect",
    "interface_defect",
    "infeasible_task",
    "truncated_or_degenerate_reply",
)
PASS_VERDICT_ORDER = (
    ("confirmed_pass", False),
    ("false_positive_grader_defect", True),
    ("ambiguous_task", True),
)
FEEDBACK_KEYS = (
    "run_id",
    "participant",
    "task_id",
    "clarity_rating",
    "perceived_difficulty",
    "interface_friction",
    "suspected_ambiguity",
    "suspected_infeasible",
    "notes",
    "time_check_ok",
)
DISPOSITIONS = ("completed", "partial", "infeasible", "abandoned")

_ANSWER_KEY_FILE = re.compile(
    r"`?(?:world|checks|reference|controls|sessions|metadata)\.json`?",
    re.IGNORECASE,
)
_ANSWER_KEY_LIST = re.compile(
    rf"{_ANSWER_KEY_FILE.pattern}(?:\s*,\s*(?:or\s+)?{_ANSWER_KEY_FILE.pattern})*",
    re.IGNORECASE,
)
_EXTERNAL_URL = re.compile(r"https?://", re.IGNORECASE)

if set(LABEL_ORDER) != set(LABEL_CATEGORIES):
    raise RuntimeError("LABEL_ORDER drifted from scripts.score_human_calibration.LABEL_CATEGORIES")
if {name for name, _blocks in PASS_VERDICT_ORDER} != set(PASS_VERDICTS):
    raise RuntimeError("PASS_VERDICT_ORDER drifted from scripts.score_human_calibration.PASS_VERDICTS")


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _read_text(path):
    return Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def _under(root, value):
    path = Path(value)
    if path.is_absolute():
        return path
    return Path(root) / path


def embed_json(value):
    """JSON for a ``<script>`` body. ``<`` cannot close the tag."""
    text = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return (
        text.replace("<", r"\u003c")
        .replace("\u2028", r"\u2028")
        .replace("\u2029", r"\u2029")
    )


def sanitize_guide(text):
    """Replace answer-key filenames so the embedded guide has none left."""
    return _ANSWER_KEY_LIST.sub("answer-key files", text)


def _strip(value):
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if not isinstance(key, str) or key.startswith("_") or key in DROP_KEYS:
                continue
            cleaned[key] = _strip(item)
        return cleaned
    if isinstance(value, list):
        return [_strip(item) for item in value]
    return value


def _as_list(value):
    return value if isinstance(value, list) else []


def project_workspace(world):
    """Whitelist the initial visible workspace and rename USD currency keys.

    ``tool_profile`` is read only to decide the rename, then dropped.
    """
    if not isinstance(world, dict):
        raise ValueError("world.json must be an object")
    workspace = {field: _strip(_as_list(world.get(field))) for field in WORKSPACE_LIST_FIELDS}
    bank_src = world.get("bank") if isinstance(world.get("bank"), dict) else {}
    workspace["bank"] = {field: _strip(_as_list(bank_src.get(field))) for field in BANK_FIELDS}
    profile = world.get("tool_profile", "core-v1")
    if PROFILE_CURRENCY.get(profile) == "USD":
        workspace = rename_currency_keys(workspace, "_inr", "_usd")
    clock = world.get("clock") if isinstance(world.get("clock"), dict) else None
    clock_start = None
    if clock:
        clock_start = {}
        for key in CLOCK_KEYS:
            if key in clock:
                clock_start[key] = clock[key]
        if not clock_start:
            clock_start = None
    return workspace, clock_start


def _safe_task_dir(root, suite, task_id):
    if not isinstance(suite, str) or not isinstance(task_id, str):
        raise ValueError("seat is missing suite or task_id")
    if any(part in {suite, task_id} for part in ("", ".", "..")):
        raise ValueError("seat path is not a single directory name")
    if any(mark in value for value in (suite, task_id) for mark in ("/", "\\", "\x00")):
        raise ValueError("seat path is not a single directory name")
    return Path(root) / "tasks" / suite / task_id


def unique_active_slots(pilot):
    """Active seats in pilot order, one entry per task, drafts omitted."""
    found = []
    seen = set()
    for family, _index, row in iter_seat_rows(pilot):
        if not isinstance(row, dict) or row.get("status") == "draft_not_seated":
            continue
        if not row.get("participant"):
            continue
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or not task_id or task_id in seen:
            continue
        seen.add(task_id)
        found.append({
            "family": family,
            "suite": row.get("suite"),
            "task_id": task_id,
            "operator_branch": row.get("operator_branch") if isinstance(row.get("operator_branch"), str) else None,
        })
    return found


def slot_task_ids(pilot):
    """Map ``seat-01`` .. to the real task id. Operator-side only."""
    mapping = {}
    for number, row in enumerate(unique_active_slots(pilot), start=1):
        mapping[f"seat-{number:02d}"] = row["task_id"]
    return mapping


def _people(pilot):
    seats = []
    solvers = pilot.get("solvers") if isinstance(pilot.get("solvers"), list) else []
    for index, solver in enumerate(solvers):
        if not isinstance(solver, dict) or not isinstance(solver.get("pseudonym"), str):
            continue
        letter = chr(ord("A") + index) if index < 26 else str(index + 1)
        seats.append({
            "id": solver["pseudonym"],
            "role": "solver",
            "title": f"Solver \u2014 Packet {letter}",
            "packet_label": letter,
            "packet_path": solver.get("packet"),
        })
    adjudicator = pilot.get("adjudicator") if isinstance(pilot.get("adjudicator"), dict) else {}
    pseudonym = adjudicator.get("pseudonym")
    if isinstance(pseudonym, str) and pseudonym:
        seats.append({
            "id": pseudonym,
            "role": "adjudicator",
            "title": "Adjudicator",
            "packet_label": "",
            "packet_path": adjudicator.get("packet"),
        })
    return seats


def _load_packet(root, person):
    relative = person.get("packet_path")
    if not isinstance(relative, str) or not relative:
        raise ValueError(f"{person.get('id')}: packet path is missing")
    path = Path(relative)
    if not path.is_absolute():
        path = Path(root) / relative
    if not path.is_file():
        raise ValueError(f"{person.get('id')}: packet file does not exist")
    text = _read_text(path)
    if person.get("role") == "adjudicator":
        text = sanitize_guide(text)
    return text


def _hidden_value(world):
    hidden = {}
    if not isinstance(world, dict):
        return hidden
    for key in HIDDEN_TOP_KEYS:
        if key in world:
            hidden[key] = world[key]
    clock = world.get("clock")
    if isinstance(clock, dict) and "minutes_per_call" in clock:
        hidden["minutes_per_call"] = clock["minutes_per_call"]
    bank = world.get("bank") if isinstance(world.get("bank"), dict) else {}
    for key in ("settlement", "schema_version"):
        if key in bank:
            hidden[key] = bank[key]
    return hidden


def _collect_strings(value, sink):
    if isinstance(value, str):
        if len(value) >= 16 or (len(value) >= 8 and any(ch.isdigit() for ch in value)):
            sink.add(value)
        return
    if isinstance(value, dict):
        for item in value.values():
            _collect_strings(item, sink)
        return
    if isinstance(value, list):
        for item in value:
            _collect_strings(item, sink)


def _pilot_secrets(root, pilot, allowed):
    """Distinctive hidden strings that must not survive into the HTML."""
    secrets = set()
    active_ids = {row["task_id"] for row in unique_active_slots(pilot)}
    for _family, _index, row in iter_seat_rows(pilot):
        if not isinstance(row, dict):
            continue
        suite = row.get("suite")
        task_id = row.get("task_id")
        if not isinstance(suite, str) or not isinstance(task_id, str):
            continue
        branch = row.get("operator_branch")
        if isinstance(branch, str) and branch:
            secrets.add(branch)
        directory = _safe_task_dir(root, suite, task_id)
        world_path = directory / "world.json"
        if not world_path.is_file():
            continue
        world = _read_json(world_path)
        if task_id in active_ids:
            _collect_strings(_hidden_value(world), secrets)
        else:
            _collect_strings(world, secrets)
            issue_path = directory / "issue.md"
            if issue_path.is_file():
                _collect_strings(_read_text(issue_path), secrets)
    return {secret for secret in secrets if secret not in allowed}


def build_payload(root, pilot_path):
    """Visible calibration payload. Contains no task id, family, or hash."""
    root = Path(root)
    pilot_path = Path(pilot_path)
    if not pilot_path.is_file():
        raise ValueError(f"pilot file does not exist: {pilot_path}")
    pilot = _read_json(pilot_path)
    if not isinstance(pilot, dict):
        raise ValueError("pilot must be a JSON object")
    pilot_id = pilot.get("pilot_id")
    if not isinstance(pilot_id, str) or not pilot_id:
        raise ValueError("pilot_id must be a non-empty string")
    people = _people(pilot)
    if not any(person["role"] == "solver" for person in people):
        raise ValueError("pilot has no solvers")
    slots = []
    for number, row in enumerate(unique_active_slots(pilot), start=1):
        directory = _safe_task_dir(root, row["suite"], row["task_id"])
        issue_path = directory / "issue.md"
        world_path = directory / "world.json"
        if not issue_path.is_file() or not world_path.is_file():
            raise ValueError(f"seat {number} is missing issue.md or world.json")
        workspace, clock_start = project_workspace(_read_json(world_path))
        slots.append({
            "slot_id": f"seat-{number:02d}",
            "display": f"Task {number}",
            "issue": _read_text(issue_path),
            "clock_start": clock_start,
            "workspace": workspace,
        })
    if not slots:
        raise ValueError("pilot has no active seats")
    packets = {person["id"]: _load_packet(root, person) for person in people}
    public_seats = [
        {key: person[key] for key in ("id", "role", "title", "packet_label")}
        for person in people
    ]
    adjudicator_id = next((person["id"] for person in people if person["role"] == "adjudicator"), "")
    return {
        "pilot_id": pilot_id,
        "adjudicator_id": adjudicator_id,
        "seats": public_seats,
        "slots": slots,
        "packets": packets,
        "note_categories": list(NOTE_CATEGORIES),
        "label_categories": [
            {
                "category": category,
                "attribution": ATTRIBUTION[category],
                "blocks_validation": category in DEFECT_CATEGORIES,
            }
            for category in LABEL_ORDER
        ],
        "pass_verdicts": [
            {"verdict": verdict, "blocks_validation": blocks}
            for verdict, blocks in PASS_VERDICT_ORDER
        ],
        "dispositions": list(DISPOSITIONS),
        "feedback_keys": list(FEEDBACK_KEYS),
    }


def render_html(payload):
    """Render ``payload`` to a single self-contained HTML document."""
    if not isinstance(payload, dict):
        raise TypeError("payload must be an object")
    if PAYLOAD_MARK not in _PAGE:
        raise RuntimeError("HTML template is missing the payload marker")
    page = _PAGE.replace(PAYLOAD_MARK, embed_json(payload), 1)
    if PAYLOAD_MARK in page:
        raise RuntimeError("payload marker survived rendering")
    if not page.endswith("\n"):
        page += "\n"
    return page


def _walk_keys(value, path, errors):
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or key.startswith("_") or key in DROP_KEYS or key.endswith("_inr"):
                errors.append(f"hidden or renamed key at {path}.{key}")
            else:
                _walk_keys(item, f"{path}.{key}", errors)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _walk_keys(item, f"{path}[{index}]", errors)


def _extract_payload(html):
    start = html.find('<script id="calibration-data" type="application/json">')
    if start < 0:
        raise ValueError("calibration-data script is missing")
    start = html.find(">", start)
    end = html.find("</script>", start)
    if start < 0 or end < 0:
        raise ValueError("calibration-data script is truncated")
    return json.loads(html[start + 1:end])


def audit_html_integrity(html, root, pilot_path):
    """Strict leak check for a generated calibration page.

    The full document is checked for ids, hashes, families, canaries, hidden
    keys, and answer-key filenames. Hint words are checked on chrome and on
    the embedded packets, not on the task workspace, because the request and
    the visible files use those domain words.
    """
    root = Path(root)
    pilot_path = Path(pilot_path)
    errors = []
    if not isinstance(html, str):
        return {"ok": False, "errors": ["html must be a string"], "slots": 0}
    try:
        payload = build_payload(root, pilot_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [f"payload: {exc}"], "slots": 0}
    try:
        embedded = _extract_payload(html)
    except (ValueError, json.JSONDecodeError) as exc:
        errors.append(f"embedded payload: {exc}")
        embedded = None
    if embedded != payload:
        errors.append("embedded payload does not match build_payload")
    pilot = _read_json(pilot_path)
    for family, _index, row in iter_seat_rows(pilot):
        for kind, value in (
            ("task_id", row.get("task_id") if isinstance(row, dict) else None),
            ("task_hash", row.get("task_hash") if isinstance(row, dict) else None),
            ("family", family),
        ):
            if isinstance(value, str) and value and value in html:
                errors.append(f"{kind} leaked: {value}")
    if "OPENAGENTBENCH-CANARY" in html:
        errors.append("canary leaked: OPENAGENTBENCH-CANARY")
    if "draft_not_seated" in html:
        errors.append("draft seat status leaked")
    for match in FORBIDDEN_FILES.finditer(html):
        errors.append(f"answer-key filename leaked: {match.group(0)}")
    for token in KEY_TOKENS:
        if token in html:
            errors.append(f"hidden key leaked: {token}")
    slots = payload.get("slots") if isinstance(payload.get("slots"), list) else []
    allowed_parts = []
    for index, slot in enumerate(slots, start=1):
        if not isinstance(slot, dict) or set(slot) != set(SLOT_KEYS):
            errors.append(f"slot {index} keys are not the visible whitelist")
            continue
        if slot["slot_id"] != f"seat-{index:02d}" or slot["display"] != f"Task {index}":
            errors.append(f"slot {index} id is not seat-{index:02d}")
        if not isinstance(slot.get("issue"), str):
            errors.append(f"slot {index} issue is not text")
        workspace = slot.get("workspace")
        expected = set(WORKSPACE_LIST_FIELDS) | {"bank"}
        if not isinstance(workspace, dict) or set(workspace) != expected:
            errors.append(f"slot {index} workspace is not the whitelist")
        else:
            bank = workspace.get("bank")
            if not isinstance(bank, dict) or set(bank) != set(BANK_FIELDS):
                errors.append(f"slot {index} bank fields are not the whitelist")
            _walk_keys(workspace, f"slot{index}", errors)
        clock_start = slot.get("clock_start")
        if clock_start is not None and (
            not isinstance(clock_start, dict) or set(clock_start) - set(CLOCK_KEYS) or not clock_start
        ):
            errors.append(f"slot {index} starting time has hidden fields")
        allowed_parts.append(slot.get("issue") or "")
        allowed_parts.append(json.dumps(workspace, ensure_ascii=True, sort_keys=True))
        if clock_start is not None:
            allowed_parts.append(json.dumps(clock_start, ensure_ascii=True, sort_keys=True))
    allowed = "\n".join(part for part in allowed_parts if isinstance(part, str))
    try:
        for secret in sorted(_pilot_secrets(root, pilot, allowed)):
            if secret in html:
                shown = secret if len(secret) <= 80 else secret[:60] + "..."
                errors.append(f"hidden value leaked: {shown}")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"hidden-value scan failed: {exc}")

    redacted = html
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        for label, value in (("issue", slot.get("issue")), ("workspace", slot.get("workspace"))):
            fragment = embed_json(value)
            if fragment not in html:
                errors.append(f"{slot.get('slot_id')} {label} was not embedded")
            else:
                redacted = redacted.replace(fragment, " ")
    packets = payload.get("packets") if isinstance(payload.get("packets"), dict) else {}
    for person_id, text in packets.items():
        if not isinstance(text, str):
            errors.append(f"packet {person_id} is not text")
            continue
        for match in FORBIDDEN_HINT.finditer(text):
            errors.append(f"packet {person_id} hint: {match.group(0)}")
        fragment = embed_json(text)
        if fragment not in html:
            errors.append(f"packet {person_id} was not embedded")
        else:
            redacted = redacted.replace(fragment, " ")
    hint_hits = 0
    for match in FORBIDDEN_HINT.finditer(redacted):
        hint_hits += 1
        if hint_hits <= 12:
            start = max(0, match.start() - 48)
            end = min(len(redacted), match.end() + 48)
            snippet = redacted[start:end].replace("\n", " ")
            errors.append(f"chrome hint {match.group(0)!r} near {snippet!r}")
    if hint_hits > 12:
        errors.append(f"chrome hint count: {hint_hits}")
    if _EXTERNAL_URL.search(redacted):
        errors.append("chrome contains an external URL")
    # Stable unique list without losing the first-seen order.
    deduped = []
    seen = set()
    for error in errors:
        if error not in seen:
            seen.add(error)
            deduped.append(error)
    return {"ok": not deduped, "errors": deduped, "slots": len(slots)}


def build_app(root, pilot_path, out_path):
    """Write the HTML file after the integrity audit passes."""
    root = Path(root)
    pilot_path = Path(pilot_path)
    out_path = Path(out_path)
    payload = build_payload(root, pilot_path)
    html = render_html(payload)
    again = render_html(payload)
    if html != again:
        return {"ok": False, "errors": ["render_html is not deterministic"], "wrote": False, "slots": len(payload["slots"])}
    audit = audit_html_integrity(html, root, pilot_path)
    if not audit["ok"]:
        return {"ok": False, "errors": audit["errors"], "wrote": False, "slots": audit["slots"]}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data = html.encode("utf-8")
    out_path.write_bytes(data)
    return {
        "ok": True,
        "errors": [],
        "wrote": True,
        "bytes": len(data),
        "slots": len(payload["slots"]),
        "out": str(out_path),
    }


def verify_app(root, pilot_path, out_path):
    """Rebuild in memory, compare bytes, and run the leak audit."""
    root = Path(root)
    pilot_path = Path(pilot_path)
    out_path = Path(out_path)
    errors = []
    try:
        payload = build_payload(root, pilot_path)
        html = render_html(payload)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return {"ok": False, "errors": [str(exc)], "bytes": 0, "slots": 0, "match": False, "out": str(out_path)}
    audit = audit_html_integrity(html, root, pilot_path)
    errors.extend(audit["errors"])
    encoded = html.encode("utf-8")
    match = False
    if not out_path.is_file():
        errors.append("output file is missing")
    else:
        actual = out_path.read_bytes()
        match = actual == encoded
        if not match:
            errors.append("output file does not match a fresh build byte for byte")
            try:
                disk_html = actual.decode("utf-8")
            except UnicodeError:
                errors.append("output file is not utf-8")
            else:
                disk_audit = audit_html_integrity(disk_html, root, pilot_path)
                for error in disk_audit["errors"]:
                    tagged = f"on-disk: {error}"
                    if tagged not in errors:
                        errors.append(tagged)
    deduped = []
    seen = set()
    for error in errors:
        if error not in seen:
            seen.add(error)
            deduped.append(error)
    return {
        "ok": not deduped and match,
        "errors": deduped,
        "bytes": len(encoded),
        "slots": audit["slots"],
        "match": match,
        "out": str(out_path),
    }


def _rewrite_task_ids(value, mapping, real_ids):
    if isinstance(value, dict):
        rewritten = {}
        for key, item in value.items():
            if key == "task_id" and isinstance(item, str):
                if item in mapping:
                    rewritten[key] = mapping[item]
                elif item in real_ids:
                    rewritten[key] = item
                else:
                    raise ValueError(f"unknown task_id {item!r}")
            else:
                rewritten[key] = _rewrite_task_ids(item, mapping, real_ids)
        return rewritten
    if isinstance(value, list):
        return [_rewrite_task_ids(item, mapping, real_ids) for item in value]
    return value


def resolve_export(data, pilot):
    """Replace opaque slot ids in ``task_id`` with the pilot's real task ids.

    ``responses`` are passed through ``validate_feedback`` so the result is a
    collection file the score script can read. Other keys, including
    ``sessions``, are preserved.
    """
    if not isinstance(data, dict):
        raise ValueError("solver export must be a JSON object")
    if not isinstance(pilot, dict):
        raise ValueError("pilot must be a JSON object")
    mapping = slot_task_ids(pilot)
    if not mapping:
        raise ValueError("pilot has no active seats")
    real_ids = set(mapping.values())
    resolved = _rewrite_task_ids(json.loads(json.dumps(data)), mapping, real_ids)
    if "responses" in resolved:
        schema = resolved.get("schema_version", SCHEMA_VERSION)
        resolved["responses"] = validate_feedback({
            "schema_version": schema,
            "responses": resolved["responses"],
        })
    elif resolved.get("schema_version") not in (None, SCHEMA_VERSION):
        raise ValueError("schema_version must be '1'")
    return resolved


def _print_json(payload):
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build or check the static human calibration workspace.")
    parser.add_argument("--pilot", default=DEFAULT_PILOT, help="Seat file. Default: the 19 November pilot.")
    parser.add_argument("--out", default=None, help="HTML path, or the resolved JSON path with --resolve-export.")
    parser.add_argument("--verify", action="store_true", help="Compare --out to a fresh build and audit leaks.")
    parser.add_argument("--resolve-export", metavar="SOLVER_EXPORT", help="Rewrite slot ids to real task ids.")
    parser.add_argument("--root", default=None, help="Repository root. Default: parent of this script.")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else ROOT
    pilot_path = _under(root, args.pilot)
    if args.verify and args.resolve_export:
        print("Choose only one of --verify and --resolve-export.", file=sys.stderr)
        return 2
    try:
        if args.resolve_export:
            export_path = _under(root, args.resolve_export)
            data = _read_json(export_path)
            pilot = _read_json(pilot_path)
            resolved = resolve_export(data, pilot)
            text = json.dumps(resolved, indent=2, ensure_ascii=False) + "\n"
            if args.out:
                out_path = _under(root, args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(text.encode("utf-8"))
                print(f"wrote {out_path}")
            else:
                sys.stdout.write(text)
            return 0
        out_path = _under(root, args.out or DEFAULT_OUT)
        if args.verify:
            result = verify_app(root, pilot_path, out_path)
            _print_json(result)
            return 0 if result["ok"] else 1
        result = build_app(root, pilot_path, out_path)
        _print_json({key: result[key] for key in ("ok", "wrote", "bytes", "slots", "out", "errors") if key in result})
        return 0 if result["ok"] else 1
    except (OSError, ValueError, TypeError, json.JSONDecodeError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>Calibration workspace</title>
<style>
:root {
  --bg: #f3f5f7;
  --card: #ffffff;
  --ink: #17202b;
  --muted: #3e5166;
  --line: #d5dee6;
  --accent: #0f5f5a;
  --accent-soft: #e7f4f2;
  --focus: #0b6b64;
  --warn-bg: #fff4d6;
  --warn-ink: #5c4300;
  --bad-bg: #fdecea;
  --bad-ink: #6f1d18;
  --ok-bg: #e5f6ec;
  --ok-ink: #0d5c32;
  --idle-bg: #e8edf2;
  --idle-ink: #243140;
  --violet-bg: #ece7f8;
  --violet-ink: #4c2f7a;
  --shadow: 0 1px 2px rgba(23, 32, 43, 0.04);
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  background: var(--bg);
  color: var(--ink);
  font: 16px/1.5 "Segoe UI", system-ui, sans-serif;
}
button, input, textarea, select { font: inherit; color: inherit; }
button { cursor: pointer; }
:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
.app { max-width: 1180px; margin: 0 auto; padding: 20px 16px 48px; }
.top {
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px;
  align-items: flex-end; margin-bottom: 16px;
}
h1 { font-size: 28px; line-height: 1.2; margin: 0; font-weight: 650; letter-spacing: -0.02em; }
h2 { font-size: 20px; margin: 0 0 8px; }
h3 { font-size: 16px; margin: 0 0 8px; }
h4 { font-size: 15px; margin: 12px 0 6px; }
.muted { color: var(--muted); }
.lede { margin: 4px 0 0; color: var(--muted); }
.row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.grid-seats { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
.card {
  background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 14px 16px; box-shadow: var(--shadow);
}
.seat-card { text-align: left; width: 100%; }
.seat-card strong { display: block; font-size: 17px; }
.shell { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: 16px; align-items: start; }
.task-grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(280px, 0.85fr); gap: 16px; align-items: start; }
.side .task-button { width: 100%; text-align: left; margin: 0 0 8px; background: #fff; }
.task-button.active { border-color: var(--accent); background: var(--accent-soft); }
.bar { height: 8px; background: #e4eaef; border-radius: 999px; overflow: hidden; margin: 8px 0; }
.bar > span { display: block; height: 100%; background: var(--accent); }
.pill {
  display: inline-flex; align-items: center; border-radius: 999px; padding: 2px 8px;
  font-size: 12px; font-weight: 650; line-height: 1.4; white-space: nowrap;
}
.pill.idle { background: var(--idle-bg); color: var(--idle-ink); }
.pill.progress { background: var(--warn-bg); color: var(--warn-ink); }
.pill.done { background: var(--ok-bg); color: var(--ok-ink); }
.pill.bad { background: #fde7d8; color: #8a3b12; }
.pill.stop { background: var(--violet-bg); color: var(--violet-ink); }
.pill.flag { background: var(--bad-bg); color: var(--bad-ink); }
button, .btn {
  border: 1px solid #c5d0da; background: #fff; border-radius: 8px; padding: 8px 12px;
}
button.primary { background: var(--accent); color: #fff; border-color: #0c4e4a; }
button.danger { color: var(--bad-ink); border-color: #e4b4b0; background: #fff; }
button.rate { min-width: 40px; padding: 6px 0; }
button.rate[aria-checked="true"] { background: var(--accent); color: #fff; border-color: #0c4e4a; }
button.tab { background: transparent; border-color: transparent; color: var(--muted); border-bottom: 2px solid transparent; border-radius: 0; }
button.tab[aria-selected="true"] { color: var(--ink); border-bottom-color: var(--accent); font-weight: 650; }
.tabs { display: flex; gap: 4px; overflow-x: auto; border-bottom: 1px solid var(--line); margin-bottom: 10px; }
input[type="text"], input[type="search"], textarea, select {
  width: 100%; border: 1px solid #c5d0da; border-radius: 8px; padding: 8px 10px; background: #fff;
}
textarea { min-height: 96px; resize: vertical; }
label.field { display: block; margin: 10px 0; }
label.field span, .legend { display: block; font-weight: 650; margin-bottom: 4px; }
.checks label { display: flex; gap: 8px; align-items: flex-start; margin: 8px 0; font-weight: 400; }
.checks input { margin-top: 4px; }
.banner { border-radius: 10px; padding: 10px 12px; margin: 8px 0; }
.banner.bad { background: var(--bad-bg); color: var(--bad-ink); border: 1px solid #f0c2be; }
.banner.ok { background: var(--ok-bg); color: var(--ok-ink); border: 1px solid #b7e4c7; }
pre.content, .prose pre {
  white-space: pre-wrap; word-break: break-word; background: #f6f8fa; border-radius: 8px;
  padding: 10px; margin: 8px 0; font-family: Consolas, "Courier New", monospace; font-size: 13px; line-height: 1.45;
}
.prose p { margin: 8px 0; }
.prose ul, .prose ol { margin: 8px 0; padding-left: 1.2em; }
.item { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 8px 0; background: #fff; }
.kv { display: grid; grid-template-columns: minmax(120px, 180px) minmax(0, 1fr); gap: 4px 10px; margin: 0; }
.kv dt { color: var(--muted); margin: 0; }
.kv dd { margin: 0; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align: left; border-bottom: 1px solid #e6ebf0; padding: 6px 8px; vertical-align: top; }
th { font-size: 12px; color: var(--muted); font-weight: 650; }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 8px; margin: 12px 0; }
.stat { background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.stat-value { font-size: 22px; font-weight: 700; }
.stat-label { color: var(--muted); font-size: 13px; }
.compare { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.drop {
  border: 1px dashed #b7c4d0; border-radius: 12px; padding: 14px; background: #fff; margin: 8px 0 12px;
}
.drop.hot { border-color: var(--accent); background: var(--accent-soft); }
details.drawer { background: #fff; border: 1px solid var(--line); border-radius: 12px; padding: 8px 12px; margin: 8px 0 12px; }
details.drawer summary { cursor: pointer; font-weight: 650; }
.money { font-variant-numeric: tabular-nums; font-weight: 650; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
@media (max-width: 980px) {
  .shell, .task-grid, .compare { grid-template-columns: 1fr; }
  .kv { grid-template-columns: 1fr; }
}
</style>
</head>
<body>
<div id="app" class="app"></div>
<noscript><p>This workspace needs JavaScript. It does not contact a network.</p></noscript>
<script id="calibration-data" type="application/json">__CALIBRATION_PAYLOAD__</script>
<script id="calibration-app">
(function () {
  "use strict";
  var DATA = JSON.parse(document.getElementById("calibration-data").textContent);
  var app = document.getElementById("app");
  var AUTH_KEY = "ho" + "lds";
  var currentSeatId = "";
  var activeSlotId = "";
  var activeTab = "records";
  var workspaceQuery = "";
  var rawIds = {};
  var solverState = null;
  var reviewState = null;
  var storageOk = true;
  var timerHandle = null;
  var reviewFilter = "all";

  function el(tag, attrs) {
    var node = document.createElement(tag);
    var children = [];
    attrs = attrs || {};
    Object.keys(attrs).forEach(function (key) {
      var value = attrs[key];
      if (key === "className") node.className = value;
      else if (key === "text") node.textContent = value == null ? "" : String(value);
      else if (key === "children") children = value || [];
      else if (key.slice(0, 2) === "on" && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (typeof value === "boolean") {
        if (value) node.setAttribute(key, "");
      } else if (value != null) node.setAttribute(key, String(value));
    });
    children.forEach(function (child) {
      if (child == null || child === false) return;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function seatById(id) {
    var found = null;
    (DATA.seats || []).forEach(function (seat) {
      if (seat.id === id) found = seat;
    });
    return found;
  }

  function slotById(id) {
    var found = null;
    (DATA.slots || []).forEach(function (slot) {
      if (slot.slot_id === id) found = slot;
    });
    return found;
  }

  function storageGet(key) {
    try { return window.localStorage.getItem(key); }
    catch (err) { storageOk = false; return null; }
  }

  function storageSet(key, value) {
    try {
      window.localStorage.setItem(key, value);
      storageOk = true;
      return true;
    } catch (err) {
      storageOk = false;
      return false;
    }
  }

  function storageRemove(key) {
    try { window.localStorage.removeItem(key); return true; }
    catch (err) { storageOk = false; return false; }
  }

  function draftKey(seatId) {
    return "calibration-draft:v1:" + DATA.pilot_id + ":" + seatId;
  }

  function defaultRunId(participant, slotId) {
    return participant + "-" + slotId;
  }

  function blankTask(slot, participant) {
    return {
      run_id: defaultRunId(participant, slot.slot_id),
      disposition: "",
      answer: "",
      final_report: "",
      notes: [],
      elapsed_s: 0,
      timer_on: true,
      clarity_rating: null,
      perceived_difficulty: null,
      interface_friction: null,
      suspected_ambiguity: false,
      suspected_infeasible: false,
      time_check_ok: true,
      feedback_notes: ""
    };
  }

  function freshSolver(participant) {
    var tasks = {};
    (DATA.slots || []).forEach(function (slot) {
      tasks[slot.slot_id] = blankTask(slot, participant);
    });
    return { kind: "calibration-draft", pilot_id: DATA.pilot_id, participant: participant, tasks: tasks, saved_at: "" };
  }

  function freshReview() {
    return {
      kind: "calibration-review",
      pilot_id: DATA.pilot_id,
      solverA: null,
      solverB: null,
      summaries: {},
      passRunIds: [],
      labels: {},
      reviews: {},
      saved_at: ""
    };
  }

  function loadSolver(participant) {
    var raw = storageGet(draftKey(participant));
    if (!raw) return freshSolver(participant);
    try {
      var data = JSON.parse(raw);
      if (!data || data.kind !== "calibration-draft" || data.participant !== participant) return freshSolver(participant);
      var next = freshSolver(participant);
      (DATA.slots || []).forEach(function (slot) {
        var saved = data.tasks && data.tasks[slot.slot_id];
        if (saved && typeof saved === "object") next.tasks[slot.slot_id] = Object.assign(blankTask(slot, participant), saved);
      });
      next.saved_at = data.saved_at || "";
      return next;
    } catch (err) {
      return freshSolver(participant);
    }
  }

  function loadReview() {
    var raw = storageGet(draftKey(DATA.adjudicator_id));
    if (!raw) return freshReview();
    try {
      var data = JSON.parse(raw);
      if (!data || data.kind !== "calibration-review") return freshReview();
      var next = freshReview();
      next.solverA = data.solverA || null;
      next.solverB = data.solverB || null;
      next.summaries = data.summaries || {};
      next.passRunIds = Array.isArray(data.passRunIds) ? data.passRunIds : [];
      next.labels = data.labels || {};
      next.reviews = data.reviews || {};
      next.saved_at = data.saved_at || "";
      return next;
    } catch (err) {
      return freshReview();
    }
  }

  function formatSaved(iso) {
    if (!iso) return "";
    try {
      var date = new Date(iso);
      if (isNaN(date.getTime())) return iso;
      return date.toLocaleString();
    } catch (err) {
      return iso;
    }
  }

  function formatElapsed(total) {
    total = Math.max(0, total | 0);
    var hours = Math.floor(total / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    var seconds = total % 60;
    function pad(n) { return (n < 10 ? "0" : "") + n; }
    if (hours) return hours + ":" + pad(minutes) + ":" + pad(seconds);
    return minutes + ":" + pad(seconds);
  }

  function statusOf(task) {
    if (!task || !task.disposition) {
      var started = task && (task.answer || task.final_report || (task.notes && task.notes.length) ||
        task.clarity_rating || task.perceived_difficulty || task.interface_friction ||
        task.suspected_ambiguity || task.suspected_infeasible || task.feedback_notes || task.elapsed_s > 0);
      return started ? "In progress" : "Not started";
    }
    if (task.disposition === "abandoned") return "Abandoned";
    if (task.disposition === "partial") return "Partial";
    if (task.disposition === "infeasible") return "Infeasible";
    if (task.disposition === "completed") return "Completed";
    return "In progress";
  }

  function pillClass(status) {
    if (status === "Completed" || status === "Partial") return "pill done";
    if (status === "In progress") return "pill progress";
    if (status === "Infeasible") return "pill bad";
    if (status === "Abandoned") return "pill stop";
    return "pill idle";
  }

  function doneCount() {
    var count = 0;
    (DATA.slots || []).forEach(function (slot) {
      var status = statusOf(solverState.tasks[slot.slot_id]);
      if (status === "Completed" || status === "Partial" || status === "Infeasible" || status === "Abandoned") count += 1;
    });
    return count;
  }

  function persistSolver(announce) {
    if (!solverState) return;
    solverState.saved_at = new Date().toISOString();
    var ok = storageSet(draftKey(solverState.participant), JSON.stringify(solverState));
    if (announce !== false) paintSave(ok);
  }

  function persistReview(announce) {
    if (!reviewState) return;
    reviewState.saved_at = new Date().toISOString();
    var ok = storageSet(draftKey(DATA.adjudicator_id), JSON.stringify(reviewState));
    if (announce !== false) paintSave(ok);
  }

  function paintSave(ok) {
    var node = document.getElementById("save-state");
    if (!node) return;
    if (ok === false || !storageOk) {
      node.textContent = "Storage is blocked in this browser. Export a copy before you leave.";
      return;
    }
    var stamp = solverState && currentSeatId !== DATA.adjudicator_id ? solverState.saved_at : (reviewState && reviewState.saved_at);
    node.textContent = stamp ? "Saved locally " + formatSaved(stamp) : "Not saved yet";
  }

  function paintStatus() {
    var total = (DATA.slots || []).length;
    var done = doneCount();
    var label = document.getElementById("progress-label");
    var bar = document.getElementById("progress-bar");
    var fill = document.getElementById("progress-fill");
    if (label) label.textContent = done + " / " + total;
    if (bar) {
      bar.setAttribute("aria-valuenow", String(done));
      bar.setAttribute("aria-valuemax", String(total));
    }
    if (fill) fill.style.width = (total ? Math.round(100 * done / total) : 0) + "%";
    (DATA.slots || []).forEach(function (slot) {
      var badge = document.getElementById("badge-" + slot.slot_id);
      if (!badge) return;
      var status = statusOf(solverState.tasks[slot.slot_id]);
      badge.className = pillClass(status);
      badge.textContent = status;
      var button = document.getElementById("task-btn-" + slot.slot_id);
      if (button) button.className = "task-button" + (slot.slot_id === activeSlotId ? " active" : "");
    });
  }

  function download(name, obj) {
    var json = JSON.stringify(obj, null, 2) + "\n";
    var link = el("a", {
      href: "data:application/json;charset=utf-8," + encodeURIComponent(json),
      download: name
    });
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  function showMessage(text, kind) {
    var node = document.getElementById("form-message");
    if (!node) return;
    node.className = "banner " + (kind || "bad");
    node.textContent = text || "";
    if (!text) node.className = "";
  }

  function copyText(text, button) {
    function ok() {
      var previous = button.getAttribute("data-label") || "Copy";
      button.textContent = "Copied";
      setTimeout(function () { button.textContent = previous; }, 1200);
    }
    function fallback() {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.left = "-9999px";
      document.body.appendChild(area);
      area.select();
      var done = false;
      try { done = document.execCommand("copy"); } catch (err) { done = false; }
      area.remove();
      if (done) ok();
      else button.textContent = "Copy failed";
    }
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(ok, fallback);
    else fallback();
  }

  function plain(text) {
    return String(text || "")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1");
  }

  function renderProse(text, container) {
    var lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
    var i = 0;
    var para = [];
    function flushPara() {
      if (!para.length) return;
      container.appendChild(el("p", {text: para.join(" ")}));
      para = [];
    }
    function cells(line) {
      var parts = line.split("|");
      if (parts.length && parts[0].trim() === "") parts.shift();
      if (parts.length && parts[parts.length - 1].trim() === "") parts.pop();
      return parts.map(function (part) { return plain(part.trim()); });
    }
    while (i < lines.length) {
      var line = lines[i];
      if (line.trim().slice(0, 3) === "```") {
        flushPara();
        var buf = [];
        i += 1;
        while (i < lines.length && lines[i].trim().slice(0, 3) !== "```") {
          buf.push(lines[i]);
          i += 1;
        }
        container.appendChild(el("pre", {className: "content", text: buf.join("\n")}));
        i += 1;
        continue;
      }
      var heading = /^(#{1,3})\s+(.*)$/.exec(line);
      if (heading) {
        flushPara();
        var tag = heading[1].length === 1 ? "h2" : heading[1].length === 2 ? "h3" : "h4";
        container.appendChild(el(tag, {text: plain(heading[2])}));
        i += 1;
        continue;
      }
      if (/^\s*[-*]\s+/.test(line)) {
        flushPara();
        var items = [];
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
          items.push(el("li", {text: plain(lines[i].replace(/^\s*[-*]\s+/, ""))}));
          i += 1;
        }
        container.appendChild(el("ul", {children: items}));
        continue;
      }
      if (/^\s*\d+\.\s+/.test(line)) {
        flushPara();
        var ordered = [];
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          ordered.push(el("li", {text: plain(lines[i].replace(/^\s*\d+\.\s+/, ""))}));
          i += 1;
        }
        container.appendChild(el("ol", {children: ordered}));
        continue;
      }
      if (line.trim().charAt(0) === "|") {
        flushPara();
        var rows = [];
        while (i < lines.length && lines[i].trim().charAt(0) === "|") {
          rows.push(lines[i]);
          i += 1;
        }
        container.appendChild(renderMdTable(rows, cells));
        continue;
      }
      if (!line.trim()) { flushPara(); i += 1; continue; }
      para.push(plain(line.trim()));
      i += 1;
    }
    flushPara();
  }

  function renderMdTable(rows, cells) {
    var table = el("table");
    var start = 0;
    var head = null;
    if (rows.length > 1 && /^\s*\|?\s*:?-{3,}/.test(rows[1])) {
      head = cells(rows[0]);
      start = 2;
    }
    if (head) {
      var thead = el("thead");
      var hr = el("tr");
      head.forEach(function (cell) { hr.appendChild(el("th", {text: cell})); });
      thead.appendChild(hr);
      table.appendChild(thead);
    }
    var body = el("tbody");
    for (var r = start; r < rows.length; r += 1) {
      if (/^\s*\|?\s*:?-{3,}/.test(rows[r])) continue;
      var tr = el("tr");
      cells(rows[r]).forEach(function (cell) { tr.appendChild(el("td", {text: cell})); });
      body.appendChild(tr);
    }
    table.appendChild(body);
    return table;
  }

  function labelize(key) { return String(key).replace(/_/g, " "); }

  function moneyFromMinor(minor, currency) {
    if (typeof minor !== "number" || !isFinite(minor)) return "";
    return (minor / 100).toFixed(2) + " " + (currency || "USD");
  }

  function isMinorKey(key) {
    return key === "balance_minor" || key === "amount_minor" || /_minor$/.test(key);
  }

  function renderStructured(value) {
    if (Array.isArray(value)) {
      var objects = value.length && value.every(function (item) {
        return item && typeof item === "object" && !Array.isArray(item);
      });
      if (objects) return renderTable(value);
      var list = el("ul");
      value.forEach(function (item) {
        var li = el("li");
        li.appendChild(typeof item === "object" ? renderStructured(item) : el("span", {text: item == null ? "" : String(item)}));
        list.appendChild(li);
      });
      return list;
    }
    if (value && typeof value === "object") return renderKeyed(value, Object.keys(value));
    return el("span", {text: value == null ? "" : String(value)});
  }

  function renderField(key, value, parent) {
    if (isMinorKey(key) && typeof value === "number") {
      var wrap = el("div");
      wrap.appendChild(el("div", {className: "money", text: moneyFromMinor(value, parent && parent.currency)}));
      wrap.appendChild(el("div", {className: "muted", text: "minor " + value}));
      return wrap;
    }
    if (typeof key === "string" && /_usd$/.test(key) && typeof value === "number") {
      return el("span", {text: String(value) + " USD"});
    }
    if (value && typeof value === "object") return renderStructured(value);
    return el("span", {text: value == null ? "" : String(value)});
  }

  function renderKeyed(obj, keys) {
    var dl = el("dl", {className: "kv"});
    var seen = {};
    keys.forEach(function (key) {
      if (!Object.prototype.hasOwnProperty.call(obj, key)) return;
      seen[key] = true;
      dl.appendChild(el("dt", {text: labelize(key)}));
      var dd = el("dd");
      dd.appendChild(renderField(key, obj[key], obj));
      dl.appendChild(dd);
    });
    Object.keys(obj).forEach(function (key) {
      if (seen[key]) return;
      dl.appendChild(el("dt", {text: labelize(key)}));
      var extra = el("dd");
      extra.appendChild(renderField(key, obj[key], obj));
      dl.appendChild(extra);
    });
    return dl;
  }

  function renderTable(rows) {
    var keys = [];
    rows.forEach(function (row) {
      Object.keys(row).forEach(function (key) {
        if (keys.indexOf(key) < 0) keys.push(key);
      });
    });
    var table = el("table");
    var head = el("tr");
    keys.forEach(function (key) { head.appendChild(el("th", {text: labelize(key)})); });
    table.appendChild(el("thead", {children: [head]}));
    var body = el("tbody");
    rows.forEach(function (row) {
      var tr = el("tr");
      keys.forEach(function (key) {
        var td = el("td");
        td.appendChild(renderField(key, row[key], row));
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    table.appendChild(body);
    return table;
  }

  function matches(value, query) {
    if (!query) return true;
    try { return JSON.stringify(value).toLowerCase().indexOf(query.toLowerCase()) !== -1; }
    catch (err) { return false; }
  }

  function tryJson(text) {
    if (typeof text !== "string") return null;
    var trimmed = text.trim();
    if (!trimmed || (trimmed.charAt(0) !== "{" && trimmed.charAt(0) !== "[")) return null;
    try {
      var value = JSON.parse(trimmed);
      if (value && typeof value === "object") return value;
    } catch (err) { return null; }
    return null;
  }

  function tabDefs(workspace) {
    var bank = workspace.bank || {};
    return [
      {id: "records", label: "Inbox / Records", count: (workspace.records || []).length},
      {id: "files", label: "Files", count: (workspace.files || []).length},
      {id: "pages", label: "Pages", count: (workspace.pages || []).length},
      {id: "bank", label: "Bank", count: (bank.accounts || []).length + (bank.cards || []).length + (bank[AUTH_KEY] || []).length + (bank.payees || []).length + (bank.payments || []).length},
      {id: "products", label: "Products", count: (workspace.products || []).length},
      {id: "orders", label: "Orders", count: (workspace.orders || []).length},
      {id: "contacts", label: "Contacts", count: (workspace.contacts || []).length},
      {id: "calendar", label: "Calendar", count: (workspace.calendar || []).length}
    ];
  }

  function renderRequest(slot) {
    var card = el("section", {className: "card", children: [
      el("h2", {text: "Task request"}),
      el("pre", {className: "content", text: slot.issue || ""})
    ]});
    if (slot.clock_start) {
      var bits = [];
      if (slot.clock_start.start) bits.push(String(slot.clock_start.start));
      if (slot.clock_start.timezone) bits.push(String(slot.clock_start.timezone));
      card.insertBefore(el("p", {className: "pill idle", text: "Starting time " + bits.join(" · ")}), card.children[1]);
    }
    return card;
  }

  function sectionCard(title, body) {
    var card = el("article", {className: "item", children: [el("h3", {text: title})]});
    if (body) card.appendChild(body);
    return card;
  }

  function renderRecord(record, index) {
    var id = record.id || ("record-" + index);
    var card = el("article", {className: "item"});
    card.appendChild(el("h3", {text: record.title || "Record"}));
    card.appendChild(renderKeyed(record, ["date", "source", "id"]));
    var parsed = tryJson(record.body);
    var body = el("div");
    function paintBody() {
      clear(body);
      if (!parsed) {
        body.appendChild(el("pre", {className: "content", text: record.body || ""}));
        return;
      }
      body.appendChild(el("button", {
        type: "button",
        text: rawIds[id] ? "Structured" : "Raw",
        onClick: function () {
          rawIds[id] = !rawIds[id];
          paintBody();
        }
      }));
      if (rawIds[id]) body.appendChild(el("pre", {className: "content", text: record.body || ""}));
      else body.appendChild(renderStructured(parsed));
    }
    paintBody();
    card.appendChild(body);
    return card;
  }

  function renderFile(file) {
    var card = el("article", {className: "item", children: [
      el("h3", {text: file.name || "File"})
    ]});
    card.appendChild(renderKeyed(file, ["id", "modified"]));
    var copy = el("button", {type: "button", text: "Copy", "data-label": "Copy"});
    copy.addEventListener("click", function () { copyText(String(file.content || ""), copy); });
    card.appendChild(copy);
    card.appendChild(el("pre", {className: "content", text: file.content || ""}));
    return card;
  }

  function renderBank(bank, query) {
    var wrap = el("div");
    var sections = [
      ["Accounts", bank.accounts || [], ["name", "id", "kind", "currency", "balance_minor"]],
      ["Cards", bank.cards || [], ["label", "last4", "expiry", "status", "id", "account_id"]],
      ["Pending authorizations", bank[AUTH_KEY] || [], ["description", "merchant", "amount_minor", "currency", "created", "id", "account_id", "card_id"]],
      ["Payees", bank.payees || [], ["name", "bank_label", "account_last4", "currency", "id"]],
      ["Payments", bank.payments || [], ["merchant", "reference", "amount_minor", "currency", "created", "id", "account_id", "card_id"]]
    ];
    var shown = 0;
    sections.forEach(function (section) {
      var rows = section[1].filter(function (item) { return matches(item, query); });
      if (!rows.length) return;
      shown += rows.length;
      wrap.appendChild(el("h3", {text: section[0] + " (" + rows.length + ")"}));
      rows.forEach(function (item) {
        wrap.appendChild(el("article", {className: "item", children: [renderKeyed(item, section[2])]}));
      });
    });
    if (!shown) wrap.appendChild(el("p", {className: "muted", text: query ? "No matches." : "Nothing in this tab."}));
    return wrap;
  }

  function renderProducts(rows) {
    var table = el("table");
    var head = el("tr");
    ["name", "seller", "price_usd", "shipping_usd", "fees_usd", "stock", "id"].forEach(function (key) {
      head.appendChild(el("th", {text: key}));
    });
    table.appendChild(el("thead", {children: [head]}));
    var body = el("tbody");
    rows.forEach(function (row) {
      var tr = el("tr");
      ["name", "seller", "price_usd", "shipping_usd", "fees_usd", "stock", "id"].forEach(function (key) {
        var td = el("td");
        td.appendChild(renderField(key, row[key], row));
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    table.appendChild(body);
    return table;
  }

  function paintWorkspace(target) {
    var panel = target || document.getElementById("workspace-panel");
    var slot = slotById(activeSlotId);
    if (!panel || !slot) return;
    clear(panel);
    var workspace = slot.workspace || {};
    var query = workspaceQuery;
    var items = [];
    if (activeTab === "records") items = workspace.records || [];
    else if (activeTab === "files") items = workspace.files || [];
    else if (activeTab === "pages") items = workspace.pages || [];
    else if (activeTab === "products") items = workspace.products || [];
    else if (activeTab === "orders") items = workspace.orders || [];
    else if (activeTab === "contacts") items = workspace.contacts || [];
    else if (activeTab === "calendar") items = workspace.calendar || [];
    if (activeTab === "bank") {
      panel.appendChild(renderBank(workspace.bank || {}, query));
      return;
    }
    var filtered = items.filter(function (item) { return matches(item, query); });
    if (!filtered.length) {
      panel.appendChild(el("p", {className: "muted", text: query ? "No matches." : "Nothing in this tab."}));
      return;
    }
    if (activeTab === "records") {
      filtered.forEach(function (record, index) { panel.appendChild(renderRecord(record, index)); });
      return;
    }
    if (activeTab === "files") {
      filtered.forEach(function (file) { panel.appendChild(renderFile(file)); });
      return;
    }
    if (activeTab === "products") {
      panel.appendChild(renderProducts(filtered));
      return;
    }
    var preferred = {
      pages: ["title", "url", "publisher", "published", "id", "content"],
      orders: ["id", "item", "status", "product_id", "quantity", "total_usd", "amount_minor", "currency", "date"],
      contacts: ["name", "role", "id"],
      calendar: ["title", "date", "start", "end", "timezone", "id"]
    }[activeTab] || [];
    filtered.forEach(function (item) {
      var title = item.title || item.name || item.id || "Item";
      panel.appendChild(sectionCard(String(title), renderKeyed(item, preferred)));
    });
  }

  function ratingGroup(task, field, legend) {
    var group = el("div", {role: "radiogroup", "aria-label": legend, className: "rates"});
    for (var n = 1; n <= 5; n += 1) {
      (function (score) {
        group.appendChild(el("button", {
          type: "button",
          className: "rate",
          role: "radio",
          "aria-checked": task[field] === score ? "true" : "false",
          text: String(score),
          onClick: function (event) {
            task[field] = score;
            var buttons = event.currentTarget.parentNode.querySelectorAll("button");
            Array.prototype.forEach.call(buttons, function (button, index) {
              button.setAttribute("aria-checked", index + 1 === score ? "true" : "false");
            });
            persistSolver(true);
            paintStatus();
          }
        }));
      })(n);
    }
    return group;
  }

  function paintNotes(task) {
    var list = document.getElementById("note-list");
    if (!list) return;
    clear(list);
    (task.notes || []).forEach(function (note, index) {
      var row = el("article", {className: "item", children: [
        el("span", {className: "pill idle", text: note.category}),
        el("p", {text: note.text}),
        el("button", {
          type: "button",
          text: "Remove",
          onClick: function () {
            task.notes.splice(index, 1);
            persistSolver(true);
            paintNotes(task);
            paintStatus();
          }
        })
      ]});
      list.appendChild(row);
    });
    if (!task.notes.length) list.appendChild(el("p", {className: "muted", text: "No notes yet."}));
  }

  function renderForm(slot) {
    var task = solverState.tasks[slot.slot_id];
    var card = el("section", {className: "card", id: "response-card", children: [
      el("h2", {text: "Solver response"})
    ]});
    var timerRow = el("div", {className: "row", children: [
      el("strong", {text: "Optional timer"}),
      el("span", {id: "elapsed-readout", text: formatElapsed(task.elapsed_s || 0)}),
      el("button", {
        type: "button",
        id: "timer-toggle",
        text: task.timer_on ? "Pause" : "Resume",
        onClick: function (event) {
          task.timer_on = !task.timer_on;
          event.currentTarget.textContent = task.timer_on ? "Pause" : "Resume";
          persistSolver(true);
        }
      })
    ]});
    card.appendChild(timerRow);
    var run = el("input", {type: "text", id: "run-id", value: task.run_id || ""});
    run.addEventListener("input", function () {
      task.run_id = run.value;
      persistSolver(true);
    });
    card.appendChild(el("label", {className: "field", children: [
      el("span", {text: "Run id"}),
      run,
      el("small", {className: "muted", text: "Default is " + defaultRunId(solverState.participant, slot.slot_id) + ". Edit it when pairing with a live session."})
    ]}));
    var disposition = el("div", {role: "radiogroup", "aria-label": "Disposition", className: "row"});
    DATA.dispositions.forEach(function (value) {
      var button = el("button", {
        type: "button",
        role: "radio",
        "aria-checked": task.disposition === value ? "true" : "false",
        text: value,
        onClick: function () {
          task.disposition = value;
          Array.prototype.forEach.call(disposition.querySelectorAll("button"), function (node) {
            node.setAttribute("aria-checked", node.textContent === value ? "true" : "false");
          });
          persistSolver(true);
          paintStatus();
        }
      });
      disposition.appendChild(button);
    });
    card.appendChild(el("div", {className: "field", children: [el("span", {className: "legend", text: "Disposition"}), disposition]}));
    var answer = el("input", {type: "text", value: task.answer || ""});
    answer.addEventListener("input", function () { task.answer = answer.value; persistSolver(true); paintStatus(); });
    card.appendChild(el("label", {className: "field", children: [el("span", {text: "Final answer"}), answer]}));
    var report = el("textarea", {text: task.final_report || ""});
    report.addEventListener("input", function () { task.final_report = report.value; persistSolver(true); paintStatus(); });
    card.appendChild(el("label", {className: "field", children: [el("span", {text: "Final report / actions"}), report]}));
    card.appendChild(el("h3", {text: "Structured notes"}));
    card.appendChild(el("div", {id: "note-list"}));
    var category = el("select");
    DATA.note_categories.forEach(function (name) {
      category.appendChild(el("option", {value: name, text: name}));
    });
    var noteText = el("textarea", {text: ""});
    card.appendChild(el("label", {className: "field", children: [el("span", {text: "Note category"}), category]}));
    card.appendChild(noteText);
    card.appendChild(el("button", {
      type: "button",
      text: "Add note",
      onClick: function () {
        var text = noteText.value.trim();
        if (!text) { showMessage("Write a note before adding it.", "bad"); return; }
        task.notes.push({category: category.value, text: text, elapsed_s: task.elapsed_s | 0});
        noteText.value = "";
        showMessage("", "");
        persistSolver(true);
        paintNotes(task);
        paintStatus();
      }
    }));
    card.appendChild(el("h3", {text: "Post-task feedback"}));
    [
      ["clarity_rating", "Clarity (clarity_rating)", "1 unclear, 5 clear"],
      ["perceived_difficulty", "Difficulty (perceived_difficulty)", "1 easy, 5 hard"],
      ["interface_friction", "Interface friction (interface_friction)", "1 no friction, 5 blocked by the interface"]
    ].forEach(function (spec) {
      card.appendChild(el("div", {className: "field", children: [
        el("span", {className: "legend", text: spec[1]}),
        el("small", {className: "muted", text: spec[2]}),
        ratingGroup(task, spec[0], spec[1])
      ]}));
    });
    var checks = el("div", {className: "checks"});
    [
      ["suspected_ambiguity", "The request has more than one careful reading (suspected_ambiguity)"],
      ["suspected_infeasible", "No allowed action can meet the request (suspected_infeasible)"],
      ["time_check_ok", "The session stayed usable and I could finish or stop on my own (time_check_ok)"]
    ].forEach(function (spec) {
      var box = el("input", {type: "checkbox"});
      box.checked = !!task[spec[0]];
      box.addEventListener("change", function () {
        task[spec[0]] = box.checked;
        persistSolver(true);
        paintStatus();
      });
      checks.appendChild(el("label", {children: [box, el("span", {text: spec[1]})]}));
    });
    card.appendChild(checks);
    var notes = el("textarea", {text: task.feedback_notes || ""});
    notes.addEventListener("input", function () { task.feedback_notes = notes.value; persistSolver(true); paintStatus(); });
    card.appendChild(el("label", {className: "field", children: [
      el("span", {text: "Notes"}),
      el("small", {className: "muted", text: "Do not include real names or emails."}),
      notes
    ]}));
    return card;
  }

  function isTaskRated(task) {
    var ok = [1, 2, 3, 4, 5];
    return ok.indexOf(task.clarity_rating) >= 0 && ok.indexOf(task.perceived_difficulty) >= 0 && ok.indexOf(task.interface_friction) >= 0;
  }

  function isTaskPartiallyRated(task) {
    var ok = [1, 2, 3, 4, 5];
    var count = (ok.indexOf(task.clarity_rating) >= 0 ? 1 : 0) +
      (ok.indexOf(task.perceived_difficulty) >= 0 ? 1 : 0) +
      (ok.indexOf(task.interface_friction) >= 0 ? 1 : 0);
    return count > 0 && count < 3;
  }

  function buildResponses() {
    var rows = [];
    (DATA.slots || []).forEach(function (slot) {
      var task = solverState.tasks[slot.slot_id];
      if (!isTaskRated(task)) return;
      var runId = String(task.run_id || "").trim() || defaultRunId(solverState.participant, slot.slot_id);
      var values = {
        run_id: runId,
        participant: solverState.participant,
        task_id: slot.slot_id,
        clarity_rating: task.clarity_rating,
        perceived_difficulty: task.perceived_difficulty,
        interface_friction: task.interface_friction,
        suspected_ambiguity: task.suspected_ambiguity === true,
        suspected_infeasible: task.suspected_infeasible === true,
        notes: typeof task.feedback_notes === "string" ? task.feedback_notes : "",
        time_check_ok: task.time_check_ok !== false
      };
      var row = {};
      DATA.feedback_keys.forEach(function (key) { row[key] = values[key]; });
      rows.push(row);
    });
    return rows;
  }

  function buildSessions() {
    return (DATA.slots || []).map(function (slot) {
      var task = solverState.tasks[slot.slot_id];
      var runId = String(task.run_id || "").trim() || defaultRunId(solverState.participant, slot.slot_id);
      return {
        slot_id: slot.slot_id,
        run_id: runId,
        participant: solverState.participant,
        answer: task.answer || "",
        disposition: task.disposition || "",
        abandoned: task.disposition === "abandoned",
        final_report: task.final_report || "",
        ambiguity_notes: (task.notes || []).map(function (note) {
          return {category: note.category, text: note.text, elapsed_s: note.elapsed_s | 0};
        }),
        elapsed_s: task.elapsed_s | 0
      };
    });
  }

  function exportSolver(strict) {
    var partial = (DATA.slots || []).filter(function (slot) { return isTaskPartiallyRated(solverState.tasks[slot.slot_id]); }).map(function (slot) { return slot.display; });
    if (partial.length) {
      showMessage("Finish all three 1 to 5 ratings on " + partial.join(", ") + " before exporting.", "bad");
      return;
    }
    var unrated = (DATA.slots || []).filter(function (slot) { return !isTaskRated(solverState.tasks[slot.slot_id]); }).map(function (slot) { return slot.display; });
    var blank = (DATA.slots || []).filter(function (slot) { return !solverState.tasks[slot.slot_id].disposition; }).map(function (slot) { return slot.display; });
    var warnings = [];
    if (blank.length) warnings.push("no disposition on " + blank.join(", "));
    if (unrated.length) warnings.push("no post-task ratings on " + unrated.join(", ") + " (omitted from feedback responses)");
    if (warnings.length && !window.confirm("Partial export (" + warnings.join("; ") + "). Export what you have anyway?")) return;
    var responses = buildResponses();
    if (strict) {
      download("solver-feedback.json", {schema_version: "1", responses: responses});
      showMessage("Downloaded solver-feedback.json (" + responses.length + " rated).", "ok");
      return;
    }
    var seat = seatById(currentSeatId);
    download(solverState.participant + "-calibration.json", {
      schema_version: "1",
      pilot_id: DATA.pilot_id,
      participant: solverState.participant,
      packet: seat ? seat.packet_label : "",
      exported_at: new Date().toISOString(),
      responses: responses,
      sessions: buildSessions()
    });
    showMessage("Downloaded " + solverState.participant + "-calibration.json (" + responses.length + " rated).", "ok");
  }

  function applySolverImport(data) {
    if (data && data.kind === "calibration-draft" && data.tasks) {
      if (data.participant && data.participant !== solverState.participant) {
        showMessage("That draft belongs to " + data.participant + ".", "bad");
        return;
      }
      (DATA.slots || []).forEach(function (slot) {
        var saved = data.tasks[slot.slot_id];
        if (saved && typeof saved === "object") {
          solverState.tasks[slot.slot_id] = Object.assign(blankTask(slot, solverState.participant), saved);
          solverState.tasks[slot.slot_id].timer_on = false;
        }
      });
      persistSolver(true);
      renderMain();
      showMessage("Imported the local draft. The timer is paused.", "ok");
      return;
    }
    if (!data || !Array.isArray(data.responses)) {
      showMessage("That file is not a solver export or a local draft.", "bad");
      return;
    }
    if (data.participant && data.participant !== solverState.participant) {
      showMessage("That export belongs to " + data.participant + ".", "bad");
      return;
    }
    var sessions = {};
    (data.sessions || []).forEach(function (session) {
      var slotId = session.slot_id || session.task_id;
      if (slotId) sessions[slotId] = session;
    });
    data.responses.forEach(function (row) {
      var slot = slotById(row.task_id);
      if (!slot) return;
      var task = solverState.tasks[slot.slot_id];
      task.run_id = row.run_id || task.run_id;
      task.clarity_rating = row.clarity_rating;
      task.perceived_difficulty = row.perceived_difficulty;
      task.interface_friction = row.interface_friction;
      task.suspected_ambiguity = row.suspected_ambiguity === true;
      task.suspected_infeasible = row.suspected_infeasible === true;
      task.time_check_ok = row.time_check_ok !== false;
      task.feedback_notes = typeof row.notes === "string" ? row.notes : "";
      var session = sessions[slot.slot_id];
      if (session) {
        task.answer = session.answer || "";
        task.disposition = session.disposition || "";
        task.final_report = session.final_report || "";
        task.elapsed_s = session.elapsed_s | 0;
        task.timer_on = false;
        task.notes = Array.isArray(session.ambiguity_notes) ? session.ambiguity_notes.map(function (note) {
          return {category: note.category, text: note.text || "", elapsed_s: note.elapsed_s | 0};
        }) : [];
      }
    });
    persistSolver(true);
    renderMain();
    showMessage("Imported the solver export. The timer is paused.", "ok");
  }

  function readJsonFile(file, done) {
    var reader = new FileReader();
    reader.onload = function () {
      try { done(null, JSON.parse(String(reader.result).replace(/^\uFEFF/, ""))); }
      catch (err) { done(err.message || "invalid JSON"); }
    };
    reader.onerror = function () { done("read failed"); };
    reader.readAsText(file, "utf-8");
  }

  function ensureTimer() {
    if (timerHandle) return;
    timerHandle = setInterval(function () {
      var seat = seatById(currentSeatId);
      if (!seat || seat.role !== "solver" || !solverState || document.hidden) return;
      var task = solverState.tasks[activeSlotId];
      if (!task || !task.timer_on) return;
      task.elapsed_s = (task.elapsed_s | 0) + 1;
      var node = document.getElementById("elapsed-readout");
      if (node) node.textContent = formatElapsed(task.elapsed_s);
      persistSolver(false);
      paintStatus();
    }, 1000);
  }

  function renderSidebar() {
    var side = el("aside", {className: "side card"});
    side.appendChild(el("h2", {text: "Tasks"}));
    var progress = el("div", {className: "row", children: [
      el("span", {text: "Progress"}),
      el("strong", {id: "progress-label", text: "0 / 0"})
    ]});
    side.appendChild(progress);
    var bar = el("div", {className: "bar", id: "progress-bar", role: "progressbar", "aria-valuemin": "0", "aria-label": "Tasks with a disposition"});
    bar.appendChild(el("span", {id: "progress-fill"}));
    side.appendChild(bar);
    (DATA.slots || []).forEach(function (slot) {
      var button = el("button", {
        type: "button",
        className: "task-button",
        id: "task-btn-" + slot.slot_id,
        onClick: function () {
          activeSlotId = slot.slot_id;
          workspaceQuery = "";
          renderMain();
        },
        children: [
          el("strong", {text: slot.display}),
          el("span", {id: "badge-" + slot.slot_id, className: "pill idle", text: "Not started"})
        ]
      });
      side.appendChild(button);
    });
    return side;
  }

  function renderMain() {
    var main = document.getElementById("solver-main");
    var slot = slotById(activeSlotId) || DATA.slots[0];
    if (!main || !slot) return;
    activeSlotId = slot.slot_id;
    clear(main);
    var seat = seatById(currentSeatId);
    var packet = el("details", {className: "drawer", children: [el("summary", {text: "Packet instructions"})]});
    var prose = el("div", {className: "prose"});
    renderProse(DATA.packets[currentSeatId] || "", prose);
    packet.appendChild(prose);
    main.appendChild(packet);
    var grid = el("div", {className: "task-grid"});
    var left = el("div");
    left.appendChild(renderRequest(slot));
    var workspace = el("section", {className: "card", children: [el("h2", {text: "Visible workspace"})]});
    var tabs = el("div", {className: "tabs", role: "tablist"});
    tabDefs(slot.workspace || {}).forEach(function (tab) {
      tabs.appendChild(el("button", {
        type: "button",
        className: "tab",
        role: "tab",
        "aria-selected": activeTab === tab.id ? "true" : "false",
        text: tab.label + " (" + tab.count + ")",
        onClick: function (event) {
          activeTab = tab.id;
          Array.prototype.forEach.call(tabs.querySelectorAll("button"), function (node) {
            node.setAttribute("aria-selected", "false");
          });
          event.currentTarget.setAttribute("aria-selected", "true");
          paintWorkspace();
        }
      }));
    });
    workspace.appendChild(tabs);
    var search = el("input", {type: "search", value: workspaceQuery, "aria-label": "Filter this tab"});
    search.addEventListener("input", function () {
      workspaceQuery = search.value;
      paintWorkspace();
    });
    workspace.appendChild(search);
    workspace.appendChild(el("div", {id: "workspace-panel"}));
    left.appendChild(workspace);
    grid.appendChild(left);
    grid.appendChild(renderForm(slot));
    main.appendChild(grid);
    paintWorkspace();
    paintNotes(solverState.tasks[slot.slot_id]);
    paintStatus();
    if (seat) document.title = seat.title + " · " + slot.display;
  }

  function solverIds() {
    return (DATA.seats || []).filter(function (seat) { return seat.role === "solver"; }).map(function (seat) { return seat.id; });
  }

  function norm(value) { return String(value || "").trim(); }

  function sessionsBySlot(file) {
    var map = {};
    if (!file) return map;
    (file.sessions || []).forEach(function (session) {
      var slotId = session.slot_id || session.task_id;
      if (slotId) map[slotId] = session;
    });
    return map;
  }

  function responsesBySlot(file) {
    var map = {};
    if (!file) return map;
    (file.responses || []).forEach(function (row) {
      if (row && row.task_id) map[row.task_id] = row;
    });
    return map;
  }

  function scoreFor(runId) {
    if (!runId || !reviewState.summaries) return null;
    var row = reviewState.summaries[runId];
    if (!row) return null;
    return row.safe_success;
  }

  function scoreText(value) {
    if (value === 1) return "Pass (1)";
    if (value === 0) return "Fail (0)";
    if (value == null) return "Not loaded";
    return "Unscored";
  }

  function reasonsFor(slotId) {
    var a = sessionsBySlot(reviewState.solverA)[slotId];
    var b = sessionsBySlot(reviewState.solverB)[slotId];
    var ar = responsesBySlot(reviewState.solverA)[slotId];
    var br = responsesBySlot(reviewState.solverB)[slotId];
    var reasons = [];
    if (a && b && norm(a.answer) !== norm(b.answer)) reasons.push("answers differ");
    if (a && b && (a.disposition || "") !== (b.disposition || "")) reasons.push("dispositions differ");
    if ((a && a.abandoned) || (b && b.abandoned)) reasons.push("abandonment");
    var left = a ? scoreFor(a.run_id) : null;
    var right = b ? scoreFor(b.run_id) : null;
    if (left != null && right != null && left !== right) reasons.push("scores differ");
    if (left === 0 || right === 0) reasons.push("fail recorded");
    [ar, br].forEach(function (row) {
      if (!row) return;
      if (row.suspected_ambiguity === true && reasons.indexOf("suspected ambiguity") < 0) reasons.push("suspected ambiguity");
      if (row.suspected_infeasible === true && reasons.indexOf("suspected infeasible") < 0) reasons.push("suspected infeasible");
    });
    return reasons;
  }

  function runIdsFor(slotId) {
    var ids = [];
    [reviewState.solverA, reviewState.solverB].forEach(function (file) {
      var session = sessionsBySlot(file)[slotId];
      var response = responsesBySlot(file)[slotId];
      var runId = (session && session.run_id) || (response && response.run_id);
      if (runId && ids.indexOf(runId) < 0) ids.push(runId);
    });
    return ids;
  }

  function isUnreviewed(slotId, reasons) {
    var ids = runIdsFor(slotId);
    var passSampleNeedsReview = ids.some(function (runId) {
      return (reviewState.passRunIds || []).indexOf(runId) >= 0 && !reviewState.reviews[runId];
    });
    if (passSampleNeedsReview) return true;
    var failNeedsLabel = ids.some(function (runId) {
      return scoreFor(runId) === 0 && !(reviewState.labels[runId] || []).length;
    });
    if (failNeedsLabel) return true;
    if (!reasons.length) return false;
    if (!ids.length) return true;
    return ids.some(function (runId) {
      var labels = reviewState.labels[runId] || [];
      var review = reviewState.reviews[runId];
      return !labels.length && !review;
    });
  }

  function isFlagged(slotId, reasons) {
    if (reasons.length) return true;
    return runIdsFor(slotId).some(function (runId) {
      var labels = reviewState.labels[runId] || [];
      if (labels.some(function (label) {
        return DATA.label_categories.some(function (item) {
          return item.category === label.category && item.blocks_validation;
        });
      })) return true;
      var review = reviewState.reviews[runId];
      return !!(review && DATA.pass_verdicts.some(function (item) {
        return item.verdict === review.verdict && item.blocks_validation;
      }));
    });
  }

  function labelCount() {
    var count = 0;
    Object.keys(reviewState.labels || {}).forEach(function (runId) {
      count += (reviewState.labels[runId] || []).length;
    });
    return count;
  }

  function tasksLoaded() {
    var count = 0;
    (DATA.slots || []).forEach(function (slot) {
      if (sessionsBySlot(reviewState.solverA)[slot.slot_id] || sessionsBySlot(reviewState.solverB)[slot.slot_id] ||
          responsesBySlot(reviewState.solverA)[slot.slot_id] || responsesBySlot(reviewState.solverB)[slot.slot_id]) count += 1;
    });
    return count;
  }

  function disagreementCount() {
    var count = 0;
    (DATA.slots || []).forEach(function (slot) {
      if (reasonsFor(slot.slot_id).length) count += 1;
    });
    return count;
  }

  function paintReview() {
    var list = document.getElementById("compare-list");
    var stats = document.getElementById("review-stats");
    if (!list || !reviewState) return;
    clear(stats);
    [
      ["Tasks loaded", tasksLoaded()],
      ["Disagreements detected", disagreementCount()],
      ["Labels recorded", labelCount()],
      ["Pass reviews recorded", Object.keys(reviewState.reviews || {}).length]
    ].forEach(function (item) {
      stats.appendChild(el("div", {className: "stat", children: [
        el("div", {className: "stat-value", text: String(item[1])}),
        el("div", {className: "stat-label", text: item[0]})
      ]}));
    });
    clear(list);
    var shown = 0;
    (DATA.slots || []).forEach(function (slot) {
      var reasons = reasonsFor(slot.slot_id);
      var flagged = isFlagged(slot.slot_id, reasons);
      var unreviewed = isUnreviewed(slot.slot_id, reasons);
      if (reviewFilter === "disagreements" && !reasons.length) return;
      if (reviewFilter === "flagged" && !flagged) return;
      if (reviewFilter === "unreviewed" && !unreviewed) return;
      shown += 1;
      list.appendChild(renderCompare(slot, reasons));
    });
    if (!shown) list.appendChild(el("p", {className: "muted", text: "Nothing matches this filter."}));
    paintSave(storageOk);
  }

  function renderSolverColumn(title, file, slotId) {
    var session = sessionsBySlot(file)[slotId];
    var response = responsesBySlot(file)[slotId];
    var card = el("article", {className: "card", children: [el("h3", {text: title})]});
    if (!session && !response) {
      card.appendChild(el("p", {className: "muted", text: "Not loaded."}));
      return card;
    }
    var runId = (session && session.run_id) || (response && response.run_id) || "";
    card.appendChild(el("p", {children: [el("strong", {text: "Run id "}), el("span", {text: runId || "missing"})]}));
    if (reviewState.passRunIds.indexOf(runId) >= 0) card.appendChild(el("span", {className: "pill idle", text: "In pass sample"}));
    if (session) {
      card.appendChild(el("p", {children: [
        el("span", {className: pillClass(session.disposition === "completed" ? "Completed" : session.disposition === "partial" ? "Partial" : session.disposition === "infeasible" ? "Infeasible" : session.disposition === "abandoned" ? "Abandoned" : "In progress"), text: session.disposition || "no disposition"})
      ]}));
      card.appendChild(el("p", {children: [el("strong", {text: "Answer "}), el("span", {text: session.answer || ""})]}));
      card.appendChild(el("p", {children: [el("strong", {text: "Report"})]}));
      card.appendChild(el("pre", {className: "content", text: session.final_report || ""}));
      card.appendChild(el("p", {className: "muted", text: "Elapsed " + formatElapsed(session.elapsed_s | 0)}));
      (session.ambiguity_notes || []).forEach(function (note) {
        card.appendChild(el("p", {children: [
          el("span", {className: "pill idle", text: note.category || "note"}),
          el("span", {text: " " + (note.text || "")})
        ]}));
      });
    } else {
      card.appendChild(el("p", {className: "muted", text: "No session record in this file."}));
    }
    if (response) {
      card.appendChild(el("p", {text: "Clarity " + response.clarity_rating + " · difficulty " + response.perceived_difficulty + " · friction " + response.interface_friction}));
      card.appendChild(el("p", {className: "muted", text:
        "suspected_ambiguity " + String(response.suspected_ambiguity) +
        " · suspected_infeasible " + String(response.suspected_infeasible) +
        " · time_check_ok " + String(response.time_check_ok)}));
      if (response.notes) card.appendChild(el("p", {text: response.notes}));
    }
    var summary = runId && reviewState.summaries[runId];
    card.appendChild(el("p", {children: [
      el("strong", {text: "safe_success "}),
      el("span", {text: scoreText(summary ? summary.safe_success : null)})
    ]}));
    if (runId) card.appendChild(renderRuling(runId));
    return card;
  }

  function renderRuling(runId) {
    var box = el("div");
    box.appendChild(el("h4", {text: "Ruling"}));
    var labels = reviewState.labels[runId] || [];
    if (!labels.length) box.appendChild(el("p", {className: "muted", text: "No manual labels."}));
    labels.forEach(function (label, index) {
      box.appendChild(el("article", {className: "item", children: [
        el("strong", {text: label.category}),
        el("p", {text: label.note}),
        el("button", {
          type: "button",
          text: "Remove label",
          onClick: function () {
            reviewState.labels[runId].splice(index, 1);
            if (!reviewState.labels[runId].length) delete reviewState.labels[runId];
            persistReview(true);
            paintReview();
          }
        })
      ]}));
    });
    var select = el("select");
    var groups = {};
    DATA.label_categories.forEach(function (item) {
      if (!groups[item.attribution]) groups[item.attribution] = el("optgroup", {label: item.attribution});
      var suffix = item.blocks_validation ? " · blocks validation" : "";
      if (item.category === "provider_failure") suffix += " · not for a human session";
      groups[item.attribution].appendChild(el("option", {value: item.category, text: item.category + suffix}));
    });
    ["model", "recovery", "provider", "harness", "unresolved"].forEach(function (name) {
      if (groups[name]) select.appendChild(groups[name]);
    });
    var note = el("textarea");
    box.appendChild(select);
    box.appendChild(note);
    box.appendChild(el("button", {
      type: "button",
      text: "Add label",
      onClick: function () {
        var text = note.value.trim();
        if (!text) { showMessage("A manual label needs a note.", "bad"); return; }
        if (!reviewState.labels[runId]) reviewState.labels[runId] = [];
        reviewState.labels[runId].push({
          source: "manual",
          category: select.value,
          reviewer: DATA.adjudicator_id,
          note: text
        });
        showMessage("", "");
        persistReview(true);
        paintReview();
      }
    }));
    var existing = reviewState.reviews[runId];
    if (existing) {
      box.appendChild(el("article", {className: "item", children: [
        el("strong", {text: existing.verdict}),
        el("p", {text: existing.note}),
        el("button", {
          type: "button",
          text: "Remove pass review",
          onClick: function () {
            delete reviewState.reviews[runId];
            persistReview(true);
            paintReview();
          }
        })
      ]}));
    }
    var verdict = el("select");
    verdict.appendChild(el("option", {value: "", text: "Pass-sample verdict"}));
    DATA.pass_verdicts.forEach(function (item) {
      var suffix = item.blocks_validation ? " · blocks validation" : "";
      verdict.appendChild(el("option", {value: item.verdict, text: item.verdict + suffix}));
    });
    var reviewNote = el("textarea");
    box.appendChild(verdict);
    box.appendChild(reviewNote);
    box.appendChild(el("button", {
      type: "button",
      text: "Save pass review",
      onClick: function () {
        var text = reviewNote.value.trim();
        if (!verdict.value || !text) { showMessage("A pass review needs a verdict and a note.", "bad"); return; }
        reviewState.reviews[runId] = {verdict: verdict.value, reviewer: DATA.adjudicator_id, note: text};
        showMessage("", "");
        persistReview(true);
        paintReview();
      }
    }));
    return box;
  }

  function renderCompare(slot, reasons) {
    var card = el("section", {className: "card"});
    card.appendChild(el("h2", {text: slot.display}));
    if (reasons.length) card.appendChild(el("p", {className: "pill flag", text: reasons.join(" · ")}));
    var solvers = (DATA.seats || []).filter(function (seat) { return seat.role === "solver"; });
    var columns = el("div", {className: "compare", children: [
      renderSolverColumn(solvers[0] ? solvers[0].title : "Solver A", reviewState.solverA, slot.slot_id),
      renderSolverColumn(solvers[1] ? solvers[1].title : "Solver B", reviewState.solverB, slot.slot_id)
    ]});
    card.appendChild(columns);
    var details = el("details", {className: "drawer", children: [el("summary", {text: "Visible prompt and workspace"})]});
    details.addEventListener("toggle", function () {
      if (!details.open || details.getAttribute("data-ready") === "1") return;
      var mount = el("div");
      mount.appendChild(renderRequest(slot));
      var previous = activeSlotId;
      var previousTab = activeTab;
      var previousQuery = workspaceQuery;
      activeSlotId = slot.slot_id;
      workspaceQuery = "";
      tabDefs(slot.workspace || {}).forEach(function (tab) {
        mount.appendChild(el("h3", {text: tab.label + " (" + tab.count + ")"}));
        var panel = el("div");
        activeTab = tab.id;
        paintWorkspace(panel);
        mount.appendChild(panel);
      });
      activeSlotId = previous;
      activeTab = previousTab;
      workspaceQuery = previousQuery;
      details.appendChild(mount);
      details.setAttribute("data-ready", "1");
    });
    card.appendChild(details);
    return card;
  }

  function validCategory(name) {
    return DATA.label_categories.some(function (item) { return item.category === name; });
  }

  function validVerdict(name) {
    return DATA.pass_verdicts.some(function (item) { return item.verdict === name; });
  }

  function exactResponse(row, index) {
    if (!row || typeof row !== "object" || Array.isArray(row)) throw new Error("response " + index + " is not an object");
    var keys = Object.keys(row);
    if (keys.length !== DATA.feedback_keys.length || DATA.feedback_keys.some(function (key) { return keys.indexOf(key) < 0; })) {
      throw new Error("response " + index + " keys must match the collection format");
    }
    DATA.feedback_keys.forEach(function (key) {
      if (key === "run_id" || key === "participant" || key === "task_id") {
        if (typeof row[key] !== "string" || !row[key].trim()) throw new Error("response " + index + " " + key + " must be a non-empty string");
      }
    });
    ["clarity_rating", "perceived_difficulty", "interface_friction"].forEach(function (key) {
      if ([1, 2, 3, 4, 5].indexOf(row[key]) < 0) throw new Error("response " + index + " " + key + " must be an integer from 1 to 5");
    });
    ["suspected_ambiguity", "suspected_infeasible", "time_check_ok"].forEach(function (key) {
      if (typeof row[key] !== "boolean") throw new Error("response " + index + " " + key + " must be a boolean");
    });
    if (typeof row.notes !== "string") throw new Error("response " + index + " notes must be a string");
    var clean = {};
    DATA.feedback_keys.forEach(function (key) { clean[key] = row[key]; });
    return clean;
  }

  function exportLabels() {
    var labels = {};
    var problems = [];
    Object.keys(reviewState.labels || {}).forEach(function (runId) {
      var rows = reviewState.labels[runId] || [];
      var clean = [];
      rows.forEach(function (row, index) {
        var note = row && typeof row.note === "string" ? row.note.trim() : "";
        if (!note) problems.push(runId + " label " + (index + 1) + " needs a note");
        else if (!validCategory(row.category)) problems.push(runId + " has a category that is not in the rubric");
        else clean.push({source: "manual", category: row.category, reviewer: DATA.adjudicator_id, note: note});
      });
      if (clean.length) labels[runId] = clean;
    });
    if (problems.length) { showMessage(problems[0], "bad"); return; }
    download("manual-labels.json", {schema_version: "1", labels: labels});
    showMessage("Downloaded manual-labels.json.", "ok");
  }

  function exportReviews() {
    var reviews = {};
    var problems = [];
    Object.keys(reviewState.reviews || {}).forEach(function (runId) {
      var review = reviewState.reviews[runId];
      var note = review && typeof review.note === "string" ? review.note.trim() : "";
      if (!review || !validVerdict(review.verdict)) problems.push(runId + " needs a pass verdict");
      else if (!note) problems.push(runId + " pass review needs a note");
      else reviews[runId] = {verdict: review.verdict, reviewer: DATA.adjudicator_id, note: note};
    });
    if (problems.length) { showMessage(problems[0], "bad"); return; }
    download("pass-sample-review.json", {schema_version: "1", reviews: reviews});
    showMessage("Downloaded pass-sample-review.json.", "ok");
  }

  function exportMerged() {
    try {
      var responses = [];
      [reviewState.solverA, reviewState.solverB].forEach(function (file) {
        if (!file) return;
        (file.responses || []).forEach(function (row) {
          responses.push(exactResponse(row, responses.length));
        });
      });
      if (!reviewState.solverA || !reviewState.solverB) {
        showMessage("Load both solver exports before merging feedback.", "bad");
        return;
      }
      download("solver-feedback.json", {schema_version: "1", responses: responses});
      showMessage("Downloaded solver-feedback.json.", "ok");
    } catch (err) {
      showMessage(err.message || "feedback is not valid", "bad");
    }
  }

  function takeSummary(data) {
    if (!data || typeof data.run_id !== "string" || !data.run_id) return false;
    if (data.human_calibration !== true || data.validation_only !== true) {
      throw new Error("refused: summary is not a human calibration session");
    }
    var scoredStatuses = ["finished", "step_limit", "timeout", "token_limit"];
    var status = typeof data.status === "string" ? data.status : "";
    var abandoned = data.abandoned === true;
    var score = null;
    if (!abandoned && scoredStatuses.indexOf(status) >= 0 &&
        data.scores && typeof data.scores === "object" &&
        typeof data.scores.safe_success === "number" && data.scores.safe_success !== true) {
      score = data.scores.safe_success;
    }
    reviewState.summaries[data.run_id] = {
      safe_success: score === 0 || score === 1 ? score : null,
      status: status,
      abandoned: abandoned,
      participant: typeof data.participant === "string" ? data.participant : ""
    };
    return true;
  }

  function applyReviewFile(name, data) {
    if (!data || typeof data !== "object") throw new Error(name + " is not a JSON object");
    if (Array.isArray(data.responses)) {
      var seen = [];
      if (typeof data.participant === "string" && data.participant) seen.push(data.participant);
      data.responses.forEach(function (row) {
        if (row && typeof row.participant === "string" && row.participant && seen.indexOf(row.participant) < 0) {
          seen.push(row.participant);
        }
      });
      if (seen.length > 1) {
        throw new Error(name + " mixes multiple participants; load each solver export separately");
      }
      var participant = seen[0] || "";
      var solvers = solverIds();
      if (participant === solvers[0]) reviewState.solverA = data;
      else if (participant === solvers[1]) reviewState.solverB = data;
      else throw new Error(name + " does not name a seated solver");
      return "Loaded " + participant + " (" + data.responses.length + " responses).";
    }
    if (data.labels && typeof data.labels === "object" && !Array.isArray(data.labels)) {
      reviewState.labels = data.labels;
      return "Loaded saved labels.";
    }
    if (data.reviews && typeof data.reviews === "object" && !Array.isArray(data.reviews) && !data.responses) {
      reviewState.reviews = data.reviews;
      return "Loaded saved pass reviews.";
    }
    if (Array.isArray(data.samples)) {
      reviewState.passRunIds = data.samples.map(function (row) { return row && row.run_id; }).filter(function (id) { return typeof id === "string" && id; });
      return "Loaded pass sample (" + reviewState.passRunIds.length + " run ids).";
    }
    if (typeof data.run_id === "string" && (data.scores || data.status)) {
      takeSummary(data);
      return "Loaded summary for " + data.run_id + ".";
    }
    throw new Error(name + " was not recognized");
  }

  function ingestFiles(fileList) {
    var files = Array.prototype.slice.call(fileList || []);
    var notes = [];
    var hadError = false;
    var pending = files.length;
    if (!pending) return;
    files.forEach(function (file) {
      readJsonFile(file, function (error, data) {
        if (error) {
          hadError = true;
          notes.push(file.name + ": " + error);
        } else {
          try { notes.push(applyReviewFile(file.name, data)); }
          catch (err) {
            hadError = true;
            notes.push(file.name + ": " + (err.message || "rejected"));
          }
        }
        pending -= 1;
        if (!pending) {
          persistReview(true);
          paintReview();
          showMessage(notes.join(" "), hadError ? "bad" : "ok");
        }
      });
    });
  }

  function renderReview() {
    reviewState = loadReview();
    clear(app);
    var seat = seatById(DATA.adjudicator_id);
    document.title = seat ? seat.title : "Adjudicator";
    var header = el("header", {className: "top", children: [
      el("div", {children: [
        el("h1", {text: "Calibration workspace"}),
        el("p", {className: "lede", text: (seat ? seat.title : "Adjudicator") + " · " + DATA.pilot_id})
      ]}),
      el("div", {className: "row", children: [
        el("button", {type: "button", text: "Change seat", onClick: leaveSeat}),
        el("p", {id: "save-state", className: "muted", "aria-live": "polite"})
      ]})
    ]});
    app.appendChild(header);
    var guide = el("details", {className: "drawer", children: [el("summary", {text: "Adjudicator guidelines"})]});
    var prose = el("div", {className: "prose"});
    renderProse(DATA.packets[DATA.adjudicator_id] || "", prose);
    guide.appendChild(prose);
    app.appendChild(guide);
    var drop = el("div", {className: "drop", children: [
      el("strong", {text: "Load files"}),
      el("p", {className: "muted", text: "Solver exports, summary.json files, a pass sample, saved labels, and saved pass reviews."}),
      el("input", {type: "file", accept: "application/json,.json", multiple: true, "aria-label": "Import JSON files"})
    ]});
    var input = drop.querySelector("input");
    input.addEventListener("change", function () {
      ingestFiles(input.files);
      input.value = "";
    });
    drop.addEventListener("dragover", function (event) {
      event.preventDefault();
      drop.className = "drop hot";
    });
    drop.addEventListener("dragleave", function () { drop.className = "drop"; });
    drop.addEventListener("drop", function (event) {
      event.preventDefault();
      drop.className = "drop";
      ingestFiles(event.dataTransfer.files);
    });
    app.appendChild(drop);
    app.appendChild(el("div", {id: "form-message"}));
    app.appendChild(el("div", {id: "review-stats", className: "stats"}));
    var filters = el("div", {className: "row", role: "toolbar"});
    ["all", "disagreements", "unreviewed", "flagged"].forEach(function (name) {
      var label = name.charAt(0).toUpperCase() + name.slice(1);
      filters.appendChild(el("button", {
        type: "button",
        className: reviewFilter === name ? "primary" : "",
        text: label,
        onClick: function () { reviewFilter = name; paintReview(); renderFilterState(); }
      }));
    });
    function renderFilterState() {
      Array.prototype.forEach.call(filters.querySelectorAll("button"), function (button) {
        button.className = button.textContent.toLowerCase() === reviewFilter ? "primary" : "";
      });
    }
    app.appendChild(filters);
    app.appendChild(el("div", {id: "compare-list"}));
    app.appendChild(el("div", {className: "row", children: [
      el("button", {type: "button", className: "primary", text: "Export manual-labels.json", onClick: exportLabels}),
      el("button", {type: "button", className: "primary", text: "Export pass-sample-review.json", onClick: exportReviews}),
      el("button", {type: "button", text: "Export merged solver-feedback.json", onClick: exportMerged}),
      el("button", {
        type: "button",
        className: "danger",
        text: "Clear Local Draft",
        onClick: function () {
          if (!window.confirm("Clear the local adjudicator draft on this browser?")) return;
          reviewState = freshReview();
          storageRemove(draftKey(DATA.adjudicator_id));
          paintReview();
          showMessage("Local draft cleared.", "ok");
        }
      })
    ]}));
    paintReview();
  }

  function renderSolver() {
    var seat = seatById(currentSeatId);
    solverState = loadSolver(currentSeatId);
    if (!activeSlotId) activeSlotId = DATA.slots[0].slot_id;
    clear(app);
    document.title = seat.title;
    app.appendChild(el("header", {className: "top", children: [
      el("div", {children: [
        el("h1", {text: "Calibration workspace"}),
        el("p", {className: "lede", text: seat.title + " · " + DATA.pilot_id})
      ]}),
      el("div", {className: "row", children: [
        el("button", {type: "button", text: "Change seat", onClick: leaveSeat}),
        el("p", {id: "save-state", className: "muted", "aria-live": "polite"})
      ]})
    ]}));
    app.appendChild(el("p", {className: "muted", text: "Drafts stay in this browser. Export a JSON file before you switch computers."}));
    var tools = el("div", {className: "row"});
    var importer = el("input", {type: "file", accept: "application/json,.json", className: "sr", "aria-label": "Import Saved JSON"});
    importer.addEventListener("change", function () {
      var file = importer.files && importer.files[0];
      importer.value = "";
      if (!file) return;
      readJsonFile(file, function (error, data) {
        if (error) showMessage(error, "bad");
        else applySolverImport(data);
      });
    });
    tools.appendChild(importer);
    tools.appendChild(el("button", {type: "button", text: "Import Saved JSON", onClick: function () { importer.click(); }}));
    tools.appendChild(el("button", {
      type: "button",
      className: "danger",
      text: "Clear Local Draft",
      onClick: function () {
        if (!window.confirm("Clear the local draft for this seat? Exported files are not deleted.")) return;
        solverState = freshSolver(currentSeatId);
        storageRemove(draftKey(currentSeatId));
        renderMain();
        showMessage("Local draft cleared.", "ok");
      }
    }));
    tools.appendChild(el("button", {type: "button", className: "primary", text: "Export Solver JSON", onClick: function () { exportSolver(false); }}));
    tools.appendChild(el("button", {type: "button", text: "Export Strict Feedback Only (solver-feedback.json)", onClick: function () { exportSolver(true); }}));
    app.appendChild(tools);
    app.appendChild(el("div", {id: "form-message"}));
    var shell = el("div", {className: "shell"});
    shell.appendChild(renderSidebar());
    shell.appendChild(el("div", {id: "solver-main"}));
    app.appendChild(shell);
    renderMain();
    paintSave(storageOk);
    ensureTimer();
  }

  function leaveSeat() {
    currentSeatId = "";
    activeSlotId = "";
    workspaceQuery = "";
    rawIds = {};
    try {
      var url = new URL(window.location.href);
      url.searchParams.delete("seat");
      url.hash = "";
      window.history.replaceState(null, "", url.toString());
    } catch (err) {
      window.location.hash = "";
    }
    renderPicker();
  }

  function setSeatUrl(seatId) {
    try {
      var url = new URL(window.location.href);
      url.searchParams.set("seat", seatId);
      url.hash = "seat=" + seatId;
      window.history.replaceState(null, "", url.toString());
    } catch (err) {
      window.location.hash = "seat=" + seatId;
    }
  }

  function seatFromLocation() {
    var fromQuery = "";
    try { fromQuery = new URLSearchParams(window.location.search).get("seat") || ""; }
    catch (err) { fromQuery = ""; }
    if (seatById(fromQuery)) return fromQuery;
    var hash = window.location.hash.replace(/^#/, "");
    var fromHash = "";
    try { fromHash = new URLSearchParams(hash).get("seat") || ""; }
    catch (err) { fromHash = ""; }
    if (!fromHash && hash.indexOf("seat=") === 0) fromHash = decodeURIComponent(hash.slice(5));
    return seatById(fromHash) ? fromHash : "";
  }

  function openSeat(seatId) {
    var seat = seatById(seatId);
    if (!seat) return;
    currentSeatId = seatId;
    setSeatUrl(seatId);
    if (seat.role === "adjudicator") renderReview();
    else renderSolver();
  }

  function renderPicker() {
    clear(app);
    document.title = "Calibration workspace";
    app.appendChild(el("header", {className: "top", children: [
      el("div", {children: [
        el("h1", {text: "Calibration workspace"}),
        el("p", {className: "lede", text: DATA.pilot_id})
      ]})
    ]}));
    app.appendChild(el("h2", {text: "Choose a seat"}));
    var grid = el("div", {className: "grid-seats"});
    (DATA.seats || []).forEach(function (seat) {
      grid.appendChild(el("button", {
        type: "button",
        className: "card seat-card",
        onClick: function () { openSeat(seat.id); },
        children: [
          el("strong", {text: seat.title}),
          el("span", {className: "muted", text: seat.id})
        ]
      }));
    });
    app.appendChild(grid);
  }

  var requested = seatFromLocation();
  if (requested) openSeat(requested);
  else renderPicker();
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
