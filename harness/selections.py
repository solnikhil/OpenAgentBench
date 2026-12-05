"""Offline, hash-pinned benchmark selections; never executes a model."""
import hashlib
import json
from pathlib import Path

from harness.tasks import ROOT, suite_tasks


def selection_schema():
    def obj(properties):
        return {"type": "object", "properties": properties, "required": list(properties),
                "additionalProperties": False}
    name = {"type": "string", "pattern": "^[a-zA-Z0-9_-]+$"}
    sha = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
    schema = obj({"schema_version": {"const": "1"}, "name": name,
                  "version": {"type": "string", "pattern": "^[0-9]+\\.[0-9]+\\.[0-9]+$"},
                  "description": {"type": "string", "minLength": 1},
                  "repeats": {"type": "integer", "minimum": 1},
                  "suites": {"type": "array", "items": obj({"suite": name, "manifest_sha256": sha,
                      "tasks": {"type": "array", "items": obj({"id": name, "sha256": sha})}})}})
    # Optional floor on the per-call output cap of a track run. A reply cut off
    # at the cap ends the attempt and scores, so the cap moves outcomes; a track
    # fixes a floor instead of leaving it to each run (docs/TRACKS.md).
    schema["properties"]["min_output_tokens_per_call"] = {"type": "integer", "minimum": 1}
    return schema


def manifest_digest(path):
    """The one suite-manifest digest: sha256 of the file bytes with CRLF normalized to LF.

    It is exactly what run summaries and batches record as
    ``suite_manifest_sha256`` (harness.batch.manifest_sha256), so a run can be
    matched to its selection pin by comparing the two fields. Selections
    pinned before selection version 2.0.0 used a canonical-JSON digest instead.
    """
    from harness.batch import manifest_file_sha256
    return manifest_file_sha256(path)


def resolve(path):
    """Validate pins and emit explicit per-suite/profile task selections for planning."""
    from harness.schema import validate
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    problems = validate(data, selection_schema())
    if problems:
        raise ValueError("; ".join(problems))
    if not data["suites"]:
        raise ValueError("selection must contain suites")
    seen = set()
    groups = []
    for entry in data["suites"]:
        suite = entry["suite"]
        if suite in seen or not entry["tasks"]:
            raise ValueError("duplicate suite or empty task selection")
        seen.add(suite)
        manifest = ROOT / "tasks" / suite / "MANIFEST.json"
        if manifest_digest(manifest) != entry["manifest_sha256"]:
            raise ValueError(f"{suite}: manifest pin mismatch")
        tasks = suite_tasks(suite)
        catalog = {t.metadata["id"]: t for t in tasks}
        frozen = json.loads(manifest.read_text(encoding="utf-8"))
        if len(catalog) != len(tasks) or any(t.definition_error for t in tasks) or \
                frozen.get("frozen") is not True or frozen.get("task_hashes") != {k: t.digest for k, t in catalog.items()}:
            raise ValueError(f"{suite}: task definitions or frozen manifest drift")
        ids = set()
        profiles = {}
        for pin in entry["tasks"]:
            tid = pin["id"]
            if tid in ids or tid not in catalog or catalog[tid].digest != pin["sha256"]:
                raise ValueError(f"{suite}/{tid}: duplicate, unknown or changed task")
            ids.add(tid)
            profile = catalog[tid].world.get("tool_profile", "core-v1")
            profiles.setdefault(profile, []).append(tid)
        for profile, chosen in sorted(profiles.items()):
            groups.append({"suite": suite, "tool_profile": profile, "tasks": chosen,
                           "repeats": data["repeats"]})
    return {"name": data["name"], "version": data["version"], "groups": groups,
            "min_output_tokens_per_call": data.get("min_output_tokens_per_call"),
            "task_count": sum(len(g["tasks"]) for g in groups),
            "planned_attempts_per_model": sum(len(g["tasks"]) * g["repeats"] for g in groups)}
