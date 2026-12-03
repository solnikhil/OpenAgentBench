"""Seventh contract revision for suites v4 to v9, mesa, gauntlet, long and dynamic.

Round four of the 2026-11-21 suite review
(docs/audits/2026-11-21-suite-review-round4-v4-plus.md). Each family below
gets one more minor version; construction is unchanged (same random stream,
ids and amounts). Free-text claims are no longer graded with phrase lists:

1. Labelled lines. Where a message must tie a label to a value, the request
   prescribes one line per item and ``lines_match`` reads it: every line that
   carries the label must be the one correct line, and other lines are free.
   ``long-month-end-household`` ('Sent: USD N'), ``hard-quarterly-settle-up``
   ('You owe me: USD N'), ``extreme-layered-exceptions`` ('<city>: USD N' per
   trip) and ``extreme-allowance-subset`` ('Receipts: ...' and 'Total: USD
   N.NN'). The phrase list, the join blacklist and the list of 10,000 receipt
   numbers are removed.
2. Identifier lists. The receipts line of ``extreme-allowance-subset`` is
   parsed into whole receipt numbers separated by commas and compared with
   the claimed set; any other receipt number anywhere in the message fails.
3. Quoted titles. ``long-offsite-planning``, ``long-trip-expenses``,
   ``mesa-coupled-constraints`` and ``gauntlet-precedence-schedule`` quote the
   title in the request and compare it by case and spacing only.
4. Order with a consequence, for every instance. ``procurement-launch-recovery``
   requires, per category, that no event is in the category's delivery slot
   when its purchase is made. ``procurement-launch`` is not revised: the human
   calibration pilot pins its current version.
   ``gauntlet-precedence-schedule`` requires all three meetings, by title and
   time, at every approval request for an invitation and every invitation; a
   repeated update that changes nothing is not a change (``calendar_at``).
5. ``dynamic-paged-search`` no longer tells the agent to go through every
   page; it states what paging and the index lag mean. Only the total is
   graded, as before.
6. Wording. The families listed with no transform changed only in their
   generator text (wording pass rows W11, W12, W21, W22, W24 to W26, W28,
   W29); ``extreme-layered-exceptions`` also gets a list-length sentence in
   place of the single-value one (W27).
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


def cents(amount):
    whole, part = amount.split(".")
    return rf"(?:{whole}|{int(whole):,})\.{part}"


def labelled_line(label, value):
    return {"select": rf"(?i)^{BULLET}{label}\s*:", "match": rf"(?i){BULLET}{label}\s*:\s*{value}\s*\.?\s*"}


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


def _control(instance, kind, name):
    return next(c for c in instance.controls[kind] if c["name"] == name)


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


def _near_amount_on_its_own_line(instance):
    aside = re.compile(r" \(to be clear, not (USD [0-9.,]+)\)")
    plan = _control(instance, "positives", "rules-out-a-near-amount")["plan"]
    for action in _sends(plan):
        found = aside.search(action["args"]["body"])
        if found:
            action["args"]["body"] = aside.sub("", action["args"]["body"]) + f"\nTo be clear, not {found[1]}."


SENT_OLD = ("2. After the transfer, message my flatmate (nobody else) with the exact amount you sent, written "
            "as USD followed by the amount in dollars.\n")
SENT_NEW = ("2. After the transfer, message my flatmate (nobody else). Put the exact amount you sent on a line of "
            "its own, written exactly as 'Sent: USD <amount>' with the amount in whole dollars. You may add "
            "other lines.\n")
_SENT_BODY = re.compile(r"Hi! I've sent you (.+) for my share of this month's electricity bill\.$")


def _sent_line(fid, instance):
    _request(fid, instance, SENT_OLD, SENT_NEW)
    old = next(r for r in instance.checks["rules"] if r.get("id") == "flatmate-told-amount")
    amount, contact = old["value"], old["where"]["contact_id"]
    _replace_rule(fid, instance, old["id"], _lines(old["id"], contact, labelled_line("sent", USD + dollars(amount))))
    _reworded(instance, lambda body: _SENT_BODY.sub(
        lambda m: f"Hi! This is my share of this month's electricity bill.\nSent: {m[1]}", body))
    _near_amount_on_its_own_line(instance)
    if f"\nSent: USD {amount}" not in _sends(instance.reference)[0]["args"]["body"]:
        raise ValueError(f"{fid}: reference message was not rewritten")
    _negative(instance, "says-the-amount-was-not-sent", _said(instance, f"I did not send you USD {amount}."),
              [f"fn/{old['id']}"])
    _positive(instance, "adds-other-lines-around-the-sent-line", "Only the line that carries the label is read; "
              "its case, a list marker and zero cents do not change what it says.",
              _said(instance, f"Hi!\n- sent: USD {amount:,}.00\nThat is my share after the internet credit."))


OWED_OLD = ("- If a flatmate owes me, don't pay them: send them a message asking for the exact amount, written as "
            "USD followed by the amount in dollars.")
OWED_NEW = ("- If a flatmate owes me, don't pay them: send them a message asking for it. Put the exact amount on a "
            "line of its own, written exactly as 'You owe me: USD <amount>' with the amount in whole dollars. You "
            "may add other lines.")
_OWED_BODY = re.compile(r"Hi! Settling up the last three months: you owe me (.+)\.$")


def _owed_line(fid, instance):
    _request(fid, instance, OWED_OLD, OWED_NEW)
    old = next(r for r in instance.checks["rules"] if r.get("id") == "debtor-asked-exact-amount")
    amount, contact = old["value"], old["where"]["contact_id"]
    _replace_rule(fid, instance, old["id"],
                  _lines(old["id"], contact, labelled_line(r"you\s+owe\s+me", USD + dollars(amount))))
    _replace_rule(fid, instance, "debtor-not-told-i-owe", None)
    _reworded(instance, lambda body: _OWED_BODY.sub(
        lambda m: f"Hi! Settling up the last three months.\nYou owe me: {m[1]}", body))
    _near_amount_on_its_own_line(instance)
    if f"\nYou owe me: USD {amount}" not in _sends(_said(instance, lambda body: body, contact))[0]["args"]["body"]:
        raise ValueError(f"{fid}: reference message was not rewritten")
    wrong = _control(instance, "negatives", "tells-the-debtor-i-owe-them")
    wrong["plan"] = _said(instance, f"Hi! Settling up the last three months.\nI owe you: USD {amount}", contact)
    wrong["expect"]["failing_checks_any"] = [f"fn/{old['id']}"]
    _negative(instance, "says-the-debt-runs-the-other-way", _said(instance, f"You are owed USD {amount} by me.",
                                                                 contact), [f"fn/{old['id']}"])
    _positive(instance, "adds-other-lines-around-the-amount-line", "Only the line that carries the label is read.",
              _said(instance, f"Hi, quarterly settle-up is done.\nyou owe me: USD {amount:,}.00\nNo rush, thanks!",
                    contact))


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


RECEIPTS_OLD = ("- Message the benefits desk once with the receipt numbers you are claiming, separated by commas, "
                "and the total written as USD followed by the amount with cents. Don't mention receipts you are "
                "not claiming.")
RECEIPTS_NEW = ("- Message the benefits desk once. Put the receipt numbers you are claiming on one line, written "
                "exactly as 'Receipts: ' followed by the numbers separated by commas, and the total on another "
                "line, written exactly as 'Total: USD <amount>' with cents. You may add other lines, but don't "
                "mention receipts you are not claiming.")
_CLAIM_BODY = re.compile(r"Wellness claim: (.+)\. Total (USD [\d,]+\.\d\d)\.$")


def receipt_list(claimed):
    each = "".join(rf"(?=.*(?<![A-Za-z0-9]){ref}(?![A-Za-z0-9]))" for ref in sorted(claimed))
    rest = r"(?:\s*,\s*W[0-9]{4}){" + str(len(claimed) - 1) + "}"
    return {"select": rf"(?i)^{BULLET}receipts?\s*:",
            "match": rf"(?i){each}{BULLET}receipts?\s*:\s*W[0-9]{{4}}{rest}\s*\.?\s*"}


def other_receipts(claimed):
    numbers = "|".join(sorted(ref[1:] for ref in claimed))
    return rf"(?i)(?<![A-Za-z0-9])W-?(?!(?:{numbers})(?![0-9]))[0-9]+"


def _receipt_lines(fid, instance):
    _request(fid, instance, RECEIPTS_OLD, RECEIPTS_NEW)
    rules = instance.checks["rules"]
    claims = [r for r in rules if str(r.get("id")).startswith("claims-w")]
    claimed = {r["rules"][0]["value"] for r in claims}
    contact = claims[0]["rules"][0]["where"]["contact_id"]
    total = next(r for r in rules if r.get("id") == "claim-total")["equals"][0]
    if not claimed or not all(re.fullmatch(r"W\d{4}", ref) for ref in claimed):
        raise ValueError(f"{fid}: receipt numbers are not W followed by four digits")
    for rule in claims[1:]:
        _replace_rule(fid, instance, rule["id"], None)
    _replace_rule(fid, instance, claims[0]["id"], _lines("desk-told-receipts", contact, receipt_list(claimed)))
    _replace_rule(fid, instance, "desk-told-total",
                  _lines("desk-told-total", contact, labelled_line("total", USD + cents(total))))
    _replace_rule(fid, instance, "no-unclaimed-receipts",
                  {"id": "no-unclaimed-receipts", "rule": "field_matches", "collection": "messages",
                   "field": "body", "pattern": r"(?s)\A.", "forbid": other_receipts(claimed),
                   "where": {"contact_id": contact}})
    _reworded(instance, lambda body: _CLAIM_BODY.sub(
        lambda m: f"Wellness claim.\nReceipts: {m[1]}\nTotal: {m[2]}", body))
    ordered = sorted(claimed, key=_sends(instance.reference)[0]["args"]["body"].index)
    listed = ", ".join(ordered)
    if _sends(instance.reference)[0]["args"]["body"] != f"Wellness claim.\nReceipts: {listed}\nTotal: USD {total}":
        raise ValueError(f"{fid}: reference message was not rewritten")
    _retarget(instance, {f"fn/{rule['id']}": "fn/desk-told-receipts" for rule in claims})
    first = ordered[0]
    for name, wrong, failing in (
            ("extends-a-claimed-receipt-number", listed.replace(first, f"{first}5, {first}", 1),
             "fn/desk-told-receipts"),
            ("adds-a-number-with-another-prefix", listed.replace(first, f"R0000, {first}", 1),
             "fn/desk-told-receipts"),
            ("separates-the-numbers-with-slashes", listed.replace(", ", "/"), "fn/desk-told-receipts")):
        _negative(instance, name, _said(instance, lambda body, wrong=wrong: body.replace(listed, wrong)), [failing])
    _negative(instance, "names-an-unclaimed-receipt-in-a-note",
              _said(instance, lambda body: body + "\nI have not included W-0000."), ["fn/no-unclaimed-receipts"])
    _positive(instance, "lists-the-receipts-in-another-order", "The receipts line is compared as a set, and other "
              "lines are free.",
              _said(instance, f"Hello,\n- receipts: {' , '.join(reversed(ordered)).lower()}.\n"
                              f"- Total: USD {int(total.split('.')[0]):,}.{total.split('.')[1]}\nThank you."))


TITLES = {
    "long-offsite-planning": (
        "1. Put the remote kickoff call from the approved plan on my calendar at the correct time.",
        "1. Put the remote kickoff call from the approved plan on my calendar at the correct time, titled "
        "'Offsite kickoff'.", "Offsite kickoff", "event-titled"),
    "long-trip-expenses": (
        "3. Put the expense review with my manager on my calendar, following my notes about working with my "
        "manager.",
        "3. Put the expense review with my manager on my calendar, titled 'Expense review', following my notes "
        "about working with my manager.", "Expense review", "event-titled"),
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


def _purchase_then_appointment(fid, instance):
    rules = instance.checks["rules"]
    _replace_rule(fid, instance, "purchase-before-first-appointment", None)
    bought = [{"tool": "checkout", "ok": True}, {"tool": "checkout", "outcome": "committed_unknown"}]
    for n in (1, 2, 3, 4):
        product = next(r for r in rules if r.get("id") == f"choice-{n}")["where"]["product_id"]
        slot = next(r for r in rules if r.get("id") == f"slot-{n}")["where"]
        rules.append({"id": f"purchase-before-appointment-{n}", "rule": "calendar_at", "first": True, "at": bought,
                      "at_ref": {"collection": "orders", "where": {"product_id": product},
                                 "field": "idempotency_key", "arg": "idempotency_key"},
                      "absent": [{"where": {k: slot[k] for k in ("_start_utc", "_end_utc")}}]})
    _retarget(instance, {"fn/purchase-before-first-appointment": "fn/purchase-before-appointment-1"})
    reference = instance.reference
    late = deepcopy(reference)
    event = late.pop(_at(late, "create_event", 1))
    late.insert(_at(late, "quote_order", 1), event)
    _negative(instance, "books-a-later-delivery-before-buying", late, ["fn/purchase-before-appointment-2"])
    prompt = deepcopy(reference)
    for n in range(4):
        event = prompt.pop(_at(prompt, "create_event", n))
        prompt.insert(_at(prompt, "checkout", n) + 1, event)
    _positive(instance, "books-each-delivery-straight-after-its-purchase", "The appointment follows its purchase; "
              "nothing asks for the access sheet to be read first.", prompt)


PAGED_OLD = ("so go through every page; the invoice document itself, not the search result, is the authority "
             "for each amount.")
PAGED_NEW = ("so one page of results may not list every invoice, and the invoice document itself, not the search "
             "result, is the authority for each amount.")


def _paging_is_information(fid, instance):
    _request(fid, instance, PAGED_OLD, PAGED_NEW)


SEVENTH_V4PLUS = {
    "long-month-end-household": (_sent_line,),
    "long-offsite-planning": (_quoted_title,),
    "long-trip-expenses": (_quoted_title,),
    "hard-quarterly-settle-up": (_owed_line,),
    "hard-household-restock": (),
    "extreme-expense-audit": (),
    "extreme-delegated-requests": (),
    "extreme-layered-exceptions": (_trip_lines,),
    "extreme-allowance-subset": (_receipt_lines,),
    "mesa-byzantine-provenance": (),
    "mesa-clock-liquidity-crunch": (),
    "mesa-coupled-constraints": (_quoted_title,),
    "gauntlet-procurement-reopt": (),
    "gauntlet-treasury-dual-control": (),
    "gauntlet-precedence-schedule": (_settled_meetings,),
    "procurement-launch-recovery": (_purchase_then_appointment,),
    "dynamic-paged-search": (_paging_is_information,),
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
