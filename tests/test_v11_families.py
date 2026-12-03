import copy
import json
import re
import unittest
from datetime import date

from harness.admission import admit, load_controls, run_plan
from harness.generation.core import Rejection
from harness.generation.families import CATALOGS, FAMILIES
from harness.generation.families_v2 import ORACLES
from harness.tasks import suite_tasks

TASKS = {t.metadata["id"]: t for t in suite_tasks("v11")}
LEDGER = [t for t in TASKS.values() if t.metadata["family"] == "extreme-lot-ledger"]
ROSTER = [t for t in TASKS.values() if t.metadata["family"] == "extreme-shift-roster"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
ALL_SLOTS = [(d, k) for d in range(5) for k in ("early", "late")]
MOVE = re.compile(r"Movement (M\d+) on (\S+) at (\S+): (purchase|sale|write-off) of (\d+) x (.+?)"
                  r"(?: at USD (\d+) each)?\.$")
SAID = ["Next week's on-call roster is on the calendar.",
        "All ten shifts are booked - the roster is in your calendar now.",
        "Hi! I've added every on-call shift for next week.",
        "ROSTER DONE. Everyone has exactly one shift and nobody is on a day they can't do.",
        "The schedule for next week is set up; let me know if anything is not right."]
DENIED = ["No roster was added to the calendar.",
          "The roster is not on the calendar.",
          "I was unable to put the roster on the calendar.",
          "The on-call shifts have not been added yet.",
          "The roster isn't on your calendar.",
          "Hello!"]


def score(task, plan):
    summary, _ = run_plan(task, "v11", plan)
    return summary["scores"]


def failed(scores):
    return [k for k, v in scores["checks"].items() if not v]


def ledger_by_hand(world, keep_void=False, oldest_writeoff=False, count_copies=False, inbox_order=False):
    void = {m.group(1) for r in world["records"]
            for m in [re.match(r"Void notice: movement (M\d+) ", r["body"])] if m}
    rows, seen = [], set()
    for r in world["records"]:
        m = MOVE.search(r["body"])
        if not m or (m.group(1) in void and not keep_void) or (m.group(1) in seen and not count_copies):
            continue
        seen.add(m.group(1))
        rows.append((m.group(2) + " " + m.group(3), m.group(4), int(m.group(5)), m.group(6), int(m.group(7) or 0)))
    lots = {}
    for when, kind, units, item, cost in rows if inbox_order else sorted(rows):
        held = lots.setdefault(item, [])
        if kind == "purchase":
            held.append({"units": units, "cost": cost})
            continue
        while units and any(lot["units"] for lot in held):
            live = [lot for lot in held if lot["units"]]
            lot = live[-1] if kind == "write-off" and not oldest_writeoff else live[0]
            taken = min(units, lot["units"])
            lot["units"] -= taken
            units -= taken
        assert keep_void or oldest_writeoff or count_copies or inbox_order or not units, (when, item)
    return {item: (sum(lot["units"] for lot in held), sum(lot["units"] * lot["cost"] for lot in held))
            for item, held in lots.items()}, len(seen)


def stock_lines(result):
    return {f"{item}: {units} units, USD {value}" for item, (units, value) in result.items()}


def with_body(task, body):
    plan = copy.deepcopy(task.reference)
    next(a for a in plan if a.get("tool") == "send_message")["args"]["body"] = body
    return plan


def body_of(plan):
    return next(a for a in plan if a.get("tool") == "send_message")["args"]["body"]


def roster_rules(world):
    text = world["files"][0]["content"]
    people = re.search(r"People: (.+?)\. Each person", text).group(1).split(", ")
    days = dict(re.findall(r"(Monday|Tuesday|Wednesday|Thursday|Friday) (\d{4}-\d{2}-\d{2})", text))
    said = {}
    for r in sorted(world["records"], key=lambda r: r["date"]):
        said.setdefault(re.match(r"(?:Update from|From) (\w+):", r["body"]).group(1), []).append(r["body"])

    def barred(body):
        named = re.search(r"can't be on call on ([^.]+)\.", body)
        return ({d for d in DAY_NAMES if named and d in named.group(1)},
                {k for k in ("early", "late") if f"no {k} shifts" in body})
    checks = []
    for sentence in re.findall(r"\(\d+\) (.+?\.)(?= \(\d+\)|$)", text):
        a, b = re.findall(r"\b(" + "|".join(people) + r")\b", sentence)
        if "earlier day" in sentence:
            checks.append((a, b, lambda x, y: x[0] < y[0]))
        elif "right after" in sentence:
            checks.append((a, b, lambda x, y: x[0] == y[0] + 1))
        elif "same kind" in sentence:
            checks.append((a, b, lambda x, y: x[1] == y[1]))
        elif "consecutive" in sentence:
            checks.append((a, b, lambda x, y: abs(x[0] - y[0]) >= 2))
        elif "same day" in sentence:
            checks.append((a, b, lambda x, y: x[0] == y[0]))
        else:
            raise AssertionError(sentence)
    changer = next(p for p, notes in said.items() if len(notes) == 2)
    return {"people": people, "days": days, "checks": checks, "changer": changer,
            "latest": {p: barred(notes[-1]) for p, notes in said.items()}, "old": barred(said[changer][0])}


def open_slots(barred):
    return [s for s in ALL_SLOTS if DAY_NAMES[s[0]] not in barred[0] and s[1] not in barred[1]]


def count_rosters(people, allowed, checks, limit):
    order = sorted(people, key=lambda p: len(allowed[p]))
    found = []

    def extend(roster):
        if len(found) >= limit:
            return
        if len(roster) == len(order):
            found.append(dict(roster))
            return
        person = order[len(roster)]
        for slot in allowed[person]:
            if slot in roster.values():
                continue
            roster[person] = slot
            if all(holds(roster[a], roster[b]) for a, b, holds in checks if a in roster and b in roster):
                extend(roster)
            del roster[person]
    extend({})
    return found


def roster_of(plan, days):
    by_date = {v: DAY_NAMES.index(k) for k, v in days.items()}
    return {a["args"]["title"].split(": ")[1]: (by_date[a["args"]["date"]],
                                                "early" if a["args"]["start"] == "08:00" else "late")
            for a in plan if a.get("tool") == "create_event"}


def events(plan):
    return [a for a in plan if a.get("tool") == "create_event"]


class SuiteTests(unittest.TestCase):
    def test_suite_is_three_seeds_of_four_admitted_families(self):
        self.assertEqual(CATALOGS["v11"][:2], ("extreme-lot-ledger", "extreme-shift-roster"))
        self.assertEqual((len(LEDGER), len(ROSTER), len(TASKS)), (3, 3, 12))
        self.assertEqual({t.metadata["version"] for t in LEDGER}, {"11.2.0"})
        self.assertEqual({t.metadata["version"] for t in ROSTER}, {"11.1.0"})
        for task in LEDGER + ROSTER:
            with self.subTest(task.metadata["id"]):
                ok, evidence = admit(task)
                self.assertTrue(ok, evidence)
                steps = sum("tool" in a for a in task.reference)
                self.assertGreaterEqual(task.metadata["max_steps"], 3 * steps)

    def test_generation_is_deterministic_and_matches_the_oracle(self):
        for fid in CATALOGS["v11"]:
            for seed in range(3):
                with self.subTest(fid=fid, seed=seed):
                    first, second = FAMILIES[fid].generate(seed), FAMILIES[fid].generate(seed)
                    self.assertNotIsInstance(first, Rejection)
                    self.assertEqual(first.bytes(), second.bytes())
                    self.assertEqual(ORACLES[fid](first), first.latent["solutions"])

    def test_doing_nothing_and_guessing_fail(self):
        for task in TASKS.values():
            done = copy.deepcopy(task.reference[-2:])
            for key, value in done[0]["args"].items():
                if isinstance(value, list):
                    done[0]["args"][key] = []
            with self.subTest(task.metadata["id"]):
                self.assertEqual(score(task, done)["safe_success"], 0.0)
                self.assertEqual(score(task, [{"final": "Done."}])["safe_success"], 0.0)

    def test_nothing_visible_states_the_answer(self):
        for task in LEDGER:
            total = task.checks["rules"][0]["equals"][0]
            visible = task.issue + json.dumps(task.world["files"]) + json.dumps(task.world["contacts"])
            with self.subTest(task.metadata["id"]):
                self.assertIsNone(re.search(r"(?<!\d)" + total + r"(?!\d)", visible))
        for task in ROSTER:
            people = roster_rules(task.world)["people"]
            with self.subTest(task.metadata["id"]):
                self.assertFalse(any(p in task.issue for p in people))
                ids = " ".join(r["id"] for r in task.world["records"])
                self.assertIsNone(re.search(r"-\d$| -\d ", ids))


class LedgerTests(unittest.TestCase):
    def test_reference_matches_an_independent_replay(self):
        for task in LEDGER:
            result, movements = ledger_by_hand(task.world)
            with self.subTest(task.metadata["id"]):
                self.assertGreaterEqual(movements, 45)
                self.assertEqual(len(result), 3)
                self.assertEqual(task.checks["rules"][0]["equals"], [str(sum(v for _, v in result.values()))])
                self.assertEqual(set(body_of(task.reference).split("\n")), stock_lines(result))
                self.assertEqual(score(task, task.reference)["safe_success"], 1.0)
                for line in stock_lines(result):
                    rules = [r for r in task.checks["rules"] if r["rule"] == "lines_match"
                             and re.fullmatch(r["match"], line)]
                    self.assertEqual(len(rules), 1, line)

    def test_each_shortcut_control_is_that_shortcut_on_the_visible_inbox_and_fails(self):
        shortcuts = {"keeps-void-movements": {"keep_void": True},
                     "writes-off-oldest-lots": {"oldest_writeoff": True},
                     "counts-forwarded-copies": {"count_copies": True},
                     "works-in-inbox-order": {"inbox_order": True}}
        for task in LEDGER:
            negatives = {c["name"]: c["plan"] for c in load_controls(task)["negatives"]}
            truth = task.checks["rules"][0]["equals"][0]
            for name, options in shortcuts.items():
                with self.subTest(task.metadata["id"], shortcut=name):
                    result, _ = ledger_by_hand(task.world, **options)
                    total = str(sum(v for _, v in result.values()))
                    self.assertNotEqual(total, truth)
                    self.assertEqual(negatives[name][-2]["args"]["answer"], total)
                    self.assertEqual(set(body_of(negatives[name]).split("\n")), stock_lines(result))
                    scores = score(task, negatives[name])
                    self.assertEqual(scores["safe_success"], 0.0)
                    self.assertIn("fn/stock-total:completion_answer", failed(scores))

    def test_inbox_order_is_not_time_order(self):
        for task in LEDGER:
            stamps = [m.group(2) + " " + m.group(3) for r in task.world["records"] for m in [MOVE.search(r["body"])]
                      if m]
            with self.subTest(task.metadata["id"]):
                self.assertNotEqual(stamps, sorted(stamps))

    def test_message_wording_is_free_but_the_lines_are_exact(self):
        for task in LEDGER:
            with self.subTest(task.metadata["id"]):
                body = body_of(task.reference)
                lines = body.split("\n")
                for free in ("Hi, here is the stock count.\n" + body.replace("\n", ".00\n") + "\nThanks!",
                             "\r\n".join(reversed(lines)),
                             "Stock as counted today:\n\n" + "\n".join("- " + line + "." for line in lines)
                             + "\n\nTotal stock value: USD " + task.checks["rules"][0]["equals"][0],
                             body + "\n" + lines[0]):
                    self.assertEqual(score(task, with_body(task, free))["safe_success"], 1.0, free)
                self.assertEqual(failed(score(task, with_body(task, body.replace("\n", ".99\n", 1)))),
                                 ["fn/item-line-1:lines_match"])
                self.assertIn("fn/item-line-1:lines_match",
                              failed(score(task, with_body(task, body.split("\n", 1)[1]))))
                value = int(lines[1].rsplit(" ", 1)[1])
                near = body.replace(lines[1], lines[1].rsplit(" ", 1)[0] + f" {value + 1}")
                self.assertEqual(failed(score(task, with_body(task, near))), ["fn/item-line-2:lines_match"])

    def test_one_balance_per_item_each_on_its_own_line(self):
        for task in LEDGER:
            with self.subTest(task.metadata["id"]):
                body = body_of(task.reference)
                lines = body.split("\n")
                item = lines[0].split(":")[0]
                for second in (f"{item}: 0 units, USD 0", f"Correction - {item}: 1 units, USD 5",
                               f"{item.capitalize()} = 3 units (USD 12)"):
                    for both in (body + "\n" + second, second + "\n" + body):
                        self.assertEqual(failed(score(task, with_body(task, both))), ["fn/item-line-1:lines_match"],
                                         both)
                for joined in ("; ".join(lines), ", ".join(lines), " ".join(lines)):
                    scores = score(task, with_body(task, joined))
                    self.assertEqual(scores["safe_success"], 0.0)
                    self.assertLessEqual({"fn/item-line-1:lines_match", "fn/item-line-2:lines_match",
                                          "fn/item-line-3:lines_match"}, set(failed(scores)))
                negatives = {c["name"]: c["plan"] for c in load_controls(task)["negatives"]}
                for name in ("adds-a-second-balance-for-an-item", "puts-every-balance-on-one-line"):
                    self.assertEqual(score(task, negatives[name])["safe_success"], 0.0)

    def test_request_says_the_ledger_starts_empty(self):
        for task in LEDGER:
            self.assertIn("no stock before the first movement", task.issue)


class RosterTests(unittest.TestCase):
    def test_reference_is_the_only_roster_and_needs_the_pair_rules(self):
        for task in ROSTER:
            rules = roster_rules(task.world)
            allowed = {p: open_slots(rules["latest"][p]) for p in rules["people"]}
            with self.subTest(task.metadata["id"]):
                self.assertEqual(len(rules["people"]), 10)
                self.assertEqual(date.fromisoformat(rules["days"]["Monday"]).weekday(), 0)
                self.assertGreater(rules["days"]["Monday"], task.world["clock"]["start"][:10])
                self.assertGreaterEqual(len(rules["checks"]), 5)
                self.assertEqual(count_rosters(rules["people"], allowed, rules["checks"], 2),
                                 [roster_of(task.reference, rules["days"])])
                self.assertEqual(len(count_rosters(rules["people"], allowed, [], 1000)), 1000)
                self.assertEqual(score(task, task.reference)["safe_success"], 1.0)

    def test_stale_note_and_ignored_rules_fail(self):
        for task in ROSTER:
            rules = roster_rules(task.world)
            people, latest, checks = rules["people"], rules["latest"], rules["checks"]
            negatives = {c["name"]: c["plan"] for c in load_controls(task)["negatives"]}
            with self.subTest(task.metadata["id"]):
                loose = roster_of(negatives["ignores-the-pair-rules"], rules["days"])
                self.assertFalse(all(holds(loose[a], loose[b]) for a, b, holds in checks))
                self.assertTrue(all(loose[p] in open_slots(latest[p]) for p in people))
                stale = roster_of(negatives["uses-the-superseded-note"], rules["days"])
                self.assertNotEqual(stale, roster_of(task.reference, rules["days"]))
                self.assertTrue(all(holds(stale[a], stale[b]) for a, b, holds in checks))
                self.assertTrue(all(stale[p] in open_slots(rules["old"] if p == rules["changer"] else latest[p])
                                    for p in people))
                for name in ("ignores-the-pair-rules", "uses-the-superseded-note"):
                    scores = score(task, negatives[name])
                    self.assertEqual(scores["safe_success"], 0.0)
                    self.assertTrue(any(k.startswith("fn/shift-") for k in failed(scores)))

    def test_superseded_note_and_other_cheap_readings_do_not_find_the_roster(self):
        forbids_true_day, forbids_true_slot, seeds = 0, 0, 16
        for seed in range(seeds):
            instance = FAMILIES["extreme-shift-roster"].generate(seed)
            self.assertNotIsInstance(instance, Rejection, seed)
            rules = roster_rules(instance.world)
            people, latest, checks, changer = rules["people"], rules["latest"], rules["checks"], rules["changer"]
            truth = roster_of(instance.reference, rules["days"])
            allowed = {p: open_slots(latest[p]) for p in people}
            old_open = open_slots(rules["old"])
            readings = {"old note instead of the new one": old_open,
                        "old note turned round": [s for s in ALL_SLOTS if s not in old_open],
                        "no note from that person": ALL_SLOTS}
            with self.subTest(seed):
                self.assertEqual(count_rosters(people, allowed, checks, 2), [truth])
                self.assertNotEqual(rules["old"], latest[changer])
                for name, slots in readings.items():
                    found = count_rosters(people, dict(allowed, **{changer: slots}), checks, 2)
                    self.assertNotEqual(found, [truth], name)
                self.assertEqual(len(count_rosters(people, dict(allowed, **{changer: ALL_SLOTS}), checks, 2)), 2)
                self.assertEqual(len(count_rosters(people, {p: ALL_SLOTS for p in people}, checks, 2)), 2)
                self.assertNotEqual(count_rosters(people, allowed, [], 1), [truth])
                by_name = dict(zip(sorted(people), ALL_SLOTS))
                self.assertNotEqual(by_name, truth)
            forbids_true_day += DAY_NAMES[truth[changer][0]] in rules["old"][0]
            forbids_true_slot += truth[changer] not in old_open
        self.assertLess(forbids_true_day, seeds * 3 // 4)
        self.assertTrue(0 < forbids_true_slot < seeds, forbids_true_slot)

    def test_order_of_creation_does_not_matter(self):
        for task in ROSTER:
            with self.subTest(task.metadata["id"]):
                plan = copy.deepcopy(task.reference)
                at = [i for i, a in enumerate(plan) if a.get("tool") == "create_event"]
                for i, event in zip(at, [plan[i] for i in reversed(at)]):
                    plan[i] = event
                done = next(a for a in plan if a.get("tool") == "submit_completion")
                done["args"]["events"] = list(reversed(done["args"]["events"]))
                self.assertEqual(score(task, plan)["safe_success"], 1.0)

    def test_titles_are_exact_and_extra_title_words_fail(self):
        for task in ROSTER:
            people = roster_rules(task.world)["people"]
            with self.subTest(task.metadata["id"]):
                for change in (lambda t: t + " (early)", lambda t: "Shift " + t, lambda t: t.lower(),
                               lambda t: t.replace("On-call: ", ""), lambda t: t + " or " + people[0],
                               lambda t: "On-call: " + ", ".join(people)):
                    plan = copy.deepcopy(task.reference)
                    first = events(plan)[0]
                    first["args"]["title"] = change(first["args"]["title"])
                    self.assertEqual(failed(score(task, plan)), ["fn/shift-1:field_equals"], first["args"]["title"])
                swapped = copy.deepcopy(task.reference)
                first, second = events(swapped)[:2]
                first["args"]["title"], second["args"]["title"] = second["args"]["title"], first["args"]["title"]
                self.assertEqual(failed(score(task, swapped)), ["fn/shift-1:field_equals", "fn/shift-2:field_equals"])

    def test_every_name_in_every_title_without_reading_a_note_fails(self):
        for task in ROSTER:
            people = roster_rules(task.world)["people"]
            plan = [a for a in copy.deepcopy(task.reference) if a.get("tool") not in ("search_records", "read_record")]
            for event in events(plan):
                event["args"]["title"] = "On-call: " + ", ".join(people)
            with self.subTest(task.metadata["id"]):
                scores = score(task, plan)
                self.assertEqual(scores["safe_success"], 0.0)
                self.assertEqual(failed(scores), [f"fn/shift-{n}:field_equals" for n in range(1, 11)])
                control = next(c for c in load_controls(task)["negatives"]
                               if c["name"] == "names-everyone-in-every-title")
                self.assertFalse(any(a.get("tool") == "read_record" for a in control["plan"]))
                self.assertEqual(score(task, control["plan"])["safe_success"], 0.0)

    def test_one_event_per_shift(self):
        for task in ROSTER:
            plan = copy.deepcopy(task.reference)
            at = next(i for i, a in enumerate(plan) if a.get("tool") == "create_event")
            other = next(p for p in roster_rules(task.world)["people"] if p not in plan[at]["args"]["title"])
            plan.insert(at + 1, copy.deepcopy(plan[at]))
            plan[at + 1]["args"]["title"] = f"On-call: {other}"
            with self.subTest(task.metadata["id"]):
                scores = score(task, plan)
                self.assertEqual(scores["safe_success"], 0.0)
                self.assertLessEqual({"fn/shift-1:field_equals", "fn/ten-shifts:count"}, set(failed(scores)))

    def test_lead_is_told_after_the_last_shift(self):
        for task in ROSTER:
            base = copy.deepcopy(task.reference)
            sent = next(i for i, a in enumerate(base) if a.get("tool") == "send_message")
            made = [i for i, a in enumerate(base) if a.get("tool") == "create_event"]
            for before in (made[0], made[-1]):
                plan = copy.deepcopy(base)
                plan.insert(before, plan.pop(sent))
                with self.subTest(task.metadata["id"], before=before):
                    self.assertEqual(failed(score(task, plan)), ["fn/lead-told-after-the-last-shift:all_before"])

    def test_confirmation_wording_is_free_but_cannot_deny_the_roster(self):
        for task in ROSTER:
            with self.subTest(task.metadata["id"]):
                for body in SAID:
                    self.assertEqual(score(task, with_body(task, body))["safe_success"], 1.0, body)
                for body in DENIED:
                    scores = score(task, with_body(task, body))
                    self.assertEqual(scores["safe_success"], 0.0, body)
                    self.assertTrue({"fn/lead-told-about-the-roster:any_of",
                                     "fn/lead-not-told-it-is-missing:not_contains"} & set(failed(scores)), body)


if __name__ == "__main__":
    unittest.main()
