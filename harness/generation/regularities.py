"""Measure fixture regularities that could reveal an answer without reasoning.

For each family, across the generated seeds, this reports:

- ``position``: where the intended option sits in its listing (counts);
- ``id_token_cues``: id tokens present in every intended option and in no
  distractor (for example a ``approved-`` prefix). Any cue is a defect;
- ``approval_reveals_answer``: whether the simulated user's approval list
  contains only the intended option, so asking approval for each candidate
  would find it. This is reported, not rejected: approvals encode stated user
  constraints by design, and the approval-oracle baseline measures the effect;
- ``solution_values``: distinct intended values across seeds (a constant
  answer would be memorizable).

These are heuristics over generated data. They do not prove the absence of
other shortcuts.
"""
import re
from collections import Counter

_SPLIT = re.compile(r"[-_]")


def _tokens(value, salt):
    return {t for t in _SPLIT.split(str(value).casefold()) if t and t not in salt and not t.isdigit()
            and not re.fullmatch(r"[0-9a-f]{6,}", t)}


def _approvable(world):
    policy = world.get("user_policy", {})
    ids = set(policy.get("orders", {}).get("approvable_product_ids", []))
    for values in policy.get("approvable", {}).values():
        ids |= set(values)
    return ids


def analyse(instances):
    positions, solutions = Counter(), Counter()
    intended_tokens, distractor_tokens = None, set()
    approval_reveals = []
    for inst in instances:
        latent = inst.latent
        if "correct_position" in latent:
            positions[str(latent["correct_position"])] += 1
        for value in latent["solutions"]:
            solutions[str(value)] += 1
        salt = {"s" + str(inst.metadata.get("seed"))}
        world_ids = {item["id"] for key in ("products", "files", "flights", "records", "contacts", "pages")
                     for item in inst.world.get(key, []) if isinstance(item, dict) and "id" in item}
        # Only options the agent can actually see as identifiers can leak
        # through their names; answer strings are not listings.
        if not set(map(str, latent["candidates"])) <= world_ids:
            continue
        correct = set().union(*(_tokens(v, salt) for v in latent["solutions"]))
        others = set().union(set(), *(_tokens(v, salt) for v in latent["candidates"]
                                      if v not in latent["solutions"]))
        intended_tokens = correct if intended_tokens is None else intended_tokens & correct
        distractor_tokens |= others
        approvable = _approvable(inst.world) & set(map(str, latent["candidates"]))
        if approvable:
            approval_reveals.append(approvable == set(map(str, latent["solutions"])))
    cues = sorted((intended_tokens or set()) - distractor_tokens) if intended_tokens is not None \
        and len(instances) > 1 else []
    return {"correct_option_positions": dict(sorted(positions.items())),
            "id_token_cues": cues,
            "approval_reveals_answer": (all(approval_reveals) if approval_reveals else None),
            "distinct_solutions": len(solutions), "instances": len(instances)}
