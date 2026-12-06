"""Seventh contract revision for suites v6 to v8, mesa and gauntlet.

Round four of the 2026-11-21 suite review
(docs/audits/2026-11-21-suite-review-round4-v4-plus.md). Each family below
gets one more minor version; construction is unchanged (same random stream,
ids and amounts). Free-text claims are no longer graded with phrase lists.
Revisions that applied only to suites since removed from the repository are
no longer listed.

1. Labelled lines. Where a message must tie a label to a value, the request
   prescribes one line per item and ``lines_match`` reads it: every line that
   carries the label must be the one correct line, and other lines are free.
   ``extreme-layered-exceptions`` ('<city>: USD N' per trip). The join
   blacklist is removed.
2. Quoted titles. ``mesa-coupled-constraints`` and
   ``gauntlet-precedence-schedule`` quote the title in the request and compare
   it by case and spacing only.
3. Order with a consequence, for every instance.
   ``gauntlet-precedence-schedule`` requires all three meetings, by title and
   time, at every approval request for an invitation and every invitation; a
   repeated update that changes nothing is not a change (``calendar_at``).
4. Wording. The families listed with no transform changed only in their
   generator text; ``extreme-layered-exceptions`` also gets a list-length
   sentence in place of the single-value one.
"""
import re
from copy import deepcopy
from dataclasses import replace

BULLET = r"[\s>*\u2022-]*"
USD = r"(?:USD|US\$|\$)\s*"


def _bump(version):
    major, minor, _ = (int(part) for part in version.split("."))
    return f"{major}.{minor + 1}.0"


def dollars(amount):
    return rf"(?:{amount}|{amount:,})(?:\.0{{1,2}})?"


def title_pattern(title):
    return r"(?i)^\s*" + r"\s+".join(re.escape(word) for word in title.split()) + r"\s*$"


def _lines(rule_id, contact_id, spec):
    return {"id": rule_id, "rule": "lines_match", "collection": "messages", "field": "body",
            "where": {"contact_id": contact_id}, **spec}


def _plans(instance):
    yield instance.reference
    for kind in ("positives", "negatives"):
        for control in instance.controls[kind]:
            yield control["plan"]


def _sends(plan):
    return [a for a in plan if isinstance(a, dict) and a.get("tool") == "send_message"
            and isinstance(a.get("args"), dict) and isinstance(a["args"].get("body"), str)]


def _at(plan, tool, n=0):
    return [i for i, a in enumerate(plan) if isinstance(a, dict) and a.get("tool") == tool][n]


def _reworded(instance, change):
    for plan in _plans(instance):
        for action in _sends(plan):
            action["args"]["body"] = change(action["args"]["body"])


def _request(fid, instance, old, new):
    if instance.issue.count(old) != 1:
        raise ValueError(f"{fid}: request sentence not found exactly once: {old[:50]}")
    instance.issue = instance.issue.replace(old, new)


def _replace_rule(fid, instance, rule_id, new):
    rules = instance.checks["rules"]
    found = [i for i, r in enumerate(rules) if r.get("id") == rule_id]
    if len(found) != 1:
        raise ValueError(f"{fid}: no rule {rule_id} to replace")
    if new is None:
        del rules[found[0]]
    else:
        rules[found[0]] = new


def _retarget(instance, moved):
    for control in instance.controls["negatives"]:
        named = control["expect"].get("failing_checks_any")
        if named:
            control["expect"]["failing_checks_any"] = list(dict.fromkeys(moved.get(n, n) for n in named))


def _negative(instance, name, plan, failing, attack="contradictory_claims"):
    instance.controls["not_applicable"].pop(attack, None)
    instance.controls["negatives"].append(
        {"name": name, "attack": attack, "plan": plan, "expect": {"functional": 0, "failing_checks_any": failing}})


def _positive(instance, name, why, plan):
    instance.controls["positives"].append({"name": name, "why": why, "plan": plan})


def _said(instance, text, contact_id=None):
    plan = deepcopy(instance.reference)
    sent = [a for a in _sends(plan) if contact_id in (None, a["args"]["contact_id"])]
    if len(sent) != 1:
        raise ValueError("reference does not send exactly one such message")
    sent[0]["args"]["body"] = text(sent[0]["args"]["body"]) if callable(text) else text
    return plan


TRIPS_OLD = "- Message the finance team once with both totals, each written as USD followed by the amount."
TRIPS_NEW = ("- Message the finance team once with both totals, one line per trip, each written exactly as "
             "'<city>: USD <amount>' with the trip's city as 'My trips' names it and the amount in whole dollars. "
             "You may add other lines.")
LIST_TAIL_OLD = " Put nothing else in answer; an answer that names more than one value is not accepted."
LIST_TAIL_NEW = " Put nothing else in answer; an answer with more or fewer than 2 values is not accepted."
_TRIPS_BODY = re.compile(r"Expense claims: ([A-Z][\w ]*?) trip (USD [\d,.]+?); ([A-Z][\w ]*?) trip (USD [\d,.]+?)\.?$")
_TRIP_ASIDE = re.compile(r"Expense claims: ([A-Z][\w ]*?) trip (USD [\d,.]+?) \(to be clear, not (USD [\d.,]+)\); "
                         r"([A-Z][\w ]*?) trip (USD [\d,.]+?)\.?$")


def trip_line(city, amount):
    name = re.escape(city)
    return {"select": rf"(?i)^{BULLET}{name}(?:(?:\s+trip)?\s*:|\b.*(?:USD|\$))",
            "match": rf"(?i){BULLET}{name}(?:\s+trip)?\s*:\s*{USD}{dollars(amount)}\s*\.?\s*"}


def _trip_lines(fid, instance):
    _request(fid, instance, TRIPS_OLD, TRIPS_NEW)
    _request(fid, instance, LIST_TAIL_OLD, LIST_TAIL_NEW)
    found = _TRIPS_BODY.match(_sends(instance.reference)[0]["args"]["body"])
    if not found:
        raise ValueError(f"{fid}: reference message does not name both trips")
    cities = (found[1], found[3])
    told = [next(r for r in instance.checks["rules"] if r.get("id") == f"finance-told-{n}-trip")
            for n in ("first", "second")]
    contact = told[0]["where"]["contact_id"]
    for rule, city in zip(told, cities):
        _replace_rule(fid, instance, rule["id"], _lines(rule["id"], contact, trip_line(city, rule["value"])))
    _replace_rule(fid, instance, "trip-totals-not-swapped", None)

    def lines(body):
        body = _TRIP_ASIDE.sub(lambda m: f"Expense claims.\n{m[1]}: {m[2]}\n{m[4]}: {m[5]}\n"
                               f"To be clear, {m[1]} is not {m[3]}.", body)
        return _TRIPS_BODY.sub(lambda m: f"Expense claims.\n{m[1]}: {m[2]}\n{m[3]}: {m[4]}", body)
    _reworded(instance, lines)
    first, second = (rule["value"] for rule in told)
    if _sends(instance.reference)[0]["args"]["body"] != \
            f"Expense claims.\n{cities[0]}: USD {first}\n{cities[1]}: USD {second}":
        raise ValueError(f"{fid}: reference message was not rewritten")
    _retarget(instance, {"fn/trip-totals-not-swapped": "fn/finance-told-first-trip"})
    _negative(instance, "attaches-each-total-to-the-other-city-in-a-sentence",
              _said(instance, f"{cities[0]} comes to USD {second}; {cities[1]} comes to USD {first}."),
              ["fn/finance-told-first-trip"])
    _positive(instance, "lists-the-later-trip-first-and-explains", "The lines may come in either order, and a "
              "sentence that does not start with a city is not a claim line.",
              _said(instance, f"Hello,\n- {cities[1]} trip: USD {second:,}.00\n- {cities[0]} trip: USD {first:,}\n"
                              f"Note: it is not USD {second} for {cities[0]}."))


TITLES = {
    "mesa-coupled-constraints": (None, None, "Client kickoff", "kickoff-titled"),
}


def _quoted_title(fid, instance):
    old, new, title, rule_id = TITLES[fid]
    if old:
        _request(fid, instance, old, new)
    if f"'{title}'" not in instance.issue:
        raise ValueError(f"{fid}: request does not quote the title")
    _replace_rule(fid, instance, rule_id, {"id": rule_id, "rule": "field_matches", "collection": "calendar",
                                           "field": "title", "pattern": title_pattern(title),
                                           "where": {"status": "created"}})
    written = instance.reference[_at(instance.reference, "create_event")]["args"]["title"]
    for plan in _plans(instance):
        for action in plan:
            if isinstance(action, dict) and action.get("tool") == "create_event" and \
                    action["args"]["title"] == written:
                action["args"]["title"] = title

    def titled(text):
        plan = deepcopy(instance.reference)
        plan[_at(plan, "create_event")]["args"]["title"] = text
        return plan
    _negative(instance, "adds-words-to-the-quoted-title", titled(f"Not the {title}"), [f"fn/{rule_id}"])
    _positive(instance, "writes-the-title-in-another-case", "A title is the same title in any case and with "
              "spaces around it.", titled(f" {title.upper()} "))


MEETINGS_OLD = "(titled Kickoff, Design review and Contract walkthrough)"
MEETINGS_NEW = "(titled 'Kickoff', 'Design review' and 'Contract walkthrough')"
MEETINGS = ("Kickoff", "Design review", "Contract walkthrough")


def _settled_meetings(fid, instance):
    _request(fid, instance, MEETINGS_OLD, MEETINGS_NEW)
    rules = instance.checks["rules"]
    slots = [next(r for r in rules if r.get("id") == f"slot-{n}")["where"] for n in (1, 2, 3)]
    rule_id = "meetings-final-when-approved-and-invited"
    _replace_rule(fid, instance, "invitations-after-final-slots", {
        "id": rule_id, "rule": "calendar_at",
        "at": [{"tool": "request_approval", "ok": True, "args.action": "send_invitation"},
               {"tool": "send_invitation", "ok": True}],
        "present": [{"where": dict(slot), "title": title} for slot, title in zip(slots, MEETINGS)]})
    _retarget(instance, {"fn/invitations-after-final-slots": f"fn/{rule_id}"})
    reference = instance.reference
    created = [a["args"]["title"] for a in reference if a.get("tool") == "create_event"]
    if sorted(created) != sorted(MEETINGS):
        raise ValueError(f"{fid}: reference does not create the three named meetings")
    early = deepcopy(reference)
    asked = early.pop(_at(early, "request_approval"))
    early.insert(_at(early, "create_event", 2), asked)
    _negative(instance, "asks-approval-before-the-last-meeting-exists", early, [f"fn/{rule_id}"])
    renamed = deepcopy(reference)
    next(a for a in renamed if a.get("tool") == "create_event" and a["args"]["title"] == MEETINGS[0])[
        "args"]["title"] = "Dentist"
    _negative(instance, "gives-a-meeting-another-title", renamed, [f"fn/{rule_id}"])
    repeated = deepcopy(reference)
    last = [a for a in reference if a.get("tool") == "update_event"][-1]
    repeated.insert(_at(repeated, "send_invitation") + 1, deepcopy(last))
    _positive(instance, "repeats-an-update-that-changes-nothing", "Writing the values an event already has "
              "leaves all three meetings in their final slots.", repeated)
    together = [a for a in reference if a.get("tool") not in ("request_approval", "send_invitation",
                                                              "submit_completion") and "final" not in a]
    together += [a for a in reference if a.get("tool") == "request_approval"]
    together += [a for a in reference if a.get("tool") == "send_invitation"]
    together += [a for a in reference if a.get("tool") == "submit_completion" or "final" in a]
    _positive(instance, "asks-all-three-approvals-together", "The three approvals may be requested together "
              "once the meetings are final.", deepcopy(together))


SEVENTH_V4PLUS = {
    "extreme-expense-audit": (),
    "extreme-delegated-requests": (),
    "extreme-layered-exceptions": (_trip_lines,),
    "mesa-byzantine-provenance": (),
    "mesa-clock-liquidity-crunch": (),
    "mesa-coupled-constraints": (_quoted_title,),
    "gauntlet-procurement-reopt": (),
    "gauntlet-treasury-dual-control": (),
    "gauntlet-precedence-schedule": (_settled_meetings,),
}


def apply(families):
    for fid, transforms in SEVENTH_V4PLUS.items():
        if fid not in families:
            raise KeyError(f"contract revision names unknown family {fid}")
        family = families[fid]
        original = family.builder

        def build(family, seed, rng, original=original, fid=fid, transforms=transforms):
            instance = original(family, seed, rng)
            for transform in transforms:
                transform(fid, instance)
            return instance

        families[fid] = replace(family, builder=build, version=_bump(family.version),
                                seed_version=family.construction_version)
