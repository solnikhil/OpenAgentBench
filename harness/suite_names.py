"""Public suite names, resolved only at the CLI boundary.

Canonical IDs remain in task metadata, manifests, plans and historical results.
Unknown names pass through so local/custom suites continue to work.
"""

PUBLIC_NAMES = {
    "v6": "audit-and-authority",
    "v7": "deferred-ledger",
    "v8": "policy-reconciliation",
    "mesa": "mesa",
    "gauntlet": "gauntlet",
    "crucible": "crucible",
    "abyss": "abyss",
    "sovereign": "sovereign",
    "pivot": "pivot",
}
ALIASES = {public: canonical for canonical, public in PUBLIC_NAMES.items()}


def canonical_suite(name):
    return ALIASES.get(name, name)


def display_suite(name):
    return PUBLIC_NAMES.get(canonical_suite(name), name)
