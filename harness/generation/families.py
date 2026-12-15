"""Catalog of executable synthetic scenario families."""
from harness.generation import (
    contract_revisions, families_gauntlet, families_mesa, families_sovereign, families_tiered, families_v6, families_v7,
    families_pivot, families_v8, reeval_revisions,
)
from harness.generation.families_v2 import (
    _metadata as _metadata, canary_for as canary_for, completion as completion, count as count,
    plan as plan, record as record, rule as rule, step as step,
)

FAMILIES = {}
for module in (families_v6, families_v7, families_v8, families_mesa, families_gauntlet, families_tiered,
               families_sovereign, families_pivot):
    module.register(FAMILIES)

CATALOGS = {"v6": families_v6.V6_IDS, "v7": families_v7.V7_IDS, "v8": families_v8.V8_IDS,
            "mesa": families_mesa.MESA_IDS, "gauntlet": families_gauntlet.GAUNTLET_IDS,
            "crucible": families_tiered.CRUCIBLE_IDS, "abyss": families_tiered.ABYSS_IDS,
            "sovereign": families_sovereign.SOVEREIGN_IDS, "pivot": tuple(families_pivot.DOMAINS)}
contract_revisions.apply(FAMILIES)
reeval_revisions.apply(FAMILIES)
