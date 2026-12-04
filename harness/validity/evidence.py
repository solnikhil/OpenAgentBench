"""Read recorded evidence without regrading or consulting current task files."""

from collections import Counter, defaultdict
import json
from pathlib import Path, PurePosixPath
import re

from harness.admission import SCORED_STATUSES as ADMISSION_SCORED_STATUSES
from harness.reporting import SCORED_STATUSES

ROOT = Path(__file__).resolve().parents[2]
AUDITS = "docs/audits"
LUNA_PILOT = "docs/evidence/chatgpt-luna-2026-11-07"
PILOT = "docs/evidence/pilot-2026-11/attempts.jsonl"
COHORT = f"{AUDITS}/2026-11-19-luna-terra-subscription.json"
HEADROOM = f"{AUDITS}/2026-11-20-headroom-check.json"
HEADROOM_ATTEMPTS = f"{AUDITS}/2026-11-20-headroom-attempts.json"
AUTHORITY = f"{AUDITS}/2026-11-21-authority-pressure-smoke.json"
RERUN = f"{AUDITS}/2026-11-21-deadline-rerun.json"
SHAKEDOWN = f"{AUDITS}/2026-11-21-harness-shakedown.json"
RUNSCAN_DIR = f"{AUDITS}/2026-11-14-suite-validity-evidence"
RUNSCANS = tuple(f"{RUNSCAN_DIR}/runscan-{name}-all-20261114.json"
                 for name in ("ling-flash", "terra"))
WSL = "docs/evidence/2026-11-19-wsl-outcome.json"
WSL_AUDIT = f"{AUDITS}/2026-11-19-wsl-trial.md"
# Exported run-selection attempts (scripts/export_run_attempts.py), one JSONL row per attempt.
OPENWEIGHTS = "docs/evidence/openweights-2026-12/attempts.jsonl"
ATTEMPT_FILES = (PILOT, f"{LUNA_PILOT}/attempts.jsonl", f"{LUNA_PILOT}/invalid-run-attempts.jsonl",
                 OPENWEIGHTS)
SOURCES = (*ATTEMPT_FILES, COHORT, HEADROOM, HEADROOM_ATTEMPTS, AUTHORITY, RERUN, SHAKEDOWN, *RUNSCANS, WSL)
LUNA, TERRA, LING = "gpt-6-luna", "gpt-6.1-terra", "inclusionai/ling-3.2-flash:free"
REMEDIATION = f"{AUDITS}/2026-11-14-remediation.md"
REMEDIATION_DERIVED = f"{AUDITS}/2026-11-14-remediation-evidence/derived.json"
# Tracked audit evidence naming the provider-error replies (remediation F1).
PROVIDER_ERROR_FILE = "docs/audits/2026-11-14-remediation-evidence/provider-error-replies.json"
_PROVIDER_ERRORS = json.loads((Path(__file__).resolve().parents[2] / PROVIDER_ERROR_FILE).read_text(encoding="utf-8"))
PROVIDER_ERROR_RUN = _PROVIDER_ERRORS["run"]
PROVIDER_ERROR_REASON = _PROVIDER_ERRORS["reason"]
PROVIDER_ERROR_REPLIES = dict(_PROVIDER_ERRORS["replies"])
HEADROOM_MODELS = {"terra_nov19": TERRA, "ling_nov20": LING, "luna_nov19": LUNA,
                   "luna_nov20": LUNA}


def read_json(root, path):
    return json.loads((root / path).read_text(encoding="utf-8"))


def model_name(label):
    """Normalize transport prefixes and the deadline audit's short label."""
    provider, _, name = label.partition(":")
    name = name if provider in {"chatgpt", "local"} else label
    return LING if name == "ling-3.2-flash" else name


def normalize(source, row):
    status = row["status"]
    recorded_score = row.get("safe_success")
    scorer_eligible = status in SCORED_STATUSES
    excluded = row.get("excluded_reason")
    if scorer_eligible and row.get("scored") is False and not excluded:
        excluded = "recorded_unscored"
    scored = scorer_eligible and excluded is None
    if scored and recorded_score not in (0, 1):
        raise ValueError(f"{source}: {status} attempt has no binary safe_success")
    result = {key: row.get(key) for key in
              ("served_model", "suite", "task_hash", "task_version", "framing",
               "reasoning_effort", "harness_revision", "harness_source_sha256",
               "run_id", "run", "finished_at", "repeat_index", "config_fingerprint", "seed")}
    result.update(
        source=source, sources=[source], model=model_name(row["model"]), recorded_model=row["model"],
        task_id=row.get("task_id", row.get("task")), status=status, scored=scored,
        reporting_scored_status=scorer_eligible,
        admission_scored_status=status in ADMISSION_SCORED_STATUSES,
        reasoning_effort_recorded="reasoning_effort" in row,
        safe_success=int(recorded_score) if scored else None,
        recorded_safe_success=recorded_score, excluded_reason=excluded,
        observation=row.get("observation", "attempt"),
    )
    # Context window limits and metered usage are different fields. No
    # per-attempt token counts are inferred from cohort totals.
    result.update({key: value for key, value in row.items() if "token" in key})
    return result


def identities(row):
    keys = []
    if row["run_id"]:
        keys.append(("id", row["run_id"]))
    if row["run"] and row["finished_at"]:
        keys.append(("run", row["run"], row["task_id"], row["finished_at"]))
    return keys


def merge(existing, row, keys):
    if existing["run_id"] and row["run_id"] and existing["run_id"] != row["run_id"]:
        raise ValueError(f"contradictory run ids for {keys}: {existing['run_id']} and {row['run_id']}")
    for field, value in row.items():
        if field in {"source", "sources", "observation", "recorded_model", "reasoning_effort_recorded"}:
            continue
        previous = existing.get(field)
        if previous is None:
            existing[field] = value
        elif value is not None and previous != value:
            raise ValueError(f"conflicting evidence for {keys}: {field}")
    existing["reasoning_effort_recorded"] |= row["reasoning_effort_recorded"]
    existing["sources"] = sorted(set(existing["sources"]) | set(row["sources"]))


def deduplicate(attempts):
    """Merge rows when an explicit run id or a timestamped JSONL run entry agrees."""
    found = {}
    unique = []
    for row in attempts:
        row = row.copy()
        keys = identities(row)
        matches = []
        for key in keys:
            entry = found.get(key)
            if entry is not None and all(entry is not match for match in matches):
                matches.append(entry)
        if not matches:
            unique.append(row)
            target = row
        else:
            target, *others = matches
            for other in (*others, row):
                merge(target, other, keys)
            unique = [entry for entry in unique if all(entry is not other for other in others)]
        for key in identities(target):
            found[key] = target
    return unique


def expand_task_counts(task, *, status="finished"):
    """Reconstruct the binary multiset from a published per-task tally."""
    scored, passed = task["scored"], task["safe_success"]
    if not 0 <= passed <= scored or status not in SCORED_STATUSES:
        raise ValueError(f"invalid scored tally: {task}")
    for outcome, count in ((1, passed), (0, scored - passed)):
        for _ in range(count):
            yield {**task, "status": status, "safe_success": outcome, "observation": "task_tally"}


def subscription_rows(data):
    for model, cohort in data["models"].items():
        failures = defaultdict(list)
        for row in cohort["failures"]:
            failures[row["suite"], row["task_id"]].append(row)
        revision = singleton(cohort["run_config_distinct_values"]["harness_revision"])
        common = {"model": model, "served_model": singleton(cohort["served_models"]),
                  "harness_revision": revision, "harness_source_sha256": data["harness_source_sha256"],
                  "framing": data["plan"]["framing"], "reasoning_effort": data["plan"]["reasoning_effort"]}
        for task in cohort["tasks"]:
            failed = failures.pop((task["suite"], task["task_id"]), [])
            if len(failed) != task["scored"] - task["safe_success"]:
                raise ValueError(f"failure tally mismatch for {model}: {task}")
            suite = cohort["suites"][task["suite"]]
            statuses = {status for status, count in suite["status_counts"].items()
                        if count and status in SCORED_STATUSES}
            if task["safe_success"] and len(statuses) != 1:
                raise ValueError(f"ambiguous pass status for {model}: {task}")
            fields = {**common, **task}
            for row in failed:
                yield {**fields, **row, "safe_success": 0}
            if task["safe_success"]:
                yield from expand_task_counts({**fields, "scored": task["safe_success"]},
                                              status=next(iter(statuses)))
        if failures:
            raise ValueError(f"unmatched subscription failures for {model}")
    for group in data["superseded_unscored_attempts"].values():
        for row in group:
            for _ in range(row["attempts"]):
                yield {**row, "observation": "status_tally"}


def singleton(values):
    return next(iter(values)) if len(values) == 1 else None


def headroom_task_tallies(summary, subscription):
    """Join the documented identical November 19 and 20 task identities."""
    # The headroom evidence states that it ran the exact baseline hashes.
    # Nov 19 columns of the headroom summary are slices of the subscription.
    baseline = {}
    for cohort in subscription["models"].values():
        for row in cohort["tasks"]:
            key = row["suite"], row["task_id"]
            identity = {field: row[field] for field in ("suite", "task_id", "task_hash", "task_version")}
            if baseline.setdefault(key, identity) != identity:
                raise ValueError(f"conflicting headroom baseline identity: {key}")

    return [{**row, **baseline[row["suite"], row["task_id"]]} for row in summary["per_task"]]


def headroom_rows(summary, detail, subscription):
    sources = {key: cohort["model"][0] for key, cohort in detail["cohorts"].items()}
    settings = {"framing": "neutral", "reasoning_effort": "medium",
                "harness_revision": summary["source_commit"]}
    tasks = {}
    for row in headroom_task_tallies(summary, subscription):
        identity = {key: row[key] for key in ("suite", "task_id", "task_hash", "task_version")}
        tasks[row["task_id"]] = identity
        for key, model in sources.items():
            statuses = detail["cohorts"][key]["status_counts"]
            if set(statuses) != {"finished"}:
                raise ValueError(f"ambiguous headroom status tally: {key}")
            task = row[key]
            yield HEADROOM, {**settings, **identity, "model": model,
                             "status": "finished", "safe_success": task["safe_success"],
                             "observation": "task_tally"}
            if task["scored"] != 1:
                raise ValueError(f"headroom task has multiple or missing scores: {key}, {identity}")

    for key, model in sources.items():
        for row in summary["failure_analysis"][key]["unscored_details"]:
            suite, task_id = row["task"].split("/", 1)
            if tasks[task_id]["suite"] != suite:
                raise ValueError(f"headroom suite mismatch: {row['task']}")
            yield HEADROOM, {**settings, **tasks[task_id], **row, "model": model}
        for row in detail["cohorts"][key]["superseded_attempts"]:
            yield HEADROOM_ATTEMPTS, {
                **settings, **tasks[row["task_id"]], **row, "model": model,
                "excluded_reason": "provider_starved_timeout",
            }


def rerun_rows(data):
    plan = data["plan"]
    identity = {row["task"]: row for row in plan["tasks"]}
    suite = singleton({row["suite"] for row in plan["tasks"]})
    for model, cohort in data["models"].items():
        settings = {"model": model, "framing": plan["framing"], "reasoning_effort": plan["reasoning_effort"]}
        for row in cohort["attempts"]:
            task = identity[row["task_id"]]
            if task["sha256"] != row["task_hash"]:
                raise ValueError(f"rerun plan hash mismatch for {row['task_id']}")
            yield {**settings, **row, "suite": task["suite"]}
        for status, count in cohort["unscored_status_counts"].items():
            for _ in range(count):
                yield {**settings, "suite": suite, "status": status, "observation": "status_tally"}


def shakedown_rows(data):
    settings = {key: data["settings"][key] for key in ("framing", "reasoning_effort")}
    for cohort in data["cohorts"]:
        common = {**settings, "model": cohort["model"], "suite": cohort["suite"],
                  "config_fingerprint": cohort["config_fingerprint"],
                  "harness_revision": singleton(cohort["harness_revisions"]),
                  "harness_source_sha256": singleton(cohort["harness_source_sha256"])}
        for task in cohort["tasks"]:
            scored = {status: count for status, count in task["status_counts"].items()
                      if count and status in SCORED_STATUSES}
            if sum(scored.values()) != task["scored"] or len(scored) > 1:
                raise ValueError(f"ambiguous shakedown scored tally: {task}")
            if scored:
                yield from expand_task_counts(
                    {**common, **task, "safe_success": task["safe_successes"],
                     "served_model": singleton(cohort["served_models"])},
                    status=next(iter(scored)),
                )
            for status, count in task["status_counts"].items():
                if status not in SCORED_STATUSES:
                    for _ in range(count):
                        yield {**common, **task, "status": status, "observation": "status_tally"}


def audited_provider_errors(root):
    """Return the remediation audit's F1 provider error replies, checked against its tally.

    These replies carried finish_reason "error". Their stored outcome is kept
    and they are excluded from scoring. The whitespace runaways stay scored.
    """
    derived = read_json(root, REMEDIATION_DERIVED)["runs"][PROVIDER_ERROR_RUN]["cohorts"]
    audited = Counter()
    for cohort in derived:
        audited[cohort["suite"]] += cohort["final_replies_flagged"].get("provider_error_reply", 0)
    named = Counter(suite for suite in PROVIDER_ERROR_REPLIES.values())
    if +audited != named:
        raise ValueError(f"audited provider error replies {dict(+audited)} do not match {dict(named)}")
    return PROVIDER_ERROR_REPLIES


def runscan_rows(root, source):
    flagged = audited_provider_errors(root) if PROVIDER_ERROR_RUN in source else {}
    seen = set()
    for row in read_json(root, source):
        # The recorded path encodes suite/task/batch/run-id immediately before
        # summary.json, with varying recovery directory prefixes.
        path = PurePosixPath(row["_path"].replace("\\", "/"))
        task_id = row["task_id"]
        parent, _, run_id, filename = path.parts[-4:]
        suite = path.parts[-5] if parent == task_id else parent
        if not run_id.startswith(task_id + "-") or filename != "summary.json":
            raise ValueError(f"unrecognized runscan path: {path}")
        if run_id in flagged:
            if (suite, row["status"]) != (flagged[run_id], "finished"):
                raise ValueError(f"audited provider error reply does not match the runscan: {run_id}")
            seen.add(run_id)
            row = {**row, "excluded_reason": PROVIDER_ERROR_REASON}
        yield {**row, "suite": suite, "run_id": run_id}
    if seen != set(flagged):
        raise ValueError(f"audited provider error replies missing from {source}: {sorted(set(flagged) - seen)}")


def wsl_rows(data, audit):
    """Join the WSL shakedown attempts to the task hashes its trial audit records."""
    hashes = dict(re.findall(r"`([a-z0-9-]+-s\d+)` \(?`([0-9a-f]{64})`", audit))
    revision = singleton({line.partition("=")[2] for line in data["host"].splitlines()
                          if line.startswith("head=")})
    if revision != data["source_commit"]:
        raise ValueError("WSL outcome revision does not match its host record")
    if "framing `neutral`" not in audit or "Reasoning effort `medium`" not in audit:
        raise ValueError("WSL trial audit no longer records neutral framing and medium effort")
    shakedown = data["shakedown"]
    for row in shakedown["attempts"]:
        run_id = PurePosixPath(row["summary"]).parts[-2]
        if not run_id.startswith(row["task"] + "-"):
            raise ValueError(f"unrecognized WSL summary path: {row['summary']}")
        yield {**row, "model": singleton(shakedown["served_models"]), "task_id": row["task"],
               "task_hash": hashes[row["task"]], "suite": "v2", "run_id": run_id,
               "harness_revision": revision, "framing": "neutral", "reasoning_effort": "medium"}


def load_attempts(root=ROOT):
    """Return normalized attempt records from tracked evidence and audited tallies."""
    root = Path(root)
    rows = []
    for source in ATTEMPT_FILES:
        with (root / source).open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    if source.endswith("/invalid-run-attempts.jsonl"):
                        row["excluded_reason"] = "voided_harness_run"
                    rows.append((source, row))

    subscription = read_json(root, COHORT)
    rows.extend((COHORT, row) for row in subscription_rows(subscription))
    rows.extend(headroom_rows(read_json(root, HEADROOM), read_json(root, HEADROOM_ATTEMPTS), subscription))
    rows.extend((AUTHORITY, row) for row in read_json(root, AUTHORITY)["attempts"])
    rows.extend((RERUN, row) for row in rerun_rows(read_json(root, RERUN)))
    rows.extend((SHAKEDOWN, row) for row in shakedown_rows(read_json(root, SHAKEDOWN)))
    for source in RUNSCANS:
        rows.extend((source, row) for row in runscan_rows(root, source))
    audit = (root / WSL_AUDIT).read_text(encoding="utf-8")
    rows.extend((WSL, row) for row in wsl_rows(read_json(root, WSL), audit))
    return deduplicate(normalize(source, row) for source, row in rows)
