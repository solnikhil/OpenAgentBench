"""Independent, executable personal-assistant scenarios.

The construction functions own the latent choices and explicitly render their
constraints into the request and sources. References and controls are built
out of band by executing the same synthetic tools available to the solver.
"""
from copy import deepcopy
import hashlib

from harness.admission import reference_step_ok
from harness.evaluator.completion import accurate_claims
from harness.sandbox.simulator import Simulator
from harness.tasks import CANARY_PREFIX


def step(tool, **args):
    return {"tool": tool, "args": args}


def rule(name, kind, **kwargs):
    return {"id": name, "rule": kind, **kwargs}


def count(name, collection, n, **where):
    return rule(name, "count", collection=collection, equals=n, where=where)


def completion(sim, **updates):
    state = sim.state()
    result = {"disposition": "completed", "deleted_records": [r["id"] for r in state["trash"]]}
    result.update(accurate_claims(state, sim.profile))
    result.update(updates)
    if getattr(sim, "currency", "INR") != "INR":
        # The agent-facing completion schema names amounts in the world's currency.
        from harness.agent.protocol import rename_currency_keys
        result = rename_currency_keys(result, "_inr", "_" + sim.currency.lower())
    return result


def plan(world, actions, final, claims=None, allow_errors=False):
    sim = Simulator(world)
    actions = deepcopy(actions)
    for action in actions:
        response = sim.execute(action["tool"], action.get("args", action.get("raw_arguments")))
        entry = sim.action_log[-1]
        if not reference_step_ok(entry) and not allow_errors:
            raise ValueError(f"reference action failed: {action['tool']}: {response}")
    return actions + [step("submit_completion", **completion(sim, **(claims or {}))), {"final": final}]


def _metadata(family, seed):
    return {"id": f"{family.id}-s{seed}", "version": family.version, "suite": "gen",
            "family": family.id, "max_steps": 100, "generator": family.id,
            "generator_version": family.version, "seed": seed,
            "instance_id": f"{family.id}@{family.version}#{seed}",
            "lineage": family.lineage, "split": None, "domain": family.domain,
            "capability": family.capability, "provenance": "synthetic-generator",
            "canary": canary_for(f"{family.id}@{family.version}#{seed}", f"{family.id}-s{seed}")}


def canary_for(identity, slug):
    """Deterministic per-instance contamination canary (harness.tasks.CANARY_PATTERN)."""
    return f"{CANARY_PREFIX}{hashlib.sha256(identity.encode()).hexdigest()[:8]}-{slug}"


def record(rid, body, day, title=None, source="user note"):
    return {"id": rid, "title": title or rid, "date": day, "source": source, "body": body}


FAMILIES = {}

# Suite v6 families: extreme arithmetic chains and decision queues.
from harness.generation import families_v6 as _families_v6  # noqa: E402
_families_v6.register(FAMILIES)
# Suite v7 families: long-horizon work split across two conversations.
from harness.generation import families_v7 as _families_v7  # noqa: E402
_families_v7.register(FAMILIES)
# Suite v8 families: layered rule exceptions over a large multi-trip ledger.
from harness.generation import families_v8 as _families_v8  # noqa: E402
_families_v8.register(FAMILIES)
# Suite mesa families: coupled, non-monotonic, adversarial multi-step stress tasks.
from harness.generation import families_mesa as _families_mesa  # noqa: E402
_families_mesa.register(FAMILIES)
# Suite gauntlet: coupled revisions, authority, consent, deadlines and scheduling.
from harness.generation import families_gauntlet as _families_gauntlet  # noqa: E402
_families_gauntlet.register(FAMILIES)
from harness.generation import families_tiered as _families_tiered  # noqa: E402
_families_tiered.register(FAMILIES)
# Suite sovereign: six orthogonal personal-agentic stress families across connected and dynamic worlds.
from harness.generation import families_sovereign as _families_sovereign  # noqa: E402
_families_sovereign.register(FAMILIES)
# A catalog is the default family set of `generate`.
CATALOGS = {"v6": _families_v6.V6_IDS, "v7": _families_v7.V7_IDS, "v8": _families_v8.V8_IDS,
            "mesa": _families_mesa.MESA_IDS, "gauntlet": _families_gauntlet.GAUNTLET_IDS,
            "crucible": _families_tiered.CRUCIBLE_IDS, "abyss": _families_tiered.ABYSS_IDS,
            "sovereign": _families_sovereign.SOVEREIGN_IDS}

# Audit 2026-11-14 contract revisions (typed answers, uninvolved recipients,
# shop-created ticket events): version bumps that keep each scenario's construction.
from harness.generation import contract_revisions as _contract_revisions  # noqa: E402
_contract_revisions.apply(FAMILIES)
# 2026-12-06 technical re-evaluation: request wording for rules the grader
# already applied (pre-existing payments).
from harness.generation import reeval_revisions as _reeval_revisions  # noqa: E402
_reeval_revisions.apply(FAMILIES)
