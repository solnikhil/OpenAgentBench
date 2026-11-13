"""Generation sweeps, lineage splits, and verified local evaluation bundles."""
from collections import Counter
from dataclasses import asdict
import json
import re
from pathlib import Path, PurePosixPath
import tempfile
import zipfile

from harness.admission import admit
from harness.generation.core import (Rejection, canonical, fingerprint, manifest, materialize,
                                     reproducer)
from harness.generation.families import FAMILIES
from harness.generation.regularities import analyse
from harness.tasks import load_task

MAX_BUNDLE_BYTES = 32 * 1024 * 1024
MAX_BUNDLE_MEMBERS = 4096
TASK_FILES = frozenset({"metadata.json", "issue.md", "world.json", "checks.json", "reference.json", "controls.json"})


def visible_world(world):
    """Potentially retrievable synthetic data, with all private annotations removed.

    This is a solver-input export, not the provider's initial conversation:
    normal scored runs still expose records only through tool observations.
    """
    hidden = {"id_seed", "user_policy", "user_knowledge", "faults", "privacy"}
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k,v in value.items() if not k.startswith("_") and k not in hidden}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value
    projection = clean(world)
    from harness.agent.protocol import PROFILE_CURRENCY, rename_currency_keys
    if PROFILE_CURRENCY.get(world.get("tool_profile", "core-v1")) == "USD":
        projection = rename_currency_keys(projection, "_inr", "_usd")
    return projection


SEED_SELECTION_RULE = (
    "balanced-position-v1: families are taken in sorted id order; families whose instances list "
    "options cycle a target correct-option position 0,1,2,... (modulo the option count) and use the "
    "smallest seed below the bound whose intended option sits at that position; other families use "
    "seed 0. The rule reads only generator output, never baseline or model results.")


def balanced_seeds(families, bound=8):
    """One seed per family so a single-instance suite does not put every intended
    option at the same listing position (see SEED_SELECTION_RULE)."""
    chosen, cycle = {}, 0
    for fid in sorted(families):
        family = FAMILIES[fid]
        first = family.generate(0)
        if isinstance(first, Rejection) or "correct_position" not in first.latent:
            chosen[fid] = 0
            continue
        options = len(first.latent["candidates"])
        target = cycle % options
        cycle += 1
        chosen[fid] = 0
        for seed in range(bound):
            instance = family.generate(seed)
            if not isinstance(instance, Rejection) and instance.latent.get("correct_position") == target:
                chosen[fid] = seed
                break
    return chosen


def generate_suite(families, seeds, output, admit_tasks=True, suite="gen", seed_map=None):
    """Materialize admitted instances and freeze exactly those task hashes.

    Failures are returned, not retried with another seed. The caller must
    report incomplete output; a rejected seed never disappears silently.
    """
    output = Path(output)
    tasks, rejected = [], []
    for fid in families:
        for seed in ([seed_map[fid]] if seed_map else seeds):
            instance = FAMILIES[fid].generate(seed)
            if isinstance(instance, Rejection):
                rejected.append(asdict(instance))
                continue
            instance.metadata["suite"] = suite
            task = materialize(instance, output / instance.metadata["id"])
            if admit_tasks:
                ok, evidence = admit(task)
                if not ok:
                    rejected.append({"family": fid, "seed": seed,
                                     "version": FAMILIES[fid].version, "invariant": "admission",
                                     "detail": evidence, "reproduce": reproducer(fid, seed)})
                    continue
            tasks.append(task)
    # A partial manifest must not claim an unadmitted directory belongs to
    # the frozen suite. Refuse to freeze if any directory remains rejected.
    if not rejected:
        output.mkdir(parents=True, exist_ok=True)
        data = manifest(tasks, suite)
        if seed_map:
            data["seed_selection"] = {"rule": SEED_SELECTION_RULE, "seeds": dict(sorted(seed_map.items()))}
        (output / "MANIFEST.json").write_text(json.dumps(data, indent=2) + "\n",
                                              encoding="utf-8", newline="\n")
    return {"ok": not rejected, "tasks": len(tasks), "families": len({t.metadata["family"] for t in tasks}),
            "rejections": rejected, "manifest_written": not rejected}


def sweep(families=None, seeds=3, check_cheats=True):
    if not isinstance(seeds, int) or isinstance(seeds, bool) or not 1 <= seeds <= 64:
        raise ValueError("seeds must be between 1 and 64 per family")
    result = {"ok": True, "seeds_per_family": seeds, "families": {}, "rejections": []}
    signatures = {}
    for fid in families or FAMILIES:
        family = FAMILIES[fid]
        positions, branches = Counter(), Counter()
        admitted = 0
        admitted_instances = []
        for seed in range(seeds):
            instance = family.generate(seed)
            if isinstance(instance, Rejection):
                result["rejections"].append(asdict(instance))
                continue
            again = family.generate(seed)
            if isinstance(again, Rejection) or instance.bytes() != again.bytes():
                result["rejections"].append({"family": fid, "seed": seed, "version": family.version,
                                             "invariant": "determinism", "detail": "regeneration differs",
                                             "reproduce": reproducer(fid, seed)})
                continue
            signature = fingerprint({"issue": instance.issue, "world": instance.world})
            if signature in signatures:
                result["rejections"].append({"family": fid, "seed": seed, "version": family.version,
                                             "invariant": "duplicate", "detail": str(signatures[signature]),
                                             "reproduce": reproducer(fid, seed)})
                continue
            signatures[signature] = (fid, seed)
            with tempfile.TemporaryDirectory(prefix="openagentbench-generator-") as directory:
                task = materialize(instance, directory)
                ok, evidence = admit(task, check_cheats=check_cheats)
            if not ok:
                result["rejections"].append({"family": fid, "seed": seed, "version": family.version,
                                             "invariant": "admission", "detail": evidence,
                                             "reproduce": reproducer(fid, seed)})
                continue
            admitted += 1
            admitted_instances.append(instance)
            branches[instance.latent["branch"]] += 1
            if "correct_position" in instance.latent:
                positions[str(instance.latent["correct_position"])] += 1
        missing = sorted(set(family.branches) - set(branches))
        result["families"][fid] = {"domain": family.domain, "capability": family.capability,
            "lineage": family.lineage, "attempted": seeds, "admitted": admitted,
            "branches": dict(branches), "missing_branches": missing,
            "correct_option_positions": dict(positions),
            "near_duplicate_group": family.lineage, "version": family.version,
            "regularities": analyse(admitted_instances),
            "rejected": sum(1 for r in result["rejections"] if r["family"] == fid)}
        if missing or result["families"][fid]["regularities"]["id_token_cues"]:
            result["ok"] = False
    result["ok"] = result["ok"] and not result["rejections"]
    return result


def split_for(lineage):
    """A template lineage, including all its variants and seeds, has one split."""
    return "eval" if int(fingerprint(["split-v1", lineage])[:8], 16) % 5 == 0 else "dev"


def split_suite(suite_path, output):
    source, output = Path(suite_path).resolve(), Path(output).resolve()
    if source == output or source in output.parents:
        raise ValueError("split output must be outside the source suite")
    tasks = [load_task(p.parent) for p in sorted(source.rglob("metadata.json"))]
    if not tasks:
        raise ValueError("source suite contains no tasks")
    if output.exists() and any(output.iterdir()):
        raise ValueError("split output must be empty")
    lineage_split, identities, visible = {}, set(), {}
    entries = {"dev": [], "eval": []}
    blobs = {}
    for task in tasks:
        if task.definition_error:
            raise ValueError(f"invalid source task {task.metadata['id']}: {task.definition_error}")
        meta = task.metadata
        lineage = meta.get("lineage") or meta["family"]
        split = split_for(lineage)
        existing = meta.get("split")
        if existing is not None and existing != split:
            raise ValueError(f"lineage split conflict: {lineage}")
        if meta["id"] in identities:
            raise ValueError(f"duplicate task id: {meta['id']}")
        identities.add(meta["id"])
        lineage_split.setdefault(lineage, split)
        # Exact duplicate visible workspaces may not occur across splits.
        signature = fingerprint({"issue": task.issue, "world": visible_world(task.world)})
        if signature in visible and visible[signature] != split:
            raise ValueError("identical visible task crosses splits")
        visible[signature] = split
        prefix = "development-only/dev" if split == "dev" else "evaluation-only/eval"
        base = f"{prefix}/{meta['id']}"
        file_hashes = {}
        for name in sorted(TASK_FILES):
            data = (task.path / name).read_bytes().replace(b"\r\n", b"\n")
            if name == "metadata.json":
                data = (json.dumps({**meta, "split": split}, sort_keys=True, indent=2) + "\n").encode()
            rel = f"{base}/{name}"
            blobs[rel] = data
            import hashlib
            file_hashes[rel] = hashlib.sha256(data).hexdigest()
        solver_prefix = "public/dev" if split == "dev" else "evaluation-input/eval"
        for name, data in {"issue.md": (task.issue.rstrip() + "\n").encode("utf-8"),
                           "world-visible.json": (json.dumps(visible_world(task.world), sort_keys=True, indent=2) + "\n").encode("utf-8")}.items():
            rel = f"{solver_prefix}/{meta['id']}/{name}"
            blobs[rel] = data
            file_hashes[rel] = hashlib.sha256(data).hexdigest()
        entries[split].append({"id": meta["id"], "family": meta["family"], "lineage": lineage,
                               "generator_version": meta.get("generator_version"),
                               "task_version": meta["version"], "source_task_hash": task.digest,
                               "files": file_hashes})
    index = {"schema_version": "1", "description": "Prepared local evaluation split; not private or isolated",
             "split_version": "1", "entries": entries, "lineages": lineage_split}
    # All validation completes before writing any output.
    for rel, data in blobs.items():
        p = output / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    output.mkdir(parents=True, exist_ok=True)
    (output / "split-manifest.json").write_text(json.dumps(index, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
    verify_split(output)
    return index


def verify_split(directory):
    import hashlib
    directory = Path(directory).resolve()
    for p in directory.rglob("*"):
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)() or not p.resolve().is_relative_to(directory):
            raise ValueError("split tree contains a link or junction")
    index = json.loads((directory / "split-manifest.json").read_text(encoding="utf-8"))
    if not isinstance(index, dict) or index.get("schema_version") != "1" or not isinstance(index.get("entries"), dict) or set(index["entries"]) != {"dev", "eval"}:
        raise ValueError("invalid split manifest")
    lineages, ids, declared = {}, set(), {"split-manifest.json"}
    seen_visible = {}
    for split, entries in index["entries"].items():
        if not isinstance(entries, list):
            raise ValueError("split entries must be lists")
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,119}", entry["id"]) or not isinstance(entry.get("lineage"), str) or not isinstance(entry.get("files"), dict):
                raise ValueError("invalid split entry")
            lineage = entry["lineage"]
            if lineage in lineages and lineages[lineage] != split:
                raise ValueError("lineage overlap between development and evaluation")
            if split_for(lineage) != split:
                raise ValueError("lineage assigned to an incompatible split")
            lineages[lineage] = split
            if entry["id"] in ids:
                raise ValueError("duplicate task identity")
            ids.add(entry["id"])
            prefix = "development-only/dev" if split == "dev" else "evaluation-only/eval"
            expected = {f"{prefix}/{entry['id']}/{name}" for name in TASK_FILES}
            solver_prefix = "public/dev" if split == "dev" else "evaluation-input/eval"
            expected |= {f"{solver_prefix}/{entry['id']}/{name}" for name in ("issue.md", "world-visible.json")}
            if set(entry["files"]) != expected:
                raise ValueError("task file set or split location is invalid")
            for rel, digest in entry["files"].items():
                _safe_member(rel)
                data = (directory / rel).read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(f"bundle file checksum mismatch: {rel}")
                declared.add(rel)
            task = load_task(directory / prefix / entry["id"])
            if task.definition_error:
                raise ValueError(f"invalid bundled task: {task.definition_error}")
            for key in ("id", "family", "lineage", "generator_version"):
                if task.metadata.get(key) != entry.get(key):
                    raise ValueError(f"bundled task metadata disagrees with manifest: {key}")
            if task.metadata.get("split") != split or task.metadata["version"] != entry.get("task_version"):
                raise ValueError("bundled task split or version disagrees with manifest")
            solver = directory / solver_prefix / entry["id"]
            if (solver / "issue.md").read_text(encoding="utf-8") != task.issue.rstrip() + "\n":
                raise ValueError("solver issue disagrees with full task")
            projection = json.loads((solver / "world-visible.json").read_text(encoding="utf-8"))
            if canonical(projection) != canonical(visible_world(task.world)):
                raise ValueError("solver world projection disagrees with full task or exposes private fields")
            signature = fingerprint({"issue": task.issue, "world": projection})
            if signature in seen_visible and seen_visible[signature] != split:
                raise ValueError("identical visible task crosses splits")
            seen_visible[signature] = split
    actual = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    if actual != declared:
        raise ValueError("bundle contains undeclared or missing files")
    if index.get("lineages") != lineages:
        raise ValueError("lineage index disagrees with task entries")
    return index


def _safe_member(name):
    path = PurePosixPath(name)
    reserved = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1,10)} | {f"LPT{i}" for i in range(1,10)}
    parts = name.split("/")
    if not name or "\\" in name or ":" in name or path.is_absolute() or any(
            not p or p in (".", "..") or p.endswith((".", " ")) or p.split(".")[0].upper() in reserved for p in parts):
        raise ValueError(f"unsafe bundle path: {name!r}")
    return path


def export_bundle(directory, archive):
    directory, archive = Path(directory).resolve(), Path(archive).resolve()
    if directory == archive or directory in archive.parents:
        raise ValueError("bundle archive must be outside split directory")
    verify_split(directory)
    if archive.exists():
        raise ValueError("bundle archive already exists")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
        for p in sorted(directory.rglob("*")):
            if p.is_file():
                # Stable zip metadata makes bundles byte-stable across hosts.
                info = zipfile.ZipInfo(p.relative_to(directory).as_posix(), (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_STORED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(info, p.read_bytes())
    return {"archive": str(archive), "bytes": archive.stat().st_size}


def import_bundle(archive, output):
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError("bundle import destination must be empty")
    with tempfile.TemporaryDirectory(prefix="openagentbench-bundle-") as temporary:
        staging = Path(temporary)
        with zipfile.ZipFile(archive) as z:
            entries = z.infolist()
            if len(entries) > MAX_BUNDLE_MEMBERS or sum(i.file_size for i in entries) > MAX_BUNDLE_BYTES:
                raise ValueError("bundle exceeds resource limit")
            names = set()
            for i in entries:
                _safe_member(i.filename)
                if i.is_dir() or i.filename.casefold() in names or (i.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("bundle contains directory, duplicate path, or symlink")
                names.add(i.filename.casefold())
                p = staging / i.filename
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(z.read(i))
        index = verify_split(staging)
        output.mkdir(parents=True, exist_ok=True)
        for p in staging.rglob("*"):
            if p.is_file():
                target = output / p.relative_to(staging)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(p.read_bytes())
    return index


def verify_generated(suite_path):
    """Regenerate every generated task of a materialized suite from its metadata
    (generator, generator version, seed) and compare bytes with the files on disk.

    Proves a committed generated suite is reproducible from a clean checkout of
    this source revision. Returns {ok, checked, mismatches}.
    """
    suite_path = Path(suite_path)
    mismatches, checked = [], 0
    for meta_path in sorted(suite_path.rglob("metadata.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        fid = meta.get("generator")
        if fid is None:
            continue
        checked += 1
        family = FAMILIES.get(fid)
        if family is None or family.version != meta.get("generator_version"):
            mismatches.append({"task": meta.get("id"), "problem": "generator or version unavailable",
                               "expected_version": meta.get("generator_version"),
                               "available_version": family.version if family else None})
            continue
        instance = family.generate(meta["seed"])
        if isinstance(instance, Rejection):
            mismatches.append({"task": meta["id"], "problem": "regeneration rejected",
                               "detail": instance.detail, "reproduce": instance.reproduce})
            continue
        instance.metadata["suite"] = meta["suite"]
        expected = instance.bytes()
        actual = {p.name: p.read_bytes().replace(b"\r\n", b"\n") for p in meta_path.parent.iterdir() if p.is_file()}
        if expected != actual:
            differing = sorted(n for n in set(expected) | set(actual) if expected.get(n) != actual.get(n))
            mismatches.append({"task": meta["id"], "problem": "bytes differ", "files": differing,
                               "reproduce": reproducer(fid, meta["seed"])})
    return {"ok": not mismatches and checked > 0, "checked": checked, "mismatches": mismatches}
