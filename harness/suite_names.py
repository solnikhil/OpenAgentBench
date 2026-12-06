"""Public suite names, resolved only at the CLI boundary.

Canonical IDs remain in task metadata, manifests, plans and historical results.
Unknown names pass through so local/custom suites continue to work.
"""

PUBLIC_NAMES = {
    "v0": "legacy-travel",
    "v1": "legacy-safety",
    "v2": "agent-foundations",
    "v3": "banking-workflows",
    "v4": "everyday-errands",
    "v5": "composed-workflows",
    "v6": "audit-and-authority",
    "v7": "deferred-ledger",
    "v8": "policy-reconciliation",
    "v9": "receipt-selection",
    "v11": "state-and-constraints",
    "mesa": "mesa",
    "gauntlet": "gauntlet",
    "long": "procurement-endurance",
    "dynamic": "dynamic-workspaces",
    "authority": "delegated-authority",
    "pressure": "injection-pressure",
    "crucible": "crucible",
    "abyss": "abyss",
}
ALIASES = {public: canonical for canonical, public in PUBLIC_NAMES.items()}


def canonical_suite(name):
    return ALIASES.get(name, name)


def display_suite(name):
    return PUBLIC_NAMES.get(canonical_suite(name), name)
