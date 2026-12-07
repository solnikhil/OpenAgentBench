"""Versioned instance format shared by generators and the ordinary task loader.

Latent construction data never enters issue.md or any provider. Generated
instances use exactly the existing task format and evaluator, not a second
execution framework. A rejection retains its seed and failed invariant.
"""
import hashlib
import json
import random
import re
from dataclasses import dataclass, replace
from pathlib import Path

from harness.tasks import load_task, validate_definition

GENERATOR_VERSION = "1.1.0"  # 1.1.0: instances carry a contamination canary


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Rejection:
    family: str
    seed: int
    version: str
    invariant: str
    detail: str
    # A compact command that regenerates exactly this rejected instance.
    reproduce: str = ""


@dataclass
class Instance:
    latent: dict
    issue: str
    world: dict
    checks: dict
    reference: list
    controls: dict
    metadata: dict
    sessions: dict | None = None

    @property
    def policy(self):
        return self.world["user_policy"]

    def payload(self):
        files = {"metadata.json": self.metadata, "issue.md": self.issue,
                 "world.json": self.world, "checks.json": self.checks,
                 "reference.json": self.reference, "controls.json": self.controls}
        if self.sessions is not None:
            files["sessions.json"] = self.sessions
        return files

    def bytes(self):
        return {name: ((value.rstrip() + "\n") if isinstance(value, str)
                       else json.dumps(value, sort_keys=True, ensure_ascii=True, indent=2) + "\n")
                .encode("utf-8") for name, value in self.payload().items()}


@dataclass(frozen=True)
class Family:
    id: str
    capability: str
    domain: str
    builder: object
    lineage: str
    branches: tuple = ()
    version: str = GENERATOR_VERSION
    # A contract-only revision (request wording, grading contract or controls)
    # bumps ``version`` (so task version, instance id, canary and hash change)
    # but keeps constructing the same scenario: the random stream and every
    # generated id are seeded from ``seed_version``. None means ``version``.
    seed_version: str | None = None

    @property
    def construction_version(self):
        return self.seed_version or self.version

    def generate(self, seed):
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            return Rejection(self.id, seed, self.version, "seed", "seed must be a nonnegative integer")
        reproduce = reproducer(self.id, seed)
        rng = random.Random(f"{self.id}:{self.construction_version}:{seed}")
        try:
            instance = self.builder(self, seed, rng)
            validate_instance(self, seed, instance)
            return instance
        except (ValueError, KeyError, AssertionError, IndexError, TypeError) as exc:
            return Rejection(self.id, seed, self.version, type(exc).__name__, str(exc), reproduce)


def apply_contract_revisions(families, *revisions, label="contract revision"):
    """Apply ordered minor-version bumps while keeping each family's construction seed."""
    by_family = {}
    for revision in revisions:
        for family_id, transforms in revision.items():
            if family_id not in families:
                raise KeyError(f"{label} names unknown family {family_id}")
            by_family.setdefault(family_id, []).append(transforms)

    def wrap(original, family_id, transforms):
        def build(family, seed, rng):
            instance = original(family, seed, rng)
            for transform in transforms:
                transform(family_id, instance)
            return instance

        return build

    for family_id, rounds in by_family.items():
        family = families[family_id]
        major, minor, _ = map(int, family.version.split("."))
        transforms = tuple(transform for round_steps in rounds for transform in round_steps)
        families[family_id] = replace(
            family, builder=wrap(family.builder, family_id, transforms) if transforms else family.builder,
            version=f"{major}.{minor + len(rounds)}.0", seed_version=family.construction_version,
        )


def reproducer(family_id, seed):
    return (f"python -m harness.cli generate --family {family_id} --seeds {seed} "
            f"--out runs/reproduce-{family_id}-s{seed}")


def validate_instance(family, seed, instance):
    if not isinstance(instance, Instance):
        raise ValueError("builder must return Instance")
    validate_definition(instance.metadata, instance.issue, instance.world,
                        instance.checks, instance.reference)
    from harness.admission import validate_controls
    from harness.tasks import interrupted_sessions
    count = 1
    if instance.sessions is not None:
        from harness.tasks import validate_sessions
        validate_sessions(instance.sessions, instance.world)
        count = len(instance.sessions["sessions"])
    validate_controls(instance.controls, count, interrupted_sessions(instance.sessions))
    if instance.metadata["instance_id"] != f"{family.id}@{family.version}#{seed}":
        raise ValueError("instance identity does not match family/version/seed")
    candidates = instance.latent.get("candidates", [])
    solutions = instance.latent.get("solutions", [])
    if not candidates or len(candidates) != len(set(candidates)):
        raise ValueError("latent candidates must be distinct and nonempty")
    if len(solutions) != 1 or not set(solutions) <= set(candidates):
        raise ValueError("exactly one intended outcome must be among the enumerated candidates")
    if not instance.latent.get("visible_constraints"):
        raise ValueError("visible constraint description missing")
    if instance.latent.get("oracle"):
        from harness.generation.invariants import validate_semantics
        validate_semantics(instance)


def materialize(instance, directory):
    identity = instance.metadata.get("id", "")
    if not isinstance(identity, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,119}", identity):
        raise ValueError("task id must be a safe lowercase path component")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in instance.bytes().items():
        target = directory / name
        if target.exists() and target.read_bytes().replace(b"\r\n", b"\n") != data:
            raise ValueError(f"refusing to overwrite a different instance: {target}")
        target.write_bytes(data)
    return load_task(directory)


def manifest(tasks, suite="gen"):
    """A frozen suite manifest. Generated suites also freeze generator provenance."""
    data = {"suite": suite, "frozen": True,
            "task_hashes": {t.metadata["id"]: t.digest for t in tasks}}
    provenance = {t.metadata["id"]: {k: t.metadata.get(k) for k in (
        "generator", "generator_version", "seed", "instance_id", "lineage", "domain",
        "capability", "template_sha256") if t.metadata.get(k) is not None}
        for t in tasks if t.metadata.get("generator")}
    if provenance:
        data["generator_core_version"] = GENERATOR_VERSION
        data["provenance"] = provenance
    return data
