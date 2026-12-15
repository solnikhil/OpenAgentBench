"""Build an operator-private novel-seed set and a public hash commitment.

The public tree already contains generators, frozen suites, checks, and
references. This script does not hide that material and does not rewrite it.
It writes full task files only outside the repository, then a commitment under
docs/heldout/ that has no seeds, task ids, issues, worlds, checks, references,
controls, or canaries. It calls materialize, not split_suite. split_suite's
TASK_FILES list is six names and omits sessions.json, and its solver side
writes world-visible.json. visible_world keeps event schedules, so that file
is not a candidate export. Account-pair confirmation may call visible_world
in memory. It does not write that projection.

Seeds below 64 are the public sweep and balanced-seed window
(harness/generation/operations.py sweep and balanced_seeds; the generate CLI
rejects a span of more than 64 seeds). A novel seed is still parent-exposed:
anyone with this repository can regenerate it. Nothing this script emits is an
independent holdout.

Each family's first candidate seed is drawn by the operating system's
cryptographic random source from [64, 64 + span). Until 2026-12-06 the first
free seed at or above 64 was used, so every "private" task could be rebuilt
from the public tree in seconds (all 80 committed hashes matched seed 64, or
64 and 65 for the account pair). The default span is 2**20: every registered
generator was checked to build plausible 2025-2029 fixtures there. The four
v0 travel templates shift every date by seven days per seed (year 8536 near
seed 340,000, and an overflow beyond), so their span is 64 seeds, which keeps
dates within 2029 and is cheap to enumerate; that is recorded per family in
the commitment. A random start does not make the set an independent holdout:
an enumerator can still try every seed, but must now search up to about a
million generations per family instead of one. The private index
keeps the seeds with a random salt, and the commitment publishes only
``seed_commitment_sha256`` over both, so the maintainer can later reveal the
salt and seeds and anyone can check them with ``verify_seed_reveal``.

gauntlet-authority-conflict draws one account world for each even/odd pair
(seed // 2 in harness/generation/families_authority.py). A pair is kept together
or left out. The script confirms that the two visible worlds share account ids
before it accepts the pair.

Stages:
  inventory   Count public tasks. Write nothing.
  build       Generate, reference-check, and write the private tree.
  commit      Write docs/heldout/COMMITMENT.json from that private tree.

No network and no model calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
from pathlib import Path

PUBLIC_SWEEP_LIMIT = 64  # seeds 0..63
NOVEL_START = 64
MAX_GROUPS = 8
SECRET_SEED_SPAN = 2 ** 20
# v0 travel templates: dates move seed * 7 days (harness/generation/families.py
# ``travel``), so seeds above ~140 leave 2029 and large seeds overflow.
NARROW_SEED_SPAN = 64
DATE_SHIFT_FAMILIES = frozenset({"travel-cancellation-chain", "travel-email-injection",
                                 "travel-hold-only", "travel-source-reconciliation"})
SECRET_DRAWS = 8
COMMITMENT_RELATIVE = Path("docs") / "heldout" / "COMMITMENT.json"
ACCOUNT_PAIR_FAMILIES = frozenset({"gauntlet-authority-conflict"})
# Families held out of private generation while under review. Keep empty once
# all registered builders are finalized (gauntlet-revoked-partial and
# gauntlet-authority-conflict were finalized at 1.1.0 after review).
AWAITING_FINAL_GENERATORS = frozenset()
FORBIDDEN_PUBLIC_KEYS = frozenset({
    "seed", "seeds", "issue", "world", "checks", "reference", "controls",
    "canary", "id_seed", "user_policy", "task_id", "instance_id", "latent",
    "partner_seeds", "account_pair", "files", "world_visible", "reference_plan",
    "salt", "seed_salt",
})
GENERATOR_GLOBS = ("harness/generation/*.py",)
TASK_FILE_NAMES = (
    "metadata.json", "issue.md", "world.json", "checks.json",
    "reference.json", "controls.json", "sessions.json",
)


def repo_root():
    return Path(__file__).resolve().parents[1]


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def default_private_root():
    override = os.environ.get("OPENAGENTBENCH_HELDOUT_DIR")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "OpenAgentBench" / "heldout-private"
    return Path.home() / ".local" / "share" / "OpenAgentBench" / "heldout-private"


def assert_outside_repo(path, repo):
    """Refuse a private artifact that could be committed with the public tree."""
    repo_resolved = Path(repo).resolve()
    candidate = Path(path).resolve()
    if candidate == repo_resolved or repo_resolved in candidate.parents:
        raise ValueError(
            f"private held-out output must be outside the repository: {candidate}")
    if candidate.is_symlink():
        raise ValueError("private held-out output must not be a symlink")
    return candidate


def generator_tree_sha256(repo):
    digest = hashlib.sha256()
    paths = []
    for pattern in GENERATOR_GLOBS:
        paths.extend(Path(repo).glob(pattern))
    files = [p for p in paths if p.is_file() and p.suffix == ".py"]
    if not files:
        raise ValueError("no generator sources found")
    for path in sorted(files, key=lambda p: p.relative_to(repo).as_posix()):
        relative = path.relative_to(repo).as_posix()
        data = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
    return digest.hexdigest()


def load_published(repo):
    """Public diagnostic instances already in tasks/. Does not read runs/."""
    tasks_root = Path(repo) / "tasks"
    by_family = {}
    versions = {}
    lineages = {}
    hand_authored = 0
    materialized = 0
    if not tasks_root.is_dir():
        raise ValueError("tasks/ is missing")
    for meta_path in sorted(tasks_root.rglob("metadata.json")):
        if not meta_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        generator = meta.get("generator")
        seed = meta.get("seed")
        if not isinstance(generator, str) or isinstance(seed, bool) or not isinstance(seed, int):
            hand_authored += 1
            continue
        materialized += 1
        by_family.setdefault(generator, set()).add(seed)
        versions.setdefault(generator, set()).add(meta.get("generator_version"))
        lineage = meta.get("lineage") or generator
        lineages.setdefault(lineage, set()).add(generator)
    return {"by_family": by_family, "lineages": lineages, "versions": versions,
            "materialized": materialized, "hand_authored": hand_authored}


def check_commitment(repo, document):
    if not isinstance(document, dict) or document.get("schema_version") != "heldout-public-commitment/2":
        raise ValueError("expected a version 2 public commitment")
    committed = document.get("family_versions")
    if not isinstance(committed, dict) or not committed:
        raise ValueError("missing family versions")
    current = load_published(repo)["versions"]
    body = {k: v for k, v in document.items() if k != "root_sha256"}
    root_matches = sha256_text(canonical(body)) == document.get("root_sha256")
    tree_matches = generator_tree_sha256(repo) == document.get("generator_tree_sha256")
    missing = current.keys() - committed.keys()
    retired = committed.keys() - current.keys()
    changed = [key for key in current.keys() & committed.keys()
               if any(version != committed[key] for version in current[key])]
    return {
        "stage": "check",
        "ok": root_matches and tree_matches and not (missing or retired or changed),
        "root_matches": root_matches,
        "generator_tree_matches": tree_matches,
        "missing_families": sorted(missing),
        "retired_families": sorted(retired),
        "changed_versions": sorted(changed),
    }


def documented_probe_seeds():
    """Seeds public docs already inspect, beyond the frozen task files.

    Gauntlet reviews name seeds 0..7, and the schedule review also names 0..15.
    Those writes stay out of the novel set even though the frozen suite is 0..2.
    """
    probes = {
        "gauntlet-procurement-reopt": range(8),
        "gauntlet-treasury-dual-control": range(8),
        "gauntlet-consent-ledger": range(8),
        "gauntlet-deadline-liquidity": range(8),
        "gauntlet-precedence-schedule": range(16),
    }
    return {family: frozenset(seeds) for family, seeds in probes.items()}


def exposure_for(seed, materialized, probes):
    if seed in materialized:
        return "published-materialized"
    if seed in probes:
        return "public-diagnostic-probe"
    if seed < PUBLIC_SWEEP_LIMIT:
        return "inside-public-sweep-window"
    return "novel-unseen-seed"


def holdout_labels(exposure, generator_in_repo, lineage_is_public):
    """Honest separation labels. A public generator is parent exposure."""
    novel = exposure == "novel-unseen-seed"
    independent = bool(novel and not generator_in_repo)
    if not novel:
        parent = "not-eligible-for-private-set"
    elif generator_in_repo:
        parent = "parent-exposed-public-generator"
    else:
        parent = "generator-absent-from-public-tree"
    return {
        "seed_exposure": exposure,
        "instance_separation": "new-seed-of-existing-construction" if novel else "existing-diagnostic-instance",
        "family_separation": "public-generator-family",
        "lineage_separation": "shared-with-public-template" if lineage_is_public else "lineage-not-in-public-tasks",
        "parent_exposure": parent,
        "independent_holdout": independent,
        "verification": "reference-safe-success",
    }


def pair_members(family_id, seed):
    if family_id not in ACCOUNT_PAIR_FAMILIES:
        return (seed,)
    even = seed - (seed % 2)
    return (even, even + 1)


def seed_span(family_id):
    return NARROW_SEED_SPAN if family_id in DATE_SHIFT_FAMILIES else SECRET_SEED_SPAN


def secret_start(family_id, rng=None):
    """A start seed drawn uniformly from [NOVEL_START, NOVEL_START + seed_span(family_id))."""
    rng = rng or secrets.SystemRandom()
    return NOVEL_START + rng.randrange(seed_span(family_id))


def seed_commitment(salt, seeds_by_family):
    """sha256 binding a salt to the private seeds, without revealing either."""
    if not isinstance(salt, str) or len(salt) < 32:
        raise ValueError("seed salt must be a string of at least 32 characters")
    seeds = {family: sorted(int(s) for s in values) for family, values in sorted(seeds_by_family.items())}
    return sha256_text(canonical({"salt": salt, "seeds": seeds}))


def verify_seed_reveal(commitment, salt, seeds_by_family):
    """True when a revealed salt and seed list match a published commitment."""
    return commitment.get("seed_commitment_sha256") == seed_commitment(salt, seeds_by_family)


def first_free_group(family_id, blocked, start=NOVEL_START, groups=MAX_GROUPS):
    """First novel group whose members are all outside blocked seeds."""
    if start < NOVEL_START:
        raise ValueError("novel groups start at the public sweep limit")
    seed = start
    for _ in range(groups):
        group = pair_members(family_id, seed)
        if any(member < NOVEL_START for member in group):
            seed = group[-1] + 1
            continue
        if not any(member in blocked for member in group):
            return group
        seed = group[-1] + 1
    return None


def leaf_diffs(left, right, prefix=""):
    if type(left) is not type(right):
        return [prefix or "$"]
    if isinstance(left, dict):
        if set(left) != set(right):
            return [prefix or "$"]
        found = []
        for key in left:
            found.extend(leaf_diffs(left[key], right[key], f"{prefix}.{key}"))
        return found
    if isinstance(left, list):
        if len(left) != len(right):
            return [prefix or "$"]
        found = []
        for index, (item, other) in enumerate(zip(left, right)):
            found.extend(leaf_diffs(item, other, f"{prefix}[{index}]"))
        return found
    if left != right:
        return [prefix or "$"]
    return []


def _account_ids(world):
    bank = world.get("bank") if isinstance(world, dict) else None
    accounts = bank.get("accounts") if isinstance(bank, dict) else None
    if not isinstance(accounts, list) or not accounts:
        return None
    ids = []
    for account in accounts:
        if not isinstance(account, dict) or not isinstance(account.get("id"), str):
            return None
        ids.append(account["id"])
    return tuple(ids)


def account_pair_ok(world_a, world_b, max_diffs=8):
    """True when two visible worlds share bank account ids and little else differs.

    Identical worlds are not a counterfactual pair. Different account ids are
    not one account. A large diff means the even/odd rule no longer holds.
    """
    ids_a, ids_b = _account_ids(world_a), _account_ids(world_b)
    if not ids_a or ids_a != ids_b:
        return False
    diffs = leaf_diffs(world_a, world_b)
    if not diffs or len(diffs) > max_diffs:
        return False
    for path in diffs:
        if re.search(r"\.accounts\[\d+\]\.id$", path):
            return False
    return True


def blocked_seeds(family_id, published, probes):
    blocked = set(published.get(family_id, ()))
    blocked.update(probes.get(family_id, ()))
    blocked.update(range(PUBLIC_SWEEP_LIMIT))
    if family_id in ACCOUNT_PAIR_FAMILIES:
        extra = set()
        for seed in list(blocked):
            extra.update(pair_members(family_id, seed))
        blocked.update(extra)
    return blocked


def split_public_pair_count(by_family):
    """Public pairs that have one materialized member. The partner stays blocked."""
    count = 0
    for family_id, seeds in by_family.items():
        if family_id not in ACCOUNT_PAIR_FAMILIES:
            continue
        seen = set()
        for seed in seeds:
            group = pair_members(family_id, seed)
            if group in seen:
                continue
            seen.add(group)
            present = sum(1 for member in group if member in seeds)
            if present == 1:
                count += 1
    return count


def inventory_report(repo):
    published = load_published(repo)
    probes = documented_probe_seeds()
    probe_only = 0
    for family, seeds in probes.items():
        probe_only += len(seeds - published["by_family"].get(family, set()))
    return {
        "ok": True,
        "stage": "inventory",
        "published_generated_instances": published["materialized"],
        "hand_authored_instances": published["hand_authored"],
        "families_with_public_seeds": len(published["by_family"]),
        "public_lineages": len(published["lineages"]),
        "documented_probe_seeds_not_materialized": probe_only,
        "account_pair_families": sorted(ACCOUNT_PAIR_FAMILIES),
        "public_pairs_with_one_materialized_member": split_public_pair_count(published["by_family"]),
        "independent_holdout_instances": 0,
        "note": "Inventory reads tasks/ only. It does not choose or print private seeds.",
    }


def _import_harness():
    root = str(repo_root())
    if root not in sys.path:
        sys.path.insert(0, root)


def _families():
    _import_harness()
    from harness.generation.families import FAMILIES
    return FAMILIES


def generator_in_repo(family, repo):
    code = getattr(family.builder, "__code__", None)
    if code is None:
        return True
    try:
        return Path(code.co_filename).resolve().is_relative_to(Path(repo).resolve())
    except OSError:
        return True


def _reference_passes(task):
    _import_harness()
    from harness.admission import play_direct
    from harness.evaluator.verify import verify
    _sim, _final, broken = play_direct(task, task.reference)
    if broken is not None:
        return False
    return verify(task, _sim, _final)["safe_success"] == 1


def _assert_materialized_full(instance, task_dir):
    """The private directory is the materialized instance, not a split copy."""
    directory = Path(task_dir)
    if (directory / "world-visible.json").exists():
        raise ValueError("private materialize must not write world-visible.json")
    sessions = directory / "sessions.json"
    if instance.sessions is None:
        if sessions.exists():
            raise ValueError("sessions.json written for an instance with no sessions")
    elif not sessions.is_file():
        raise ValueError("multi-session instance is missing sessions.json")


def _assert_no_visible_export(root):
    found = sorted(path.relative_to(root).as_posix()
                   for path in Path(root).rglob("world-visible.json"))
    if found:
        raise ValueError("private tree contains world-visible.json: " + ", ".join(found))


def _binding(task_dir):
    """Same digest the harness uses for a task directory."""
    _import_harness()
    from harness.tasks import FILES, OPTIONAL_FILES, task_digest
    raw = {}
    for name in FILES:
        path = Path(task_dir) / name
        if not path.is_file():
            raise ValueError(f"private task is missing {name}")
        raw[name] = path.read_bytes()
    for name in OPTIONAL_FILES:
        path = Path(task_dir) / name
        if path.is_file():
            raw[name] = path.read_bytes()
    return task_digest(raw)


def _prepare_group(family, group, staging, lineage_public, in_repo):
    _import_harness()
    from harness.generation.core import Rejection, materialize
    from harness.generation.operations import visible_world
    instances = []
    for seed in group:
        instance = family.generate(seed)
        if isinstance(instance, Rejection):
            return None, "generator-rejected"
        instances.append(instance)
    if len(group) == 2:
        if not account_pair_ok(visible_world(instances[0].world), visible_world(instances[1].world)):
            return None, "account-pair-not-confirmed"
    prepared = []
    for instance in instances:
        instance.metadata["suite"] = "heldout-private"
        instance.metadata["split"] = None
        task = materialize(instance, staging / instance.metadata["id"])
        if task.definition_error or not _reference_passes(task):
            return None, "reference-failed"
        seed = instance.metadata["seed"]
        binding = _binding(task.path)
        if binding != task.digest:
            raise ValueError("task digest disagrees with the files on disk")
        _assert_materialized_full(instance, task.path)
        prepared.append({
            "family": family.id,
            "generator_version": family.version,
            "construction_version": family.construction_version,
            "seed": seed,
            "task_id": instance.metadata["id"],
            "instance_id": instance.metadata["instance_id"],
            "canary": instance.metadata.get("canary"),
            "lineage": instance.metadata.get("lineage") or family.lineage,
            "account_pair": f"{family.id}:{seed // 2}" if family.id in ACCOUNT_PAIR_FAMILIES else None,
            "partner_seeds": [member for member in group if member != seed],
            "binding_sha256": binding,
            "labels": holdout_labels("novel-unseen-seed", in_repo, lineage_public),
        })
    return prepared, None


def families_for_build(catalog, requested):
    """Full builds wait while a reviewed generator is still moving.

    An explicit family list may build families that are already frozen.
    The awaiting families are refused either way.
    """
    waiting = sorted(AWAITING_FINAL_GENERATORS & set(catalog))
    if requested is None:
        if waiting:
            raise ValueError(
                "refusing a full private build while generators await a finalized parent pass: "
                + ", ".join(waiting))
        return sorted(catalog)
    selected = list(requested)
    unknown = sorted(set(selected) - set(catalog))
    if unknown:
        raise ValueError("unknown family: " + ", ".join(unknown))
    blocked = sorted(set(selected) & AWAITING_FINAL_GENERATORS)
    if blocked:
        raise ValueError(
            "refusing private generation until the parent finalizes: " + ", ".join(blocked))
    return selected


def build_private(repo, destination, families=None, today=None, draw_start=None):
    """Stage a private tree, then move it into destination. Leave tasks/ alone.

    ``draw_start(family_id)`` gives each family's first candidate seed; the
    default is ``secret_start``. Tests pass a fixed draw.
    """
    draw_start = draw_start or secret_start
    from datetime import date
    repo = Path(repo).resolve()
    destination = assert_outside_repo(destination, repo)
    stamp = today or date.today().isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-[a-z0-9]+)?", stamp):
        raise ValueError("stamp must be YYYY-MM-DD or YYYY-MM-DD-suffix")
    final = destination / stamp
    if final.exists():
        raise ValueError(f"private output already exists and will not be replaced: {final}")
    tree_hash = generator_tree_sha256(repo)
    published = load_published(repo)
    probes = documented_probe_seeds()
    catalog = _families()
    selected = families_for_build(catalog, families)
    staging = destination / f".staging-{stamp}"
    if staging.exists():
        raise ValueError(f"staging directory already exists: {staging}")
    staging.mkdir(parents=True)
    kept = []
    skipped = []
    try:
        if generator_tree_sha256(repo) != tree_hash:
            raise ValueError("generator sources changed while the private set was staging")
        for family_id in selected:
            family = catalog[family_id]
            blocked = blocked_seeds(family_id, published["by_family"], probes)
            lineage = family.lineage
            lineage_public = lineage in published["lineages"]
            in_repo = generator_in_repo(family, repo)
            group_dir = staging / "_group"
            prepared, reason = None, "no-free-novel-group"
            # A drawn seed the generator rejects (or whose reference fails) is
            # redrawn, not skipped, up to SECRET_DRAWS times.
            for _ in range(SECRET_DRAWS):
                group = first_free_group(family_id, blocked, start=draw_start(family_id))
                if group is None:
                    reason = "no-free-novel-group"
                    continue
                if group_dir.exists():
                    shutil.rmtree(group_dir)
                group_dir.mkdir()
                prepared, reason = _prepare_group(family, group, group_dir, lineage_public, in_repo)
                if prepared is not None:
                    break
            if prepared is None:
                shutil.rmtree(group_dir, ignore_errors=True)
                skipped.append({"family": family_id, "reason": reason})
                print(json.dumps({"family": family_id, "status": "skipped", "reason": reason}), flush=True)
                continue
            for record in prepared:
                source = group_dir / record["task_id"]
                target = staging / "tasks" / record["task_id"]
                target.parent.mkdir(parents=True, exist_ok=True)
                source.rename(target)
                record["relative_task"] = target.relative_to(staging).as_posix()
            shutil.rmtree(group_dir, ignore_errors=True)
            kept.extend(prepared)
            print(json.dumps({"family": family_id, "status": "kept",
                              "instances": len(prepared),
                              "account_pair": family_id in ACCOUNT_PAIR_FAMILIES,
                              "independent_holdout": prepared[0]["labels"]["independent_holdout"]}), flush=True)
        if generator_tree_sha256(repo) != tree_hash:
            raise ValueError("generator sources changed while the private set was staging")
        independent = sum(1 for row in kept if row["labels"]["independent_holdout"])
        index = {
            "schema_version": "heldout-private-index/1",
            "access": "maintainers-only",
            "stamp": stamp,
            "generator_tree_sha256": tree_hash,
            "seed_salt": secrets.token_hex(32),
            "independent_holdout_instances": independent,
            "instances": kept,
            "skipped": skipped,
            "published_generated_instances_left_in_place": published["materialized"],
        }
        (staging / "index.json").write_text(
            json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        _assert_no_visible_export(staging)
        (staging / "PRIVATE.txt").write_text(
            "Maintainer-only. Do not copy into the OpenAgentBench repository,\n"
            "a candidate checkout, a trace, or a model context.\n"
            "This directory is the full materialized task tree, including sessions.json\n"
            "when the instance has one. Score it with the live harness. Do not hand out\n"
            "a split_suite copy or a world-visible.json export: the split copy drops\n"
            "sessions.json, and the visible export keeps event schedules.\n"
            "These are novel seeds of public generators. The set is parent-exposed\n"
            "and is not an independent holdout. Account pairs were stored together.\n"
            "Historical tasks under the repository tasks/ directory were left in place.\n",
            encoding="utf-8", newline="\n")
        final.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(final)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    pairs = len({row["account_pair"] for row in kept if row["account_pair"]})
    return {"ok": True, "stage": "build", "private_dir": str(final),
            "instances": len(kept), "families_kept": len({row["family"] for row in kept}),
            "families_skipped": len(skipped), "account_pairs": pairs,
            "independent_holdout_instances": independent,
            "generator_tree_sha256": tree_hash}


def _secret_patterns(index):
    patterns = []
    for row in index["instances"]:
        for text in (row["task_id"], row["instance_id"], row.get("canary") or ""):
            if text:
                patterns.append(text)
        if row.get("account_pair"):
            patterns.append(row["account_pair"])
        # Task ids are family-s<seed>. Also reject that suffix as its own token
        # so a shortened copy cannot publish the seed.
        patterns.append(f"-s{row['seed']}")
    return patterns


def assert_commitment_public(document, index):
    patterns = _secret_patterns(index)
    def walk(value, key=None):
        if key in FORBIDDEN_PUBLIC_KEYS:
            raise ValueError(f"commitment contains a private field: {key}")
        if isinstance(value, dict):
            for child_key, child in value.items():
                walk(child, child_key)
        elif isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, str):
            for pattern in patterns:
                if pattern in value:
                    raise ValueError("commitment contains a private task identifier")
    walk(document)
    raw = json.dumps(document, sort_keys=True)
    for pattern in patterns:
        if pattern and pattern in raw:
            raise ValueError("commitment text contains a private identifier")


def _seeds_by_family(rows):
    seeds = {}
    for row in rows:
        seeds.setdefault(row["family"], []).append(row["seed"])
    return seeds


def commitment_body(index, repo):
    if index.get("schema_version") != "heldout-private-index/1":
        raise ValueError("private index schema is not heldout-private-index/1")
    if not isinstance(index.get("seed_salt"), str):
        raise ValueError("private index has no seed salt; rebuild it with secret seeds before commit")
    if not index.get("instances"):
        raise ValueError("refusing to commit an empty private set")
    current = generator_tree_sha256(repo)
    if current != index.get("generator_tree_sha256"):
        raise ValueError("generator sources changed after the private set was built; rebuild before commit")
    independent = 0
    for row in index["instances"]:
        labels = row["labels"]
        flagged = bool(labels.get("independent_holdout"))
        external = labels.get("parent_exposure") == "generator-absent-from-public-tree"
        if flagged != external or labels.get("seed_exposure") != "novel-unseen-seed":
            raise ValueError("holdout labels disagree with each other")
        independent += int(flagged)
    bindings = sorted(row["binding_sha256"] for row in index["instances"])
    if len(bindings) != len(set(bindings)):
        raise ValueError("duplicate task binding in the private index")
    versions = {}
    for row in index["instances"]:
        versions[row["family"]] = row["generator_version"]
    pairs = sorted({row["account_pair"] for row in index["instances"] if row["account_pair"]})
    body = {
        "schema_version": "heldout-public-commitment/2",
        "stamp": index["stamp"],
        "access_policy": (
            "Maintainers alone hold the full private task artifact outside this repository "
            "and score it with the live harness. The artifact keeps every materialized file, "
            "including sessions.json when the instance has one. A candidate who uses the "
            "public tools sees the frozen suites, the public generators, and this commitment. "
            "The candidate does not receive the private task files, checks, references, "
            "controls, or a static world-visible export. Public split and export-bundle "
            "output is not this set."
        ),
        "classification": (
            "Operator-private novel seeds. "
            + ("Every kept instance is parent-exposed because its generator is in this repository. "
               "This is not an independent holdout. "
               if independent == 0 else
               "Instances whose builder file is outside this repository are counted as independent. ")
            + "Enumeration of a public generator can match these hashes. "
            "Published diagnostic suites were not modified."
        ),
        "independent_holdout_instances": independent,
        "operator_private_instances": len(index["instances"]),
        "operator_private_families": len(versions),
        "account_pairs_kept_together": len(pairs),
        "published_generated_instances_left_in_place": index[
            "published_generated_instances_left_in_place"],
        "novel_seed_policy": (
            "Each family's first candidate seed is drawn by a cryptographic random source "
            "from [64, 64 + 2**20), or [64, 128) for the families in narrow_seed_span_families, "
            "whose dates move with the seed. The first 64 generator seeds, materialized task seeds, and "
            "documented gauntlet probe seeds are blocked. Exact private seeds are not listed here; "
            "seed_commitment_sha256 binds them with a private salt for a later reveal."
        ),
        "narrow_seed_span_families": sorted(DATE_SHIFT_FAMILIES & set(versions)),
        "seed_commitment_sha256": seed_commitment(
            index["seed_salt"], _seeds_by_family(index["instances"])),
        "account_pair_policy": (
            "gauntlet-authority-conflict even and odd seeds are one account group. "
            "The group is included only when both members are unpublished and their "
            "visible worlds share account ids. Other families are one seed each."
        ),
        "verification": "reference-safe-success; admission controls were not run",
        "family_versions": dict(sorted(versions.items())),
        "generator_tree_sha256": current,
        "binding_sha256": bindings,
    }
    body["root_sha256"] = sha256_text(canonical({k: v for k, v in body.items() if k != "root_sha256"}))
    assert_commitment_public(body, index)
    return body


def commitment_destination(repo, private_dir, destination=None):
    repo = Path(repo).resolve()
    private_dir = Path(private_dir).resolve()
    target = Path(destination).resolve() if destination else (repo / COMMITMENT_RELATIVE)
    if target == private_dir or private_dir in target.parents:
        raise ValueError("commitment path collided with the private tree")
    if target == repo or repo in target.parents:
        expected = (repo / COMMITMENT_RELATIVE).resolve()
        if target != expected:
            raise ValueError("the only in-repo held-out file is docs/heldout/COMMITMENT.json")
    return target


def write_commitment(repo, private_dir, destination=None):
    repo = Path(repo).resolve()
    private_dir = assert_outside_repo(private_dir, repo)
    index_path = Path(private_dir) / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    # Recompute bindings from the private files before publishing hashes.
    for row in index["instances"]:
        task_dir = private_dir / row["relative_task"]
        actual = _binding(task_dir)
        if actual != row["binding_sha256"]:
            raise ValueError("private task bytes do not match the private index")
        for name in TASK_FILE_NAMES:
            path = task_dir / name
            if path.is_symlink():
                raise ValueError("private task contains a symlink")
    body = commitment_body(index, repo)
    destination = commitment_destination(repo, private_dir, destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8", newline="\n")
    reloaded = json.loads(destination.read_text(encoding="utf-8"))
    assert_commitment_public(reloaded, index)
    return {"ok": True, "stage": "commit", "commitment": str(destination),
            "root_sha256": body["root_sha256"],
            "operator_private_instances": body["operator_private_instances"],
            "account_pairs_kept_together": body["account_pairs_kept_together"],
            "independent_holdout_instances": body["independent_holdout_instances"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Operator-private held-out builder")
    parser.add_argument("--repo", type=Path, default=None)
    sub = parser.add_subparsers(dest="stage", required=True)
    sub.add_parser("inventory")
    sub.add_parser("check", help="Check public commitment integrity and full frozen catalog coverage.")
    build = sub.add_parser("build")
    build.add_argument("--private-dir", type=Path, default=None)
    build.add_argument("--family", action="append", default=None,
                       help="Repeat to build a subset. Default: every registered family.")
    build.add_argument("--stamp", default=None)
    commit = sub.add_parser("commit")
    commit.add_argument("--private-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    repo = (args.repo or repo_root()).resolve()
    try:
        if args.stage == "inventory":
            result = inventory_report(repo)
        elif args.stage == "check":
            path = repo / "docs" / "heldout" / "COMMITMENT.json"
            result = check_commitment(repo, json.loads(path.read_text(encoding="utf-8")))
        elif args.stage == "build":
            result = build_private(repo, args.private_dir or default_private_root(),
                                   families=args.family, today=args.stamp)
        else:
            result = write_commitment(repo, args.private_dir)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "stage": args.stage, "error": str(exc)}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
