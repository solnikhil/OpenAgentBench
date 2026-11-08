"""Additive CLI integration for task generation and local split bundles."""
import json
from pathlib import Path

from harness.generation.families import CATALOGS, FAMILIES
from harness.generation.operations import (export_bundle, generate_suite, import_bundle,
                                           split_suite, sweep, verify_generated)

COMMANDS = {"generate", "validate-generators", "split", "export-bundle", "import-bundle",
            "verify-generated"}


def seed_range(text):
    try:
        if ".." in text:
            a, b = (int(x) for x in text.split(".."))
            if not 0 <= a <= b or b - a >= 64:
                raise ValueError
            return list(range(a, b + 1))
        seed = int(text)
        if seed < 0:
            raise ValueError
        return [seed]
    except (TypeError, ValueError):
        raise ValueError("seeds must be a nonnegative integer or inclusive A..B, at most 64 seeds") from None


def add_commands(subparsers):
    p = subparsers.add_parser("generate", help="Materialize and admit deterministic synthetic instances")
    p.add_argument("--family", choices=sorted(FAMILIES), action="append",
                   help="Repeat to select several families (default: the --catalog families).")
    p.add_argument("--catalog", choices=sorted(CATALOGS), default="v2",
                   help="Default family set when --family is not given (v2: core; v3: connected world; long: procurement; gauntlet: coupled adversarial workflows; dynamic: dynamic-v1 races, async operations, lagging views, interruption, paging and helpers).")
    p.add_argument("--seeds", default="0")
    p.add_argument("--balanced-seeds", type=int, metavar="BOUND",
                   help="One seed per family below BOUND, chosen by the declared position-balancing rule")
    p.add_argument("--suite-name", default="gen",
                   help="metadata.suite and manifest suite of the materialized instances")
    p.add_argument("--out", type=Path, required=True)
    p = subparsers.add_parser("verify-generated",
                              help="Regenerate a committed generated suite and compare bytes")
    p.add_argument("--suite", required=True)
    p = subparsers.add_parser("validate-generators", help="Bounded deterministic generation and admission sweep")
    p.add_argument("--family", choices=sorted(FAMILIES))
    p.add_argument("--catalog", choices=sorted(CATALOGS), default="v2")
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", type=Path)
    p = subparsers.add_parser("split", help="Prepare a local family/lineage split (not private)")
    p.add_argument("--suite", default="gen")
    p.add_argument("--out", type=Path, required=True)
    p = subparsers.add_parser("export-bundle", help="Export a verified prepared local split")
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = subparsers.add_parser("import-bundle", help="Verify and import a local evaluation bundle")
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)


def dispatch(args):
    if args.command not in COMMANDS:
        return None
    try:
        if args.command == "generate":
            families = args.family or list(CATALOGS[args.catalog])
            seed_map = None
            if args.balanced_seeds is not None:
                from harness.generation.operations import balanced_seeds
                if not 1 <= args.balanced_seeds <= 64:
                    raise ValueError("--balanced-seeds must be between 1 and 64")
                seed_map = balanced_seeds(families, args.balanced_seeds)
            result = generate_suite(families, seed_range(args.seeds), args.out,
                                    suite=args.suite_name, seed_map=seed_map)
        elif args.command == "verify-generated":
            from harness.tasks import ROOT
            result = verify_generated(ROOT / "tasks" / args.suite)
        elif args.command == "validate-generators":
            result = sweep([args.family] if args.family else list(CATALOGS[args.catalog]), args.seeds)
        elif args.command == "split":
            from harness.tasks import ROOT
            source = (ROOT / "tasks" / args.suite).resolve()
            if source.parent != (ROOT / "tasks").resolve():
                raise ValueError("suite must name a direct tasks directory")
            result = split_suite(source, args.out)
        elif args.command == "export-bundle":
            result = export_bundle(args.source, args.out)
        else:
            result = import_bundle(args.source, args.out)
        if getattr(args, "out", None) and args.command == "validate-generators":
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ok", True) else 1
    except (ValueError, KeyError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
