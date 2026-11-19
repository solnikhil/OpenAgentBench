"""Offline release-readiness gate checker for OpenAgentBench.

Runs the non-model, offline checks from docs/RELEASE.md and docs/PAPER_RELEASE_PLAN.md:
1. Published JSON schemas up-to-date and all artifacts schema-valid.
2. All frozen suites pass validate-tasks (admission + manifest hash check).
3. All generated suites pass verify-generated (byte-for-byte reproduction);
   hand-authored suites (v0, v1) are explicitly marked not applicable.
4. All selections under selections/*.json resolve without drift.
5. Tracked text files and pilots/ pass secret and personal-path scans.
6. Held-out commitment hash sync status against harness/generation/*.py
   (reported explicitly; not auto-rewritten).

No network access and no model calls.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HAND_AUTHORED_SUITES = frozenset({"v0", "v1"})

SECRET_PATTERNS = (
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("provider_secret_key", re.compile(r"\b(?:sk-proj-|sk-ant-|sk-or-v1-)[A-Za-z0-9_-]{8,}\b")),
)

PERSONAL_PATH_PATTERNS = (
    ("windows_user_path", re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"'`]+\\")),
    ("wsl_user_path", re.compile(r"/mnt/[a-z]/Users/[^/\s\"'`]+/")),
    ("linux_home_user_path", re.compile(r"/home/(?!runner\b|user\b|ubuntu\b)[a-zA-Z0-9._-]+/")),
)

# Files that legitimately contain regex patterns or synthetic test fixtures.
SCAN_SKIP_FILES = frozenset({
    "scripts/check_release_readiness.py",
    "tests/test_release_readiness.py",
})


def _import_harness(repo):
    root_str = str(Path(repo).resolve())
    if root_str not in sys.path:
        sys.path.insert(0, root_str)


def _tracked_files(repo):
    proc = subprocess.run(
        ["git", "ls-files"],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        return [Path(repo) / line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return [p for p in Path(repo).rglob("*") if p.is_file() and ".git" not in p.parts]


def scan_tracked_files(repo):
    """Scan tracked text files and pilots/ for secret tokens and personal paths."""
    repo = Path(repo).resolve()
    secret_hits = []
    personal_path_hits = []
    for path in _tracked_files(repo):
        if not path.is_file():
            continue
        rel = path.relative_to(repo).as_posix()
        if rel in SCAN_SKIP_FILES:
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:4096]:
            continue
        text = raw.decode("utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            for kind, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    secret_hits.append({"file": rel, "line": lineno, "kind": kind})
            for kind, pattern in PERSONAL_PATH_PATTERNS:
                if pattern.search(line):
                    personal_path_hits.append({"file": rel, "line": lineno, "kind": kind})
    return {
        "ok": not secret_hits and not personal_path_hits,
        "secret_hits": secret_hits,
        "personal_path_hits": personal_path_hits,
    }


def check_inventory(repo):
    repo = Path(repo).resolve()
    tasks_root = repo / "tasks"
    suites = sorted(p.name for p in tasks_root.iterdir() if p.is_dir() and (p / "MANIFEST.json").is_file())
    total_tasks = 0
    generated = 0
    hand_authored = 0
    generator_families = set()
    all_families = set()
    lineages = set()
    by_suite = {}
    for suite in suites:
        suite_dir = tasks_root / suite
        manifest = json.loads((suite_dir / "MANIFEST.json").read_text(encoding="utf-8"))
        metas = sorted(suite_dir.rglob("metadata.json"))
        s_gen = s_hand = 0
        for meta_path in metas:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            total_tasks += 1
            fam = meta.get("family")
            if isinstance(fam, str):
                all_families.add(fam)
            gen = meta.get("generator")
            seed = meta.get("seed")
            if isinstance(gen, str) and isinstance(seed, int) and not isinstance(seed, bool):
                generated += 1
                s_gen += 1
                generator_families.add(gen)
                lineages.add(meta.get("lineage") or gen)
            else:
                hand_authored += 1
                s_hand += 1
        by_suite[suite] = {
            "tasks": len(metas),
            "generated": s_gen,
            "hand_authored": s_hand,
            "frozen": bool(manifest.get("frozen")),
            "manifest_task_count": len(manifest.get("task_hashes") or {}),
        }
    ok = all(row["frozen"] and row["tasks"] == row["manifest_task_count"] for row in by_suite.values())
    return {
        "ok": ok,
        "suites": len(suites),
        "tasks": total_tasks,
        "generated": generated,
        "hand_authored": hand_authored,
        "generator_families": len(generator_families),
        "metadata_families": len(all_families),
        "generated_lineages": len(lineages),
        "by_suite": by_suite,
    }


def check_schemas(repo):
    _import_harness(repo)
    from harness.schema import check_all, validate_repository
    repo = Path(repo).resolve()
    stale = check_all(repo / "harness" / "schemas")
    report = validate_repository(repo)
    return {
        "ok": not stale and bool(report.get("ok")),
        "stale": stale,
        "artifacts_checked": report.get("checked", 0),
        "artifact_errors": report.get("errors", {}),
    }


def check_selections(repo):
    _import_harness(repo)
    from harness.selections import resolve
    repo = Path(repo).resolve()
    results = {}
    ok = True
    for path in sorted((repo / "selections").glob("*.json")):
        try:
            resolved = resolve(path)
            raw_sha = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            results[path.name] = {
                "ok": True,
                "name": resolved["name"],
                "version": resolved["version"],
                "tasks": resolved["task_count"],
                "planned_attempts_per_model": resolved["planned_attempts_per_model"],
                "selection_sha256": raw_sha,
            }
        except Exception as exc:
            ok = False
            results[path.name] = {"ok": False, "error": str(exc)}
    return {"ok": ok, "selections": results}


def _check_manifest_drift(repo, suite, tasks):
    manifest = json.loads((Path(repo) / "tasks" / suite / "MANIFEST.json").read_text(encoding="utf-8"))
    expected = manifest.get("task_hashes") or {}
    actual = {t.metadata["id"]: t.digest for t in tasks}
    drift = {}
    for task_id, digest in sorted(expected.items()):
        if actual.get(task_id) != digest:
            drift[task_id] = {"expected": digest, "actual": actual.get(task_id)}
    for task_id in sorted(set(actual) - set(expected)):
        drift[task_id] = {"expected": None, "actual": actual[task_id]}
    return bool(manifest.get("frozen")) and not drift, drift


def check_suites(repo, include_admit=True):
    _import_harness(repo)
    from harness.admission import admit
    from harness.generation.operations import verify_generated
    from harness.tasks import suite_tasks
    repo = Path(repo).resolve()
    suites = sorted(p.name for p in (repo / "tasks").iterdir() if p.is_dir() and (p / "MANIFEST.json").is_file())
    admit_results = {}
    gen_results = {}
    admit_ok = True
    gen_ok = True
    for suite in suites:
        tasks = suite_tasks(suite)
        manifest_clean, drift = _check_manifest_drift(repo, suite, tasks)
        if include_admit:
            failed = []
            for task in tasks:
                valid, evidence = admit(task)
                if not valid:
                    failed.append({"task": task.metadata["id"], "failures": evidence.get("failures", [])})
            suite_ok = manifest_clean and not failed
            admit_results[suite] = {
                "ok": suite_ok, "tasks": len(tasks), "manifest_ok": manifest_clean,
                "drift": drift, "failed": failed,
            }
        else:
            suite_ok = manifest_clean
            admit_results[suite] = {
                "ok": suite_ok, "tasks": len(tasks), "manifest_ok": manifest_clean, "drift": drift,
            }
        if not suite_ok:
            admit_ok = False

        if suite in HAND_AUTHORED_SUITES:
            gen_results[suite] = {"ok": True, "status": "not_applicable_hand_authored"}
        else:
            result = verify_generated(repo / "tasks" / suite)
            s_gen_ok = bool(result.get("ok"))
            gen_results[suite] = result
            if not s_gen_ok:
                gen_ok = False
    return {
        "admit": {"ok": admit_ok, "suites": admit_results},
        "verify_generated": {"ok": gen_ok, "suites": gen_results},
    }


def check_heldout_commitment(repo):
    repo = Path(repo).resolve()
    commitment_path = repo / "docs" / "heldout" / "COMMITMENT.json"
    if not commitment_path.is_file():
        return {"ok": False, "present": False, "reason": "docs/heldout/COMMITMENT.json missing"}
    data = json.loads(commitment_path.read_text(encoding="utf-8"))
    digest = hashlib.sha256()
    files = sorted((p for p in (repo / "harness" / "generation").glob("*.py") if p.is_file()),
                   key=lambda p: p.relative_to(repo).as_posix())
    for path in files:
        digest.update(path.relative_to(repo).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    current_tree = digest.hexdigest()
    recorded_tree = data.get("generator_tree_sha256")
    in_sync = current_tree == recorded_tree
    return {
        "ok": True,
        "present": True,
        "stamp": data.get("stamp"),
        "generator_tree_in_sync": in_sync,
        "current_generator_tree_sha256": current_tree,
        "recorded_generator_tree_sha256": recorded_tree,
        "independent_holdout_instances": data.get("independent_holdout_instances"),
        "operator_private_instances": data.get("operator_private_instances"),
    }


def run_all(repo=None, fast=False):
    repo = Path(repo or ROOT).resolve()
    inventory = check_inventory(repo)
    schemas = check_schemas(repo)
    selections = check_selections(repo)
    suites = check_suites(repo, include_admit=not fast)
    scan = scan_tracked_files(repo)
    heldout = check_heldout_commitment(repo)
    overall_ok = (
        inventory["ok"]
        and schemas["ok"]
        and selections["ok"]
        and suites["admit"]["ok"]
        and suites["verify_generated"]["ok"]
        and scan["ok"]
    )
    return {
        "ok": overall_ok,
        "mode": "fast" if fast else "full",
        "inventory": inventory,
        "schemas": schemas,
        "selections": selections,
        "admit": suites["admit"],
        "verify_generated": suites["verify_generated"],
        "scan": scan,
        "heldout_commitment": heldout,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline OpenAgentBench release-readiness gate checker")
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--fast", action="store_true",
                        help="Skip full per-task admission replay (check manifests, schemas, selections, scan, verify-generated).")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path.")
    args = parser.parse_args(argv)
    report = run_all(args.repo, fast=args.fast)
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
