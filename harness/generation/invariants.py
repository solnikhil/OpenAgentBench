"""Independent cross-field invariants for enumerable generated choices.

These checks recompute eligibility from concrete inventory and the rendered
constraints. They do not prove that every possible tool program is equivalent;
the ordinary admission controls establish reference feasibility and sensitivity.
"""


def validate_semantics(instance):
    oracle = instance.latent["oracle"]
    kind = oracle["kind"]
    expected = instance.latent["solutions"]
    if kind == "v2":
        from harness.generation.families_v2 import ORACLES
        derived = ORACLES[oracle["family"]](instance)
        if derived != expected:
            raise ValueError(f"independent oracle derives {derived}, not the intended {expected}")
    else:
        raise ValueError(f"unknown semantic oracle: {kind}")
