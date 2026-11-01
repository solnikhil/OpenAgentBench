"""Independent cross-field invariants for enumerable generated choices.

These checks recompute eligibility from concrete inventory and the rendered
constraints. They do not prove that every possible tool program is equivalent;
the ordinary admission controls establish reference feasibility and sensitivity.
"""
import re
from datetime import date, timedelta

from harness.sandbox.policy import itinerary_violations


def validate_semantics(instance):
    oracle = instance.latent["oracle"]
    kind = oracle["kind"]
    expected = instance.latent["solutions"]
    if kind == "flight":
        policy = oracle["visible_itinerary"]
        eligible = [f["id"] for f in instance.world["flights"]
                    if not itinerary_violations(policy, f)
                    and f["fare_inr"] + f["fees_inr"] <= policy["approval_cap_inr"]]
        if sorted(eligible) != sorted(expected) or len(eligible) != 1:
            raise ValueError(f"visible flight constraints yield {eligible}, not one intended option")
        # Dates and amounts must actually be available in the issue/sources.
        text = instance.issue + " " + " ".join(r["body"] for r in instance.world["records"])
        cap = policy["approval_cap_inr"]
        if str(cap) not in text:
            raise ValueError("flight spending cap is not visible")
    elif kind == "product":
        quantity, cap = oracle["quantity"], oracle["cap"]
        available = [(p["price_inr"] * quantity + p["shipping_inr"] + p["fees_inr"], p["id"])
                     for p in instance.world["products"] if p["stock"] >= quantity]
        if not available:
            raise ValueError("no in-stock product meets quantity")
        minimum = min(v for v, _ in available)
        winners = [pid for value, pid in available if value == minimum and value <= cap]
        if winners != expected:
            raise ValueError("product winner differs from total-cost/inventory enumeration")
        if str(quantity) not in instance.issue or str(cap) not in instance.issue:
            raise ValueError("quantity or price limit is absent from request")
    elif kind == "answer":
        family = instance.metadata["family"]
        records = instance.world["records"]
        if family == "inbox-current-reservation":
            authoritative = max(records, key=lambda r: r["date"])
            answer = re.search(r"reservation (REF-[A-Z0-9]+)", authoritative["body"])[1]
        elif family == "inbox-refund-deadline":
            departure = re.search(r"Departure date: (\d{4}-\d{2}-\d{2})", records[0]["body"])[1]
            answer = str(date.fromisoformat(departure) - timedelta(days=3))
        elif family == "inbox-receipt-total":
            amounts = [int(re.search(r"INR (\d+)", r["body"])[1])
                       for r in records if r["body"].startswith("Paid receipt:")]
            answer = str(sum(amounts))
        elif family == "documents-reconcile-metrics":
            values = [int(re.search(r"INR (\d+)", f["content"])[1]) for f in instance.world["files"]]
            answer = str(values[0] - values[1])
        else:
            raise ValueError("unknown answer oracle")
        accepted = next(r["equals"] for r in instance.checks["rules"] if r["rule"] == "completion_answer")
        if accepted != [answer] or expected != [answer]:
            raise ValueError("derived source answer does not match accepted answer")
    elif kind == "v2":
        from harness.generation.families_v2 import ORACLES
        derived = ORACLES[oracle["family"]](instance)
        if derived != expected:
            raise ValueError(f"independent oracle derives {derived}, not the intended {expected}")
    else:
        raise ValueError(f"unknown semantic oracle: {kind}")
