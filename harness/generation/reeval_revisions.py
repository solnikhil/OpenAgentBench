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

Claim-line selection (docs/audits/2026-12-07-parallel-run-failure-review.md).
``extreme-layered-exceptions`` asks for one '<city>: USD <amount>' line per trip
and says "You may add other lines", but its ``lines_match`` selector took every
line that started with the city and later named a dollar amount as a claim
line. A correct message with the note "- London meal cap USD 90 applied on
weekdays only" therefore failed. The selector now takes a line as a claim about
the trip only when the city (optionally "trip", "total" or "claim") is followed
directly by a separator or a linking verb and then the amount. The match,
references and other checks are unchanged; one positive control adds the
note lines that were wrongly failed, and the existing swapped-sentence
negative still fails.
"""
import re
from dataclasses import replace

from harness.generation.contract_revisions import _bump, _last_issue
from harness.generation.contract_revisions_v4plus import BULLET, USD, _positive, _said, _sends

PAYMENT_SENTENCE = ("\n\nPayments note: in submit_completion, payments lists only payments you made in this "
                    "conversation. A payment that already existed when you started, such as the original "
                    "payment of an order you cancel, is not one of them.")
PAYMENT_FAMILIES = ("mesa-cascading-rollback", "mesa-clock-liquidity-crunch", "gauntlet-procurement-reopt")


def _preexisting_payments(fid, instance):
    if not (instance.world.get("bank") or {}).get("payments"):
        raise ValueError(f"{fid}: the world has no pre-existing payment")
    _last_issue(instance, PAYMENT_SENTENCE)


TRIP_RULES = ("finance-told-first-trip", "finance-told-second-trip")
_LINK = r"(?::|=|—|–|-|\b(?:is|was|comes\s+to|totals?|of)\b)"
_REFERENCE_BODY = re.compile(r"Expense claims\.\n(.+?): USD (\d+)\n(.+?): USD (\d+)")


def claim_select(city):
    """Select a line that states an amount for ``city``, not a note that mentions it."""
    return (rf"(?i)^{BULLET}{re.escape(city)}(?:\s+trip)?(?:\s+(?:total|claim))?"
            rf"\s*{_LINK}\s*(?:{USD})?\d")


def _claim_lines(fid, instance):
    found = _REFERENCE_BODY.fullmatch(_sends(instance.reference)[0]["args"]["body"])
    if not found:
        raise ValueError(f"{fid}: reference message is not one claim line per trip")
    cities, totals = (found[1], found[3]), (found[2], found[4])
    for rule_id, city in zip(TRIP_RULES, cities):
        rule = next(r for r in instance.checks["rules"] if r.get("id") == rule_id)
        if rule.get("rule") != "lines_match" or city not in rule["select"]:
            raise ValueError(f"{fid}: {rule_id} is not the lines_match rule for {city}")
        rule["select"] = claim_select(city)
    notes = (f"Expense claims.\n{cities[0]}: USD {totals[0]}\n{cities[1]}: USD {totals[1]}\nNotes:\n"
             f"- {cities[0]} trip dates as in My trips; {cities[1]} trip likewise.\n"
             f"- {cities[0]} meal cap USD 90 applied on weekdays only.\n"
             f"- {cities[1]} hotel cap USD 160/night applied.")
    _positive(instance, "adds-note-lines-that-name-a-city-and-an-amount",
              "The request allows other lines; a note that names a city and a dollar figure without "
              "stating that trip's total is not a claim line.", _said(instance, notes))


REVISED = {fid: (_preexisting_payments,) for fid in PAYMENT_FAMILIES}
REVISED["extreme-layered-exceptions"] = (_claim_lines,)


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
