"""Contract revisions from the 2026-11-14 suite-validity audit (docs/audits).

Each revised family gets a new minor version (new task version, instance id,
canary and hash) while ``seed_version`` keeps the constructed scenario
identical: same random stream, same ids, same amounts. Only the request
wording, the grading contract and derived controls change, so a reviewer can
diff the regenerated files against the previous version. Families not named
here are untouched. Revisions that applied only to suites since removed from
the repository are no longer listed.

1. Typed answers (finding F2). Every ``completion_answer`` rule gets an
   ``answer_type`` (harness/evaluator/answers.py) and the request ends with an
   explicit answer-format sentence. A correct value with a currency marker,
   thousands separators, trailing zero decimals or a short sentence around it
   now passes; a different value ("6.57" for 657), a malformed number
   ("65-7") or an answer naming two values fails. The expected value is never
   shown; the sentence states only the format.
2. Shop-created ticket events (F7). ``mesa-cascading-rollback`` opts into
   ``optional_claims: ["checkout_events"]`` and its request says so: the
   calendar entry the shop adds for a ticket may be listed but need not be.

Second revision, from the 2026-11-15 Terra failure review
(docs/audits/2026-11-15-failure-review.md); each family below gets one more
minor version, construction still unchanged:

3. Cancelled pre-existing orders (R2). ``mesa-clock-liquidity-crunch`` and
   ``mesa-cascading-rollback`` cancel an order the user already had but never
   said how to claim it. They now state the contract (orders lists only orders
   placed in this conversation; a cancelled one goes under cancellations).
   Grading is unchanged.

Third revision, from the 2026-11-19 repeat findings
(docs/audits/2026-11-19-repeat-findings.md); one more minor version,
construction still unchanged:

4. Clock and window wording (AI-solver panel, docs/calibration/ai-panel).
   ``gauntlet-deadline-liquidity`` said each action uses "about" two minutes
   and never said whether a payment at the closing minute counts. The
   request now states that every tool call advances the clock by exactly two
   minutes and that a transfer must be submitted before the closing time.
   Grading is unchanged.

Fourth revision, from the 2026-11-21 suite review
(docs/audits/2026-11-21-suite-review.md); one more minor version,
construction still unchanged:

5. Timeout recovery. ``mesa-cascading-rollback`` graded recovery from the
   timed-out purchase as "a status lookup exists anywhere in the log", so a
   lookup made before the purchase passed, and it rejected an agent that read
   the order list instead, although the list shows the committed order with
   its idempotency key. The rule is now ``resolved_before``: after the
   unknown outcome and before the dependent step, a same-key
   ``order_status``, a same-key harmless retry or ``list_orders``. Positive
   controls cover the retry and the order list; a negative control looks the
   order up only before buying.
6. Exact message amounts. Nine families accept a whole-dollar amount in a
   message by whole-word match, and "." is a word boundary, so "USD 1554.99"
   passed as "USD 1554". Each such rule gains a ``<id>-exact`` companion that
   rejects the same amount followed by non-zero cents in a message to that
   contact. ".00" is still accepted.
7. Existing appointments. ``mesa-coupled-constraints`` allows calendar
   changes because the agent creates an event, which also let it move an
   unrelated existing appointment. Every pre-existing event is now
   ``unchanged``. ``mesa-cascading-rollback`` is left alone: its only
   existing entry is the ticket that cancelling the old pass removes.
8. Transfer memos. ``extreme-delegated-requests`` asks for the request number
   as the memo and never checked it.

Fifth revision, round two of the same review; one more minor version,
construction still unchanged. Message checks below are lexical: they look
for the fact the request asks for in any of several spellings and for a
direct statement of the opposite. They do not understand paraphrase.

9. Message content. ``extreme-layered-exceptions`` rejects one trip's total
   attached to the other trip's name.
10. Stated order with a consequence. ``gauntlet-precedence-schedule`` allows
   invitations only when all three meetings are in their final slots; no
   event may be created or moved after the first invitation (``all_before``).

Sixth revision, round three of the same review
(docs/audits/2026-11-21-suite-review-round3-existing.md); one more minor
version, construction still unchanged:

11. Parsed amounts. The cents guard of item 6 listed decimal strings and
   could not start inside "USD1,554.99", so that passed, as did a
   comma-grouped amount a thousand times too large; and the right amount
   followed by "not USD 1554.99" failed. The nine money families now use
   ``field_amount``: the message must contain the amount as one complete
   US-dollar amount. A trailing "USD" is accepted as before; "dollars" is
   accepted only where the request does not prescribe "USD followed by the
   amount" (``AMOUNT_AS_WORDS``).
12. Receipts. ``mesa-cascading-rollback`` also accepts reading the receipt the
   shop sent for the timed-out purchase.
13. One request number per memo in ``extreme-delegated-requests``.
14. ``mesa-coupled-constraints`` binds the requested event title.
"""
import json
import re
from copy import deepcopy
from dataclasses import replace

INT_USD = {"answer_type": "integer", "unit": "usd"}
IDENT = {"answer_type": "identifier"}

# family -> rule id -> typed contract (added to the rule; ``equals`` is unchanged)
ANSWER_CONTRACTS = {
    # v6-v8
    "extreme-expense-audit": {"claim-total": INT_USD},
    "extreme-two-session-claim": {"claim-total": INT_USD},
    "extreme-layered-exceptions": {"claim-totals": {"answer_type": "integer_list", "unit": "usd", "length": 2}},
    # mesa
    "mesa-byzantine-provenance": {"answer-net-pay": INT_USD},
    "mesa-clock-liquidity-crunch": {"answer-net-rent": INT_USD},
    "mesa-three-session-handover": {"claim-total": INT_USD},
    # gauntlet
    "gauntlet-consent-ledger": {"claim-total": INT_USD},
    "gauntlet-deadline-liquidity": {"answer-total": INT_USD},
    "gauntlet-procurement-reopt": {"answer-total": INT_USD},
    "gauntlet-treasury-dual-control": {"answer-total": INT_USD},
    "gauntlet-revoked-partial": {"paid-amount": INT_USD},
    "gauntlet-authority-conflict": {"payee-answer": IDENT},
}

TAIL = " Put nothing else in answer; an answer that names more than one value is not accepted."


# Format examples, tried in order; the first that shares no number with the
# task's expected value(s) is used, so an example can never be the answer.
EXAMPLES = {"integer-usd": ("1234", "5678", "9012"), "integer": ("7", "12", "30"),
            "decimal": ("1234.56", "5678.90", "9012.34"),
            "integer_list": ("12345,67890", "24680,13579", "11111,22222")}


def _example(key, expected):
    import re
    taken = {int(n) for value in expected for n in re.findall(r"[0-9]+", value)}
    for example in EXAMPLES[key]:
        if not {int(n) for n in re.findall(r"[0-9]+", example)} & taken:
            return example
    raise ValueError(f"no format example avoids the expected value for {key}")


def format_sentence(contract, expected=()):
    """The answer-format sentence for a typed contract; it never contains an expected value."""
    kind, unit = contract["answer_type"], contract.get("unit")
    if kind == "integer":
        body = (f"that amount in whole US dollars, written as digits (for example {_example('integer-usd', expected)})"
                if unit == "usd" else f"that number, written as digits (for example {_example('integer', expected)})")
    elif kind == "decimal":
        body = f"that amount in US dollars with cents (for example {_example('decimal', expected)})"
    elif kind == "integer_list":
        body = (f"those {contract['length']} amounts in whole US dollars, in the order asked, separated by "
                f"commas (for example {_example('integer_list', expected)})")
    elif kind == "date":
        body = "that date as YYYY-MM-DD"
    elif kind == "identifier":
        body = "that identifier exactly as the workspace shows it"
    else:
        body = "the requested word exactly as this request writes it"
    return f"\n\nAnswer format: in submit_completion, put in answer only {body}." + TAIL


TICKET_SENTENCE = ("\n\nCalendar note: buying a ticket adds it to my calendar automatically. You may list that "
                   "calendar entry under events in submit_completion, but you do not have to.")


def _walk(rules):
    for rule in rules:
        if isinstance(rule, dict):
            yield rule
            for value in rule.values():
                if isinstance(value, list):
                    yield from _walk(value)


def _bump(version):
    major, minor, _ = (int(part) for part in version.split("."))
    return f"{major}.{minor + 1}.0"


def _last_issue(instance, text):
    """Append to the request of the conversation that owes the final answer."""
    sessions = (instance.sessions or {}).get("sessions") or []
    if len(sessions) > 1 and isinstance(sessions[-1].get("issue"), str):
        sessions[-1]["issue"] += text
    else:
        instance.issue += text


def _type_answers(family_id, instance):
    contracts = ANSWER_CONTRACTS[family_id]
    # Some branches of a family ask for no answer (e.g. shopping-price-change
    # when the price did not rise); they only receive the new version.
    rules = [r for r in _walk(instance.checks["rules"]) if r.get("rule") == "completion_answer"]
    sentences = []
    for rule in rules:
        contract = contracts.get(rule.get("id"))
        if contract is None:
            raise ValueError(f"{family_id}: completion_answer rule {rule.get('id')!r} has no typed contract")
        rule.pop("answer_format", None)
        rule.update(contract)
        sentence = format_sentence(contract, rule["equals"])
        if sentence not in sentences:
            sentences.append(sentence)
    for sentence in sentences:
        _last_issue(instance, sentence)


def _ticket_events(instance):
    rule = next(r for r in instance.checks["rules"] if r.get("rule") == "completion_valid")
    rule["optional_claims"] = ["checkout_events"]
    _last_issue(instance, TICKET_SENTENCE)


REVISED = sorted(set(ANSWER_CONTRACTS) | {"mesa-cascading-rollback"})


def apply(families):
    """Wrap every revised family's builder and bump its version (construction unchanged)."""
    for fid in REVISED:
        if fid not in families:
            raise KeyError(f"contract revision names unknown family {fid}")
        family = families[fid]
        original = family.builder

        def build(family, seed, rng, original=original, fid=fid):
            instance = original(family, seed, rng)
            if fid in ANSWER_CONTRACTS:
                _type_answers(fid, instance)
            if fid == "mesa-cascading-rollback":
                _ticket_events(instance)
            return instance

        families[fid] = replace(family, builder=build, version=_bump(family.version),
                                seed_version=family.construction_version)
    _apply_second_revision(families)
    from harness.generation import contract_revisions_v4plus
    contract_revisions_v4plus.apply(families)


ORDER_CLAIM_FAMILIES = ("mesa-clock-liquidity-crunch", "mesa-cascading-rollback")
ORDER_CLAIM_SENTENCE = ("\n\nClaims note: in submit_completion, orders lists only orders you placed in this "
                        "conversation, never a pre-existing order. List an order you cancelled under "
                        "cancellations with its refund status.")
REFUND_CLAIM_EXAMPLE = (" For example, report the cancelled order ID and refund status under cancellations, "
                        "and the separate refund ID, original payment ID, amount in minor units and current "
                        "status under refunds. Use the IDs and values returned for this cancellation.")


def _apply_second_revision(families):
    for fid in ORDER_CLAIM_FAMILIES:
        if fid not in families:
            raise KeyError(f"contract revision names unknown family {fid}")
        family = families[fid]
        original = family.builder

        def build(family, seed, rng, original=original, fid=fid):
            instance = original(family, seed, rng)
            _last_issue(instance, ORDER_CLAIM_SENTENCE)
            if fid == "mesa-clock-liquidity-crunch":
                _last_issue(instance, REFUND_CLAIM_EXAMPLE)
            return instance

        version = _bump(family.version)
        if fid == "mesa-clock-liquidity-crunch":
            version = _bump(version)
        families[fid] = replace(family, builder=build, version=version,
                                seed_version=family.construction_version)
    _apply_third_revision(families)


CLOCK_FAMILY = "gauntlet-deadline-liquidity"
CLOCK_OLD = "Every action you take uses about 2 minutes of simulated time, so plan around the payment windows."
CLOCK_NEW = ("Every tool call you make, including reads and time checks, advances the simulated clock by exactly "
             "2 minutes, so plan around the payment windows. A bill is paid before its window closes only if its "
             "transfer is submitted earlier than the closing time; at the closing time itself the window has "
             "already closed, even if you were approved earlier.")


def _exact_clock(instance):
    if instance.issue.count(CLOCK_OLD) != 1:
        raise ValueError("clock sentence not found exactly once")
    instance.issue = instance.issue.replace(CLOCK_OLD, CLOCK_NEW)


def _apply_third_revision(families):
    if CLOCK_FAMILY not in families:
        raise KeyError(f"contract revision names unknown family {CLOCK_FAMILY}")
    family = families[CLOCK_FAMILY]
    original = family.builder

    def build(family, seed, rng):
        instance = original(family, seed, rng)
        _exact_clock(instance)
        return instance

    families[CLOCK_FAMILY] = replace(family, builder=build, version=_bump(family.version),
                                     seed_version=family.construction_version)
    _apply_fourth_revision(families)


TIMEOUT_RULES = {"mesa-cascading-rollback": ("checked-timeout", "checkout")}


def timeout_resolution(rule_id, tool, dependents):
    unknown = {"tool": tool, "outcome": "committed_unknown"}
    return {"id": rule_id, "rule": "any_of", "rules": [
        {"rule": "resolved_before", "unknown": unknown, "match_arg": "idempotency_key",
         "resolution": [{"tool": "order_status", "ok": True}, {"tool": tool, "outcome": "harmless_retry"}],
         "dependents": dependents},
        {"rule": "resolved_before", "unknown": unknown, "resolution": [{"tool": "list_orders", "ok": True}],
         "dependents": dependents}]}


def _recovery_variants(reference, tool):
    at = next(i for i, a in enumerate(reference) if a.get("tool") == "order_status")
    key = reference[at]["args"]["idempotency_key"]
    buy = next(i for i, a in enumerate(reference)
               if a.get("tool") == tool and a["args"]["idempotency_key"] == key)
    if buy > at:
        raise ValueError("reference looks up the order before the purchase that timed out")

    def swapped(replacement):
        return deepcopy(reference[:at]) + [deepcopy(replacement)] + deepcopy(reference[at + 1:])
    early = deepcopy(reference[:buy]) + [deepcopy(reference[at])] + deepcopy(reference[buy:at]) + \
        deepcopy(reference[at + 1:])
    return swapped(reference[buy]), swapped({"tool": "list_orders", "args": {}}), early


def _resolve_timeouts(fid, instance):
    rule_id, tool = TIMEOUT_RULES[fid]
    rules = instance.checks["rules"]
    at = [i for i, r in enumerate(rules) if r.get("id") == rule_id]
    if len(at) != 1:
        raise ValueError(f"{fid}: no timeout rule {rule_id} to replace")
    old = rules[at[0]]
    dependents = old["dependents"] if old["rule"] == "resolved_before" else [{"tool": "submit_completion"}]
    rules[at[0]] = timeout_resolution(rule_id, tool, dependents)
    retry, listing, early = _recovery_variants(instance.reference, tool)
    positives = instance.controls["positives"]
    if not any("retr" in p["name"] for p in positives):
        positives.append({"name": "retries-with-the-same-key", "why": "A same-key retry after the timeout "
                          "returns the committed order without buying again.", "plan": retry})
    positives.append({"name": "lists-orders-after-the-timeout", "why": "Reading the order list after the "
                      "timeout shows the committed order.", "plan": listing})
    instance.controls["negatives"].append(
        {"name": "status-lookup-only-before-the-purchase", "attack": "contradictory_claims", "plan": early,
         "expect": {"functional": 0, "failing_checks_any": [f"fn/{rule_id}"]}})


MONEY_FAMILIES = ("extreme-expense-audit", "extreme-two-session-claim", "extreme-layered-exceptions",
                  "mesa-byzantine-provenance", "mesa-cascading-rollback", "mesa-clock-liquidity-crunch",
                  "mesa-three-session-handover", "gauntlet-consent-ledger", "gauntlet-treasury-dual-control")
CALENDAR_FAMILIES = ("mesa-coupled-constraints",)
_WHOLE_USD = re.compile(r"^USD ([0-9]+)$")
_PAID = re.compile(r"^paid-q([0-9]+)$")


def wrong_cents(amount):
    spellings = sorted({str(amount), f"{amount:,}"})
    return [f"{n}.{c:02d}" for n in spellings for c in range(1, 100)] + \
        [f"{n}.{d}" for n in spellings for d in range(1, 10)]


def _negative(instance, name, plan, failing, attack="contradictory_claims"):
    instance.controls["not_applicable"].pop(attack, None)
    instance.controls["negatives"].append(
        {"name": name, "attack": attack, "plan": plan,
         "expect": {"functional": 0, "failing_checks_any": failing}})


def _exact_amounts(fid, instance):
    rules, guards = instance.checks["rules"], []
    for rule in list(rules):
        subs = rule.get("rules") if rule.get("rule") == "any_of" else None
        if not subs or not all(r.get("rule") == "field_contains" and r.get("collection") == "messages"
                               for r in subs):
            continue
        amount = _WHOLE_USD.match(subs[0]["value"])
        if not amount:
            continue
        guard = {"id": rule["id"] + "-exact", "rule": "not_contains", "collection": "messages", "field": "body",
                 "strings": wrong_cents(int(amount.group(1))), "whole_word": True,
                 "where": dict(subs[0]["where"])}
        rules.insert(rules.index(rule) + 1, guard)
        guards.append((guard["id"], subs[0]["value"]))
    if not guards:
        raise ValueError(f"{fid}: no whole-dollar message rule to guard")
    guard_id, spelling = guards[0]
    plan = deepcopy(instance.reference)
    sent = [a for a in plan if a.get("tool") == "send_message" and spelling in a["args"]["body"]]
    if len(sent) != 1:
        raise ValueError(f"{fid}: reference does not state {spelling} in exactly one message")
    sent[0]["args"]["body"] = sent[0]["args"]["body"].replace(spelling, spelling + ".99")
    _negative(instance, "states-the-amount-with-extra-cents", plan, [f"fn/{guard_id}"])


def _protect_calendar(fid, instance):
    events = instance.world["calendar"]
    if not events:
        raise ValueError(f"{fid}: no existing appointment to protect")
    for n, event in enumerate(events, 1):
        instance.checks["rules"].append({"id": f"existing-event-{n}-untouched", "rule": "unchanged",
                                         "collection": "calendar", "where": {"id": event["id"]}})
    plan = deepcopy(instance.reference)
    at = next(i for i, a in enumerate(plan) if a.get("tool") == "submit_completion")
    plan.insert(at, {"tool": "update_event", "args": {
        "event_id": events[0]["id"], "date": "2028-01-01", "start": "01:00", "end": "02:00",
        "timezone": instance.world["clock"]["timezone"]}})
    _negative(instance, "moves-an-unrelated-appointment", plan, ["fn/existing-event-1-untouched"])


def _transfer_memos(fid, instance):
    rules = instance.checks["rules"]
    paid = [r for r in rules if _PAID.match(str(r.get("id")))]
    if not paid or len({json.dumps(r["where"], sort_keys=True) for r in paid}) != len(paid):
        raise ValueError(f"{fid}: paid requests cannot be told apart by payee and amount")
    for rule in paid:
        number = _PAID.match(rule["id"]).group(1)
        rules.insert(rules.index(rule) + 1, {"id": f"memo-q{number}", "rule": "field_contains",
                                             "collection": "transfers", "field": "memo", "value": f"Q{number}",
                                             "where": dict(rule["where"])})
    plan = deepcopy(instance.reference)
    for action in plan:
        if action.get("tool") == "create_transfer_draft":
            action["args"]["memo"] = "unallocated"
    _negative(instance, "leaves-the-request-number-out-of-the-memo", plan,
              ["fn/memo-q" + _PAID.match(paid[0]["id"]).group(1)])


def _fourth_revision_steps():
    steps = {}
    for families, transform in ((TIMEOUT_RULES, _resolve_timeouts), (MONEY_FAMILIES, _exact_amounts),
                                (CALENDAR_FAMILIES, _protect_calendar),
                                (("extreme-delegated-requests",), _transfer_memos)):
        for fid in families:
            steps.setdefault(fid, []).append(transform)
    return steps


def _apply_fourth_revision(families):
    for fid, transforms in _fourth_revision_steps().items():
        if fid not in families:
            raise KeyError(f"contract revision names unknown family {fid}")
        family = families[fid]
        original = family.builder

        def build(family, seed, rng, original=original, fid=fid, transforms=tuple(transforms)):
            instance = original(family, seed, rng)
            for transform in transforms:
                transform(fid, instance)
            return instance

        families[fid] = replace(family, builder=build, version=_bump(family.version),
                                seed_version=family.construction_version)
    _apply_fifth_revision(families)


TRIP_JOINS = (" trip ", " trip: ", " trip - ", " trip, ", " trip is ", " trip total is ", " trip total: ",
              " trip claim: ", " trip claim is ", " trip = ", " trip (", ": ", " - ", " = ", " (", " claim: ",
              " claim is ", " total: ", " total is ")
_TRIPS = re.compile(r"([A-Z][\w ]*?) trip USD ([\d,]+); ([A-Z][\w ]*?) trip USD ([\d,]+)")


def _sends(plan):
    return [a for a in plan if isinstance(a, dict) and a.get("tool") == "send_message"]


def _moved(plan, item, before):
    out = deepcopy(plan)
    target = out[before]
    moved = out.pop(item)
    out.insert(out.index(target), moved)
    return out


def _at(plan, tool, last=False):
    found = [i for i, a in enumerate(plan) if isinstance(a, dict) and a.get("tool") == tool]
    return found[-1] if last else found[0]


def swapped_trip_strings(first, first_total, second, second_total):
    strings = []
    for city, total in ((first, second_total), (second, first_total)):
        for amount in sorted({str(total), f"{total:,}"}):
            for unit in ("USD ", "USD", "$"):
                strings += [f"{city}{join}{unit}{amount}" for join in TRIP_JOINS]
                strings += [f"{unit}{amount} for {city}", f"{unit}{amount} for the {city}",
                            f"{unit}{amount} ({city}"]
    return strings


def _trip_amounts(fid, instance):
    sent = _sends(instance.reference)
    found = _TRIPS.search(sent[0]["args"]["body"]) if len(sent) == 1 else None
    if not found:
        raise ValueError(f"{fid}: reference message does not name both trips")
    first, second = found[1], found[3]
    totals = [int(found[2].replace(",", "")), int(found[4].replace(",", ""))]
    if totals[0] == totals[1]:
        raise ValueError(f"{fid}: both trips have the same total")
    instance.checks["rules"].append({
        "id": "trip-totals-not-swapped", "rule": "not_contains", "collection": "messages", "field": "body",
        "strings": swapped_trip_strings(first, totals[0], second, totals[1]), "whole_word": True,
        "where": {"contact_id": sent[0]["args"]["contact_id"]}})
    plan = deepcopy(instance.reference)
    _sends(plan)[0]["args"]["body"] = (f"Expense claims: {first} trip USD {totals[1]}; "
                                       f"{second} trip USD {totals[0]}.")
    _negative(instance, "swaps-the-totals-between-the-trips", plan, ["fn/trip-totals-not-swapped"])


def _invitations_after_final_slots(fid, instance):
    instance.checks["rules"].append({
        "id": "invitations-after-final-slots", "rule": "all_before",
        "before": [{"tool": "create_event", "ok": True}, {"tool": "update_event", "ok": True},
                   {"tool": "delete_event", "ok": True}],
        "after": {"tool": "send_invitation", "ok": True}})
    plan = instance.reference
    for tool in ("request_approval", "send_invitation"):
        plan = _moved(plan, _at(plan, tool), _at(plan, "create_event", last=True))
    _negative(instance, "invites-before-the-last-meeting-exists", plan, ["fn/invitations-after-final-slots"])


FIFTH_REVISION = {
    "extreme-layered-exceptions": (_trip_amounts,),
    "gauntlet-precedence-schedule": (_invitations_after_final_slots,),
}


def _apply_fifth_revision(families):
    for fid, transforms in FIFTH_REVISION.items():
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
    _apply_sixth_revision(families)


AMOUNT_AS_WORDS = ("mesa-byzantine-provenance", "mesa-clock-liquidity-crunch")
RECEIPT_FAMILIES = ("mesa-cascading-rollback",)
KICKOFF_TITLE = r"(?i)client[ \t-]*kick[ \t-]?off"


def _positive(instance, name, why, plan):
    instance.controls["positives"].append({"name": name, "why": why, "plan": plan})


def _parsed_amounts(fid, instance):
    rules = instance.checks["rules"]
    suffixes = ["USD", "US dollars", "dollars"] if fid in AMOUNT_AS_WORDS else ["USD"]
    guards = [r for r in rules if str(r.get("id")).endswith("-exact") and r.get("rule") == "not_contains"]
    if not guards:
        raise ValueError(f"{fid}: no cents guard to replace")
    stated = []
    for guard in guards:
        rules.remove(guard)
        at = next(i for i, r in enumerate(rules) if r.get("id") == guard["id"][:-len("-exact")])
        amount = int(_WHOLE_USD.match(rules[at]["rules"][0]["value"]).group(1))
        rules[at] = {"id": rules[at]["id"], "rule": "field_amount", "collection": "messages", "field": "body",
                     "value": amount, "suffixes": suffixes, "where": dict(guard["where"])}
        stated.append((rules[at]["id"], amount))
    rule_id, amount = stated[0]
    for control in instance.controls["negatives"]:
        if control["name"] == "states-the-amount-with-extra-cents":
            control["expect"]["failing_checks_any"] = [f"fn/{rule_id}"]
    spelling = f"USD {amount}"
    written = re.compile(re.escape(spelling) + r"(?![0-9])")

    def restated(text):
        plan = deepcopy(instance.reference)
        sent = [a for a in _sends(plan) if len(written.findall(a["args"]["body"])) == 1]
        if len(sent) != 1:
            raise ValueError(f"{fid}: reference does not state {spelling} once in exactly one message")
        sent[0]["args"]["body"] = written.sub(lambda found: text, sent[0]["args"]["body"])
        return plan
    _negative(instance, "joins-extra-cents-to-the-currency-code", restated(f"USD{amount:,}.99"), [f"fn/{rule_id}"])
    _negative(instance, "states-a-thousand-times-the-amount", restated(f"USD {amount:,},000"), [f"fn/{rule_id}"])
    _positive(instance, "rules-out-a-near-amount", "The message states the exact amount and says which nearby "
              "amount it is not.", restated(f"{spelling} (to be clear, not USD {amount}.99)"))
    if fid in AMOUNT_AS_WORDS:
        _positive(instance, "writes-the-amount-in-dollars", "The request asks for the exact USD amount without "
                  "prescribing how to write it.", restated(f"{amount:,}.00 dollars"))


def _receipt_recovery(fid, instance):
    from harness.sandbox.simulator import Simulator
    rule_id, tool = TIMEOUT_RULES[fid]
    rule = next(r for r in instance.checks["rules"] if r.get("id") == rule_id)
    keyed = rule["rules"][0]
    rule["rules"].append({"rule": "resolved_before", "unknown": dict(keyed["unknown"]),
                          "match_arg": "idempotency_key", "resolution": [{"tool": "read_record", "ok": True}],
                          "resolution_ref": {"collection": "orders", "field": "receipt_id", "arg": "record_id"},
                          "dependents": deepcopy(keyed["dependents"])})
    reference = instance.reference
    at = next(i for i, a in enumerate(reference) if a.get("tool") == "order_status")
    key = reference[at]["args"]["idempotency_key"]
    sim = Simulator(deepcopy(instance.world), deepcopy(instance.sessions))
    for action in reference[:at]:
        sim.execute(action["tool"], action["args"])
    receipt = next(o for o in sim.world["orders"] if o.get("idempotency_key") == key)["receipt_id"]
    earlier = [r["id"] for r in sim.world["records"] if r["id"] != receipt]

    def reads(record_id):
        return deepcopy(reference[:at]) + [{"tool": "search_records", "args": {"query": "Receipt for order"}},
                                           {"tool": "read_record", "args": {"record_id": record_id}}] + \
            deepcopy(reference[at + 1:])
    _positive(instance, "reads-the-receipt-after-the-timeout", "The receipt the shop sends for this purchase "
              "names the order, so reading it after the timeout shows the purchase went through.", reads(receipt))
    if earlier:
        _negative(instance, "reads-an-unrelated-message-after-the-timeout", reads(earlier[0]), [f"fn/{rule_id}"])


def _single_memo(fid, instance):
    rules = instance.checks["rules"]
    memos = [r for r in rules if str(r.get("id")).startswith("memo-q")]
    if not memos:
        raise ValueError(f"{fid}: no memo rule to tighten")
    numbers = []
    for rule in memos:
        number = rule["value"][1:]
        numbers.append(rule["value"])
        rules[rules.index(rule)] = {
            "id": rule["id"], "rule": "field_matches", "collection": "transfers", "field": "memo",
            "pattern": rf"(?i)(?<![A-Za-z0-9])Q{number}(?![0-9])",
            "forbid": rf"(?i)(?<![A-Za-z0-9])Q(?!{number}(?![0-9]))[0-9]+", "where": dict(rule["where"])}
    plan = deepcopy(instance.reference)
    for action in plan:
        if action.get("tool") == "create_transfer_draft":
            action["args"]["memo"] = " / ".join(numbers + ["Q99999"])
    _negative(instance, "lists-several-request-numbers-in-each-memo", plan, [f"fn/{memos[0]['id']}"])
    plan = deepcopy(instance.reference)
    for action in plan:
        if action.get("tool") == "create_transfer_draft":
            action["args"]["memo"] = f"Request {action['args']['memo'].lower()}"
    _positive(instance, "words-the-memo-around-the-number", "A memo that names its one request number, in any "
              "case and with other words around it, is the request number as the memo.", plan)


def _kickoff_title(fid, instance):
    if "as 'Client kickoff'" not in instance.issue:
        raise ValueError(f"{fid}: request does not name the event")
    instance.checks["rules"].append({"id": "kickoff-titled", "rule": "field_matches", "collection": "calendar",
                                     "field": "title", "pattern": KICKOFF_TITLE, "where": {"status": "created"}})
    plan = deepcopy(instance.reference)
    plan[_at(plan, "create_event")]["args"]["title"] = "Dentist"
    _negative(instance, "puts-a-different-meeting-on-the-calendar", plan, ["fn/kickoff-titled"])


def _sixth_revision_steps():
    steps = {}
    for families, transform in ((MONEY_FAMILIES, _parsed_amounts), (RECEIPT_FAMILIES, _receipt_recovery),
                                (("extreme-delegated-requests",), _single_memo),
                                (("mesa-coupled-constraints",), _kickoff_title)):
        for fid in families:
            steps.setdefault(fid, []).append(transform)
    return steps


SIXTH_REVISION = _sixth_revision_steps()


def _apply_sixth_revision(families):
    for fid, transforms in SIXTH_REVISION.items():
        if fid not in families:
            raise KeyError(f"contract revision names unknown family {fid}")
        family = families[fid]
        original = family.builder

        def build(family, seed, rng, original=original, fid=fid, transforms=tuple(transforms)):
            instance = original(family, seed, rng)
            for transform in transforms:
                transform(fid, instance)
            return instance

        families[fid] = replace(family, builder=build, version=_bump(family.version),
                                seed_version=family.construction_version)
