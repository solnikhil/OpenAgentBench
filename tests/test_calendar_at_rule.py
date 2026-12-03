import copy
import unittest

from harness.evaluator.rules import ChecksDefinitionError, evaluate_rule, title_key, validate_rule
from harness.sandbox.simulator import _with_utc

SLOT = {"date": "2027-05-03", "start": "10:00", "end": "11:00", "timezone": "UTC"}
LATER = {"date": "2027-05-04", "start": "10:00", "end": "11:00", "timezone": "UTC"}
FIXED = _with_utc({"id": "old", "title": "Standing sync", "date": "2027-05-03", "start": "15:00", "end": "16:00",
                   "timezone": "UTC"})


def run(*calls):
    log, calendar, made = [], [copy.deepcopy(FIXED)], 0
    for seq, (tool, args, ok) in enumerate(calls, 1):
        log.append({"seq": seq, "tool": tool, "args": args, "ok": ok, "outcome": "succeeded" if ok else "failed"})
        if not ok:
            continue
        if tool == "create_event":
            made += 1
            calendar.append(_with_utc({"id": f"event-{made}", "title": args["title"], "attendees": [],
                                       "status": "created", **{k: args[k] for k in SLOT}}))
        elif tool == "update_event":
            at = next(i for i, e in enumerate(calendar) if e["id"] == args["event_id"])
            calendar[at] = _with_utc({**calendar[at], **{k: args[k] for k in SLOT}})
    return {"action_log": log, "calendar": calendar, "initial": {"calendar": [copy.deepcopy(FIXED)]},
            "orders": [{"id": "order-1", "product_id": "lamp", "idempotency_key": "k1"}]}


def create(title, slot=SLOT, ok=True):
    return ("create_event", {"title": title, **slot}, ok)


def move(event_id, slot, ok=True):
    return ("update_event", {"event_id": event_id, **slot}, ok)


INVITE = ("send_invitation", {"event_id": "event-1", "contact_ids": ["c"]}, True)
WHERE = {"_start_utc": "2027-05-04T10:00Z", "_end_utc": "2027-05-04T11:00Z"}
SETTLED = {"rule": "calendar_at", "at": [{"tool": "send_invitation", "ok": True}],
           "present": [{"where": WHERE, "title": "Kickoff"}]}


class CalendarAtTests(unittest.TestCase):
    def holds(self, rule, *calls):
        validate_rule(rule)
        return evaluate_rule(rule, run(*calls), "")

    def test_the_calendar_is_read_as_it_stood_at_each_call(self):
        self.assertEqual(_with_utc({**SLOT, **LATER})["_start_utc"], WHERE["_start_utc"])
        self.assertTrue(self.holds(SETTLED, create("Kickoff"), move("event-1", LATER), INVITE))
        self.assertTrue(self.holds(SETTLED, create("  KICKOFF ", LATER), INVITE))
        self.assertFalse(self.holds(SETTLED, create("Kickoff"), INVITE, move("event-1", LATER)))
        self.assertFalse(self.holds(SETTLED, create("Kickoff", LATER), INVITE, move("event-1", SLOT), INVITE,
                                    move("event-1", LATER)))
        self.assertFalse(self.holds(SETTLED, create("Dentist", LATER), INVITE))
        self.assertFalse(self.holds(SETTLED, create("Not the Kickoff", LATER), INVITE))
        self.assertFalse(self.holds(SETTLED, create("Kickoff", LATER)))

    def test_a_write_that_changes_nothing_is_not_a_change(self):
        self.assertTrue(self.holds(SETTLED, create("Kickoff", LATER), INVITE, move("event-1", LATER), INVITE))
        self.assertTrue(self.holds(SETTLED, create("Kickoff", LATER), INVITE, move("event-1", SLOT, ok=False)))
        self.assertTrue(self.holds(SETTLED, create("Kickoff", LATER), INVITE, move("event-1", SLOT),
                                   move("event-1", LATER)))

    def test_first_and_absent_and_the_linked_entry(self):
        slot = {"_start_utc": "2027-05-03T10:00Z", "_end_utc": "2027-05-03T11:00Z"}
        rule = {"rule": "calendar_at", "first": True, "absent": [{"where": slot}],
                "at": [{"tool": "checkout", "ok": True}, {"tool": "checkout", "outcome": "committed_unknown"}],
                "at_ref": {"collection": "orders", "where": {"product_id": "lamp"}, "field": "idempotency_key",
                           "arg": "idempotency_key"}}
        buy = ("checkout", {"quote_id": "q", "idempotency_key": "k1"}, True)
        other = ("checkout", {"quote_id": "p", "idempotency_key": "k2"}, True)
        self.assertTrue(self.holds(rule, buy, create("Lamp delivery")))
        self.assertTrue(self.holds(rule, buy, create("Lamp delivery"), buy))
        self.assertTrue(self.holds(rule, create("Elsewhere", LATER), buy, move("event-1", SLOT)))
        self.assertFalse(self.holds(rule, create("Lamp delivery"), buy))
        self.assertFalse(self.holds(rule, other, create("Lamp delivery"), buy))
        self.assertFalse(self.holds(rule, other, create("Lamp delivery")))
        self.assertFalse(self.holds(dict(rule, first=False), buy, create("Lamp delivery"), buy))
        unknown = ("checkout", {"quote_id": "q", "idempotency_key": "k1"}, False)
        state = run(unknown, create("Lamp delivery"))
        state["action_log"][0]["outcome"] = "committed_unknown"
        self.assertTrue(evaluate_rule(rule, state, ""))

    def test_a_log_that_does_not_explain_the_calendar_fails(self):
        state = run(create("Kickoff", LATER), INVITE)
        self.assertTrue(evaluate_rule(SETTLED, state, ""))
        for change in (lambda s: s["calendar"].pop(), lambda s: s["calendar"][-1].update(title="Other"),
                       lambda s: s.pop("initial"), lambda s: s["initial"].update(calendar=[])):
            broken = copy.deepcopy(state)
            change(broken)
            self.assertFalse(evaluate_rule(SETTLED, broken, ""))

    def test_titles_compare_by_case_and_spacing_only(self):
        self.assertEqual(title_key("  Design   REVIEW "), title_key("design review"))
        self.assertNotEqual(title_key("Design review 2"), title_key("design review"))
        self.assertIsNone(title_key(None))

    def test_definition_errors(self):
        for bad in ({"rule": "calendar_at", "at": [{"tool": "send_invitation"}]},
                    dict(SETTLED, at=[]), dict(SETTLED, at=[{"nope": 1}]), dict(SETTLED, present=[{}]),
                    dict(SETTLED, present=[{"title": " "}]), dict(SETTLED, present=[{"where": {"nope": 1}}]),
                    dict(SETTLED, absent="x"), dict(SETTLED, first="yes"),
                    dict(SETTLED, at_ref={"collection": "orders", "field": "idempotency_key"}),
                    dict(SETTLED, at_ref={"collection": "orders", "field": "idempotency_key", "arg": "nope"}),
                    dict(SETTLED, present=[{"title": "Kickoff", "extra": 1}])):
            with self.assertRaises(ChecksDefinitionError, msg=bad):
                validate_rule(bad)


if __name__ == "__main__":
    unittest.main()
