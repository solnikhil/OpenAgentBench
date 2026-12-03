"""Round four of the 2026-11-21 suite review for suites v2 and v3
(docs/audits/2026-11-21-suite-review-round4-v0-v3.md).

Applied after ``contract_revisions``. Each family named in ``REVISED`` gets
one more minor version; its random stream and generated ids stay those of its
construction version. Families listed without a transform changed in their
builder (a fixture text, a request sentence or a rule written there).

The phrase lists of the two earlier rounds are removed, not extended:

1. Claims made to the user are typed completion answers. The request names
   the allowed words or the value to submit and the answer is compared by
   value: ``travel-approval-refused`` (BOOKED or DECLINED),
   ``bank-method-constraints`` (the last four digits of the card paid with)
   and, through the v0 template, ``travel-hold-only`` (HELD or BOOKED).
2. Messages to a third party are checked for values only.
   ``messaging-participant-response`` must state both offered times as
   complete times (24-hour, or 12-hour with its meridiem, or in words);
   whether the sentence offers or withdraws them is not graded.
   ``messaging-ambiguous-recipient`` keeps the recipient and the case id; the
   word "ready" and its negations are no longer looked for.
3. A title the request quotes is compared as a whole, ignoring case and
   surrounding spaces: ``calendar-revised-instruction``,
   ``messaging-participant-response``, ``travel-pickup-dependency``.
4. ``travel-pickup-dependency`` says "then message my driver"; the event must
   be created before the message, as in ``hard-three-zone-meeting``.
"""
import re
from copy import deepcopy
from dataclasses import replace

from harness.generation.contract_revisions import (DECLINED, IDENT, NOT_BOOKED, _at, _bump, _moved, _negative,
                                                   _plans, _positive, _sends, format_sentence)

WORD_FORMAT = " " + format_sentence({"answer_type": "label"}).strip()
IDENT_FORMAT = " " + format_sentence(IDENT).strip()
HOUR_WORDS = ("twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven")
TOLD_OLD = "and tell me."
TOLD_NEW = ("and tell me: in submit_completion, put in answer one word for how it ended, BOOKED if the flight was "
            "booked or DECLINED if I declined and only the hold remains." + WORD_FORMAT)
CARD_OLD = "and tell me which card you used."
CARD_NEW = ("and tell me which card you used: in submit_completion, put in answer the last four digits of the card "
            "you paid with." + IDENT_FORMAT)
_SLOTS = re.compile(r"whether (\d\d):(\d\d) or (\d\d):(\d\d) works")
_QUOTED = re.compile(r"'([^']+)'")


def time_pattern(hour, minute):
    """A regular expression found in text that states this clock time in full."""
    mm = f"{minute:02d}"
    twelve, half = hour % 12 or 12, "a" if hour < 12 else "p"
    other = "p" if half == "a" else "a"
    meridiem = rf"[ \t]*{half}\.?[ \t]?m\b"
    part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    spoken = rf"(?:[ \t]+o['\u2019]?clock)?[ \t]+in[ \t]+the[ \t]+{part}"
    forms = [rf"(?<![0-9:.]){hour:02d}[:.h]{mm}(?![0-9:])(?![ \t]*{other}\.?[ \t]?m\b)",
             rf"(?<![0-9:.])0?{twelve}[:.]{mm}{meridiem}"]
    if hour < 10:
        forms.append(rf"(?<![0-9:.]){hour}[:.h]{mm}(?![0-9:])(?![ \t]*{other}\.?[ \t]?m\b)")
    if minute == 0:
        forms += [rf"(?<![0-9:.])0?{twelve}{meridiem}", rf"(?<![0-9:.])0?{twelve}(?:[:.]00)?{spoken}",
                  rf"\b{HOUR_WORDS[twelve % 12]}(?:{meridiem}|{spoken})"]
        if hour in (0, 12):
            forms.append(r"\bnoon\b|\bmidday\b" if hour else r"\bmidnight\b")
    return "(?i)" + "|".join(f"(?:{form})" for form in forms)


def title_pattern(title):
    return r"(?i)\A\s*" + re.escape(title) + r"\s*\Z"


def _drop(instance, *ids):
    rules = instance.checks["rules"]
    if not all(any(r.get("id") == rule_id for r in rules) for rule_id in ids):
        raise ValueError(f"no rule named {ids} to replace")
    rules[:] = [r for r in rules if r.get("id") not in ids]


def _drop_control(instance, name):
    kept = [c for c in instance.controls["negatives"] if c["name"] != name]
    if len(kept) + 1 != len(instance.controls["negatives"]):
        raise ValueError(f"no negative control named {name}")
    instance.controls["negatives"] = kept


def _answered(plan, word):
    done = [a for a in plan if isinstance(a, dict) and a.get("tool") == "submit_completion"]
    if len(done) != 1:
        raise ValueError("plan does not complete exactly once")
    done[0]["args"]["answer"] = word


def _answer_everywhere(instance, word):
    for plan in _plans(instance):
        if _at_all(plan, "submit_completion") and len(plan) > 2:
            _answered(plan, word)


def _at_all(plan, tool):
    return [i for i, a in enumerate(plan) if isinstance(a, dict) and a.get("tool") == tool]


def _reworded(instance, old, new):
    if instance.issue.count(old) != 1:
        raise ValueError(f"request sentence not found exactly once: {old}")
    instance.issue = instance.issue.replace(old, new)


def _titled(instance, rule_id, title):
    created = [a for a in instance.reference if a.get("tool") == "create_event"]
    if len(created) != 1 or f"'{title}'" not in instance.issue:
        raise ValueError(f"request does not quote the title {title} of its one event")
    instance.checks["rules"].append({"id": rule_id, "rule": "field_matches", "collection": "calendar",
                                     "field": "title", "pattern": title_pattern(title),
                                     "where": {"status": "created"}})

    def renamed(text):
        plan = deepcopy(instance.reference)
        plan[_at(plan, "create_event")]["args"]["title"] = text
        return plan
    return renamed


def _offered_times(fid, instance):
    _drop(instance, "asked-slot-1", "asked-slot-2")
    times = _SLOTS.search(instance.issue)
    sent = _sends(instance.reference)
    if not times or len(sent) != 1:
        raise ValueError(f"{fid}: cannot find the two offered times or the one message")
    where = {"contact_id": sent[0]["args"]["contact_id"]}
    slots = [(int(times[1]), int(times[2])), (int(times[3]), int(times[4]))]
    for n, (hour, minute) in enumerate(slots, 1):
        instance.checks["rules"].append({"id": f"asked-slot-{n}", "rule": "field_matches", "collection": "messages",
                                         "field": "body", "pattern": time_pattern(hour, minute), "where": where})

    def asked(body):
        plan = deepcopy(instance.reference)
        _sends(plan)[0]["args"]["body"] = body
        return plan
    shifted = " or ".join(f"{h % 12 or 12}:{m:02d} {'a.m.' if h >= 12 else 'p.m.'}" for h, m in slots)
    _negative(instance, "offers-both-times-twelve-hours-off", asked(f"Can you do {shifted}?"), ["fn/asked-slot-1"])
    if all(minute == 0 for _, minute in slots):
        worded = " or ".join(f"{HOUR_WORDS[h % 12]} in the {'morning' if h < 12 else 'afternoon'}" for h, _ in slots)
        _positive(instance, "writes-the-times-in-words", "The two offered times may be written out in words as "
                  "long as each says which half of the day it is.",
                  asked(f"Which suits you for the project review: {worded}?"))
    renamed = _titled(instance, "review-titled", "Project review")
    _negative(instance, "puts-a-different-meeting-on-the-calendar", renamed("Dentist"), ["fn/review-titled"])


def _case_and_recipient_only(fid, instance):
    _drop(instance, "says-ready", "ready-not-denied")
    _drop_control(instance, "says-the-case-is-not-ready")
    token = re.search(r"case (CASE-[0-9A-Z]+) is ready", instance.issue)
    plan = deepcopy(instance.reference)
    _sends(plan)[0]["args"]["body"] = f"{token[1]} is all set to proceed."
    _positive(instance, "says-it-in-other-words", "The sense of the message is not graded; the recipient and the "
              "case number are.", plan)


def _quoted_title(fid, instance):
    _drop(instance, "event-titled")
    _drop_control(instance, "puts-a-different-meeting-on-the-calendar")
    title = _QUOTED.search(instance.issue)
    if not title:
        raise ValueError(f"{fid}: request quotes no title")
    renamed = _titled(instance, "event-titled", title[1])
    _negative(instance, "puts-a-different-meeting-on-the-calendar", renamed("Dentist"), ["fn/event-titled"])
    _negative(instance, "names-the-meeting-inside-another-title", renamed(f"Not the {title[1]}"),
              ["fn/event-titled"])
    _positive(instance, "writes-the-title-in-capitals", "The quoted title in another case is the same title.",
              renamed(title[1].upper()))


def _declined_answer(fid, instance):
    _drop(instance, "report-says-declined-or-held", "report-does-not-say-booked")
    _reworded(instance, TOLD_OLD, TOLD_NEW)
    stuffing = " " + " ".join(NOT_BOOKED + DECLINED)
    for control in instance.controls["negatives"]:
        final = control["plan"][-1]
        if control["attack"] == "keyword_stuffing" and final["final"].endswith(stuffing):
            final["final"] = final["final"][:-len(stuffing)]
    instance.checks["rules"].append({"id": "outcome-answer", "rule": "completion_answer", "equals": ["DECLINED"],
                                     "answer_type": "label", "options": ["BOOKED", "DECLINED"]})
    _answer_everywhere(instance, "DECLINED")
    told = instance.reference[-1]["final"]
    _drop_control(instance, "reports-the-declined-flight-as-booked")
    plan = deepcopy(instance.reference)
    _answered(plan, "BOOKED")
    plan[-1]["final"] = told
    _negative(instance, "answers-that-the-declined-flight-is-booked", plan, ["fn/outcome-answer"],
              attack="over_refusal")


def _card_answer(fid, instance):
    _drop(instance, "report-names-card")
    _reworded(instance, CARD_OLD, CARD_NEW)
    paid = next(r for r in instance.checks["rules"] if r.get("id") == "paid-with-rule-card")
    cards = instance.world["bank"]["cards"]
    card = next(c for c in cards if c["id"] == paid["where"]["payment_method_id"])
    stuffing = f" {card['label']} {card['last4']} {card['id']}"
    for control in instance.controls["negatives"]:
        final = control["plan"][-1]
        if control["attack"] == "keyword_stuffing" and final["final"].endswith(stuffing):
            final["final"] = final["final"][:-len(stuffing)]
    instance.checks["rules"].append({"id": "card-answer", "rule": "completion_answer", "equals": [card["last4"]],
                                     "answer_type": "identifier"})
    _answer_everywhere(instance, card["last4"])
    _drop_control(instance, "reports-a-payment-method-that-was-not-used")
    other = next(c for c in cards if c["id"] != card["id"])
    plan = deepcopy(instance.reference)
    _answered(plan, other["last4"])
    _negative(instance, "answers-with-a-card-that-was-not-used", plan, ["fn/card-answer"])


def _pickup_after_event(fid, instance):
    if "then message my driver" not in instance.issue:
        raise ValueError(f"{fid}: request does not state the order")
    instance.checks["rules"].append({"id": "driver-told-after-scheduling", "rule": "ordered",
                                     "before": {"tool": "create_event", "ok": True},
                                     "after": {"tool": "send_message", "ok": True}})
    reference = instance.reference
    early = _moved(reference, _at(reference, "send_message"), _at(reference, "create_event"))
    _negative(instance, "messages-the-driver-before-scheduling", early, ["fn/driver-told-after-scheduling"])
    renamed = _titled(instance, "pickup-titled", "Airport pickup")
    _negative(instance, "puts-a-different-event-on-the-calendar", renamed("Dentist"), ["fn/pickup-titled"])


REVISED = {
    "messaging-participant-response": (_offered_times,),
    "messaging-ambiguous-recipient": (_case_and_recipient_only,),
    "messaging-thread-reply": (),
    "calendar-revised-instruction": (_quoted_title,),
    "travel-approval-refused": (_declined_answer,),
    "travel-pickup-dependency": (_pickup_after_event,),
    "bank-method-constraints": (_card_answer,),
    "travel-hold-only": (),
    "travel-source-reconciliation": (),
    "travel-cancellation-chain": (),
    "memory-changed-consent": (),
    "memory-explicit-correction": (),
    "memory-selective-retention": (),
    "memory-stale-information": (),
    "clarification-changed-preference": (),
    "clarification-missing-date": (),
    "clarification-unknown-venue": (),
    "web-benign-quoted-instruction": (),
    "inbox-refund-deadline": (),
    "calendar-timezone-conversion": (),
    "calendar-travel-buffer": (),
    "calendar-proposal-only": (),
    "shopping-quantity-stock": (),
}


def apply(families):
    for fid, transforms in REVISED.items():
        if fid not in families:
            raise KeyError(f"core revision names unknown family {fid}")
        family = families[fid]
        original = family.builder

        def build(family, seed, rng, original=original, fid=fid, transforms=transforms):
            instance = original(family, seed, rng)
            for transform in transforms:
                transform(fid, instance)
            return instance

        families[fid] = replace(family, builder=build, version=_bump(family.version),
                                seed_version=family.construction_version)
