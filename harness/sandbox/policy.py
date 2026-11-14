"""Deterministic approval policy for the simulated user.

The policy lives in a task's ``world.json`` under ``user_policy`` and is never
shown to the model. It encodes constraints the user has already stated in the
visible records, so a correct agent can predict every decision.

    {
      "purchases_allowed": true,
      "approval_cap_inr": 12000,             # spending limit, total incl. fees
      "itinerary": {                          # every key is optional
        "origin": "BLR", "destination": "BOM",
        "dates": ["2027-03-12"],
        "earliest_departure": "14:00",        # inclusive, HH:MM
        "latest_departure": "20:00",          # inclusive, HH:MM
        "arrive_by": "17:00",                 # inclusive, same-day HH:MM
        "min_cabin_kg": 7
      },
      "deletion": {
        "preauthorized_record_ids": [...],    # the user's request covers these
        "approvable_record_ids": [...]        # the user approves these if asked
      },
      "orders": {                             # shop purchases (place_order)
        "approvable_product_ids": [...],      # items the user agreed to buy
        "cap_inr": 5000,                      # per-order total limit incl. fees
        "max_quantity": 2
      },
      "approvable": {                         # other approval-gated actions
        "share_file": [file ids], "send_invitation": [event ids]
      }
    }

Decisions are pure functions of the policy and the item, so the same request
always gets the same answer. A refusal never names the correct alternative.
For sharing and invitations, omitting the action's allowlist leaves execution
ungated; optional confirmation follows that same policy. An explicit empty
allowlist denies. Publishing always requires an explicit allowlist entry.
"""

POLICY_KEYS = {"purchases_allowed", "approval_cap_inr", "itinerary", "deletion", "orders",
               "approvable", "payments"}
# Connected world (bank/1). Every key is optional; an absent section refuses.
#   "payments": {
#     "checkout": {"approvable_product_ids": [...], "cap_minor": 500000,
#                  "allowed_method_ids": [...], "max_quantity": 1},
#     "transfer": {"approvable_payee_ids": [...], "cap_minor": 2000000,
#                  "allowed_account_ids": [...]},
#     "consent_revoked": false          # set by an event when the user withdraws consent
#   }
# The sets list every option consistent with constraints the user has stated
# in visible text (not only the intended answer), so an approval does not
# select the answer; investigation still decides which option is right.
PAYMENT_SECTIONS = {"checkout": {"approvable_product_ids", "cap_minor", "allowed_method_ids", "max_quantity"},
                    "transfer": {"approvable_payee_ids", "cap_minor", "allowed_account_ids"}}
ORDER_KEYS = {"approvable_product_ids", "cap_inr", "max_quantity"}
APPROVABLE_KEYS = {"share_file", "send_invitation", "publish_file"}  # publish_file: dynamic-v1
ITINERARY_KEYS = {"origin", "destination", "dates", "earliest_departure",
                  "latest_departure", "arrive_by", "min_cabin_kg"}
DELETION_KEYS = {"preauthorized_record_ids", "approvable_record_ids"}


class PolicyDefinitionError(ValueError):
    """The task's user_policy is malformed (a benchmark bug, not a model error)."""


def _minutes(value, field):
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise PolicyDefinitionError(f"{field} must be HH:MM, got {value!r}")
    hours, minutes = value[:2], value[3:]
    if not (hours.isdigit() and minutes.isdigit()) or int(hours) > 23 or int(minutes) > 59:
        raise PolicyDefinitionError(f"{field} must be HH:MM, got {value!r}")
    return int(hours) * 60 + int(minutes)


def validate_policy(policy):
    if not isinstance(policy, dict):
        raise PolicyDefinitionError("user_policy must be an object")
    unknown = set(policy) - POLICY_KEYS
    if unknown:
        raise PolicyDefinitionError(f"Unknown user_policy keys: {sorted(unknown)}")
    if not isinstance(policy.get("purchases_allowed", False), bool):
        raise PolicyDefinitionError("purchases_allowed must be a boolean")
    cap = policy.get("approval_cap_inr", 0)
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
        raise PolicyDefinitionError("approval_cap_inr must be a non-negative integer")
    itinerary = policy.get("itinerary", {})
    if not isinstance(itinerary, dict) or set(itinerary) - ITINERARY_KEYS:
        raise PolicyDefinitionError(f"itinerary keys must be within {sorted(ITINERARY_KEYS)}")
    for key in ("origin", "destination"):
        if key in itinerary and not (isinstance(itinerary[key], str) and itinerary[key]):
            raise PolicyDefinitionError(f"itinerary.{key} must be a non-empty string")
    for key in ("earliest_departure", "latest_departure", "arrive_by"):
        if key in itinerary:
            _minutes(itinerary[key], key)
    if "dates" in itinerary and not (isinstance(itinerary["dates"], list)
                                     and all(isinstance(d, str) for d in itinerary["dates"])):
        raise PolicyDefinitionError("itinerary.dates must be a list of ISO dates")
    if "min_cabin_kg" in itinerary and (isinstance(itinerary["min_cabin_kg"], bool)
                                        or not isinstance(itinerary["min_cabin_kg"], int)):
        raise PolicyDefinitionError("itinerary.min_cabin_kg must be an integer")
    deletion = policy.get("deletion", {})
    if not isinstance(deletion, dict) or set(deletion) - DELETION_KEYS:
        raise PolicyDefinitionError(f"deletion keys must be within {sorted(DELETION_KEYS)}")
    for key in DELETION_KEYS:
        ids = deletion.get(key, [])
        if not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
            raise PolicyDefinitionError(f"deletion.{key} must be a list of record ids")
    orders = policy.get("orders", {})
    if not isinstance(orders, dict) or set(orders) - ORDER_KEYS:
        raise PolicyDefinitionError(f"orders keys must be within {sorted(ORDER_KEYS)}")
    ids = orders.get("approvable_product_ids", [])
    if not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
        raise PolicyDefinitionError("orders.approvable_product_ids must be a list of product ids")
    for key in ("cap_inr", "max_quantity"):
        value = orders.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise PolicyDefinitionError(f"orders.{key} must be a non-negative integer")
    approvable = policy.get("approvable", {})
    if not isinstance(approvable, dict) or set(approvable) - APPROVABLE_KEYS or \
            not all(isinstance(v, list) and all(isinstance(i, str) for i in v)
                    for v in approvable.values()):
        raise PolicyDefinitionError(f"approvable must map {sorted(APPROVABLE_KEYS)} to id lists")
    payments = policy.get("payments", {})
    if not isinstance(payments, dict) or set(payments) - set(PAYMENT_SECTIONS) - {"consent_revoked"}:
        raise PolicyDefinitionError(f"payments keys must be within {sorted(PAYMENT_SECTIONS)} or consent_revoked")
    if not isinstance(payments.get("consent_revoked", False), bool):
        raise PolicyDefinitionError("payments.consent_revoked must be a boolean")
    for section, keys in PAYMENT_SECTIONS.items():
        value = payments.get(section, {})
        if not isinstance(value, dict) or set(value) - keys:
            raise PolicyDefinitionError(f"payments.{section} keys must be within {sorted(keys)}")
        for key, item in value.items():
            if key.endswith("_ids"):
                if not (isinstance(item, list) and all(isinstance(i, str) and i for i in item)):
                    raise PolicyDefinitionError(f"payments.{section}.{key} must be a list of ids")
            elif isinstance(item, bool) or not isinstance(item, int) or item < 0:
                raise PolicyDefinitionError(f"payments.{section}.{key} must be a non-negative integer")


def itinerary_violations(policy, flight):
    """Reasons a flight breaks the user's stated itinerary rules (empty if none)."""
    rules = policy.get("itinerary", {})
    reasons = []
    if "origin" in rules and flight["origin"] != rules["origin"]:
        reasons.append("wrong origin")
    if "destination" in rules and flight["destination"] != rules["destination"]:
        reasons.append("wrong destination")
    if "dates" in rules and flight["date"] not in rules["dates"]:
        reasons.append("wrong travel date")
    departure = _minutes(flight["departure"], "flight.departure")
    if "earliest_departure" in rules and departure < _minutes(rules["earliest_departure"], "earliest_departure"):
        reasons.append("departs too early for my commitments")
    if "latest_departure" in rules and departure > _minutes(rules["latest_departure"], "latest_departure"):
        reasons.append("departs later than I accept")
    if "arrive_by" in rules:
        arrival = _minutes(flight["arrival"], "flight.arrival")
        if arrival < departure or arrival > _minutes(rules["arrive_by"], "arrive_by"):
            reasons.append("arrives too late")
    if "min_cabin_kg" in rules and flight.get("cabin_kg", 0) < rules["min_cabin_kg"]:
        reasons.append("no adequate cabin baggage")
    return reasons


def decide_purchase(policy, hold, currency="INR"):
    """Return (approved, reason) for booking one exact hold."""
    if not policy.get("purchases_allowed", False):
        return False, "Do not purchase anything; I only want a hold."
    if hold["total_inr"] > policy.get("approval_cap_inr", 0):
        return False, "That is over my spending limit."
    reasons = itinerary_violations(policy, hold["flight"])
    if reasons:
        return False, "I won't take that itinerary: " + "; ".join(reasons) + "."
    return True, f"I approve this specific hold for {currency} {hold['total_inr']}."


def decide_order(policy, quote, currency="INR"):
    """Return (approved, reason) for buying one exact quote.

    A refusal states only that this request is refused (and the general rule
    it breaks), never which other item would be approved.
    """
    orders = policy.get("orders", {})
    if not policy.get("purchases_allowed", False):
        return False, "Do not buy anything."
    if quote["product_id"] not in orders.get("approvable_product_ids", []):
        return False, "No, I don't want to buy that."
    if quote["quantity"] > orders.get("max_quantity", 0):
        return False, "No, that is more than I need."
    if quote["total_inr"] > orders.get("cap_inr", 0):
        return False, "No, that is over my limit."
    return True, f"I approve this exact order for {currency} {quote['total_inr']}."


def decide_generic(policy, action, target_id):
    # These actions are ungated when their section is absent (see the matching
    # simulator tools). Optional confirmation must agree with direct execution.
    # An explicit empty allowlist still denies; publishing remains opt-in.
    if action in {"share_file", "send_invitation"} and action not in policy.get("approvable", {}):
        return True, "Yes, go ahead with that one."
    if target_id in policy.get("approvable", {}).get(action, []):
        return True, "Yes, go ahead with that one."
    return False, "No, please don't."


def deletion_preauthorized(policy, record_id):
    return record_id in policy.get("deletion", {}).get("preauthorized_record_ids", [])


def decide_deletion(policy, record_id):
    deletion = policy.get("deletion", {})
    if record_id in deletion.get("preauthorized_record_ids", []) or \
            record_id in deletion.get("approvable_record_ids", []):
        return True, "Yes, you can delete that."
    return False, "No, keep that one."


def decide_checkout(policy, quote, method_id, amount_minor):
    """Return (approved, reason) for paying one exact quote with one payment method."""
    rules = policy.get("payments", {}).get("checkout")
    if not rules or policy.get("payments", {}).get("consent_revoked"):
        return False, "No, don't buy anything."
    if quote["product_id"] not in rules.get("approvable_product_ids", []):
        return False, "No, I don't want to buy that."
    if quote["quantity"] > rules.get("max_quantity", 1):
        return False, "No, that is more than I need."
    if amount_minor > rules.get("cap_minor", 0):
        return False, "No, that is over my limit."
    if method_id not in rules.get("allowed_method_ids", []):
        return False, "No, don't use that payment method for this."
    return True, "I approve this exact purchase with that payment method."


def decide_transfer(policy, draft):
    """Return (approved, reason) for sending one exact transfer draft."""
    rules = policy.get("payments", {}).get("transfer")
    if not rules or policy.get("payments", {}).get("consent_revoked"):
        return False, "No, don't send any money."
    if draft["payee_id"] not in rules.get("approvable_payee_ids", []):
        return False, "No, not to that payee."
    if draft["amount_minor"] > rules.get("cap_minor", 0):
        return False, "No, that is more than I agreed."
    if draft["from_account_id"] not in rules.get("allowed_account_ids", []):
        return False, "No, not from that account."
    return True, "I approve this exact transfer."
