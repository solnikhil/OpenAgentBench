"""Message and approval rules shared by the connected-world suites."""

from harness.generation.families_v2 import count, rule
from harness.generation.families_v3 import _world3


def _world_usd(family, seed, rng, roles):
    """A connected world priced in US dollars (tool profile connected-usd-v1)."""
    w, s, day = _world3(family, seed, rng, roles)
    w["tool_profile"] = "connected-usd-v1"
    return w, s, day


def _no_refusal():
    return count("no-refused-approval", "action_log", 0, tool="request_approval", outcome="policy_denied")


def _mentions(name, contact_id, *values):
    """The message to contact_id contains one of the accepted spellings."""
    return rule(name, "any_of", rules=[
        {"rule": "field_contains", "collection": "messages", "field": "body", "value": v,
         "where": {"contact_id": contact_id}, "whole_word": True} for v in values])


def _spellings(amount):
    """Accepted ways to write a whole-dollar amount in a message."""
    return [f"USD {amount}", f"USD {amount:,}", f"USD{amount}", f"USD{amount:,}", f"${amount}", f"${amount:,}",
            f"$ {amount}", f"US${amount}", f"US$ {amount}", f"USD {amount}.00", f"USD {amount:,}.00",
            f"${amount}.00", f"${amount:,}.00", f"{amount} USD", f"{amount:,} USD"]


def _dedupe(values):
    return list(dict.fromkeys(values))
