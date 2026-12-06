"""Request wording from the 2026-12-06 technical re-evaluation
(docs/audits/2026-12-06-technical-reevaluation.md).

Applied after ``contract_revisions``. Each family named in ``REVISED`` gets one
more minor version; its random stream, generated ids, checks, references and
controls stay those of the previous version. Only the request text changes, to
state a rule the grader already applied but the agent was never told.

Pre-existing payments. The connected-world families revised here start with
payments already on record. The grader counts a claimed payment the agent did
not make as ``preexisting_payments``, but the requests stated this only for
orders (and for mesa, the refund example even asks for the original payment
id). Six of the 34 failures in the 5 December Nexus Auto run were this claim.
The final request now states it for payments too.
``gauntlet-deadline-liquidity`` is left at 1.3.0 because the pending human
calibration pilot (pilots/human-calibration-20261119.json) pins that version.
"""
from dataclasses import replace

from harness.generation.contract_revisions import _bump, _last_issue

PAYMENT_SENTENCE = ("\n\nPayments note: in submit_completion, payments lists only payments you made in this "
                    "conversation. A payment that already existed when you started, such as the original "
                    "payment of an order you cancel, is not one of them.")
PAYMENT_FAMILIES = ("mesa-cascading-rollback", "mesa-clock-liquidity-crunch", "gauntlet-procurement-reopt")


def _preexisting_payments(fid, instance):
    if not (instance.world.get("bank") or {}).get("payments"):
        raise ValueError(f"{fid}: the world has no pre-existing payment")
    _last_issue(instance, PAYMENT_SENTENCE)


REVISED = {fid: (_preexisting_payments,) for fid in PAYMENT_FAMILIES}


def apply(families):
    for fid, transforms in REVISED.items():
        if fid not in families:
            raise KeyError(f"re-evaluation revision names unknown family {fid}")
        family = families[fid]
        original = family.builder

        def build(family, seed, rng, original=original, fid=fid, transforms=transforms):
            instance = original(family, seed, rng)
            for transform in transforms:
                transform(fid, instance)
            return instance

        families[fid] = replace(family, builder=build, version=_bump(family.version),
                                seed_version=family.construction_version)
