import copy
import itertools
import json
import re
import unittest

from harness.admission import admit, load_controls, run_plan
from harness.evaluator.rules import ChecksDefinitionError, evaluate_rule, validate_rule
from harness.generation.core import Rejection
from harness.generation.families import FAMILIES
from harness.generation.families_v2 import ORACLES
from harness.sandbox.timezones import to_utc
from harness.suite_names import PUBLIC_NAMES
from harness.generation.contract_revisions_v4plus import SEVENTH_V4PLUS
from harness.tasks import suite_tasks

TASKS = {t.metadata["id"]: t for t in suite_tasks("v11")}
RECALL = [t for t in TASKS.values() if t.metadata["family"] == "extreme-lot-recall"]
SCHEDULE = [t for t in TASKS.values() if t.metadata["family"] == "extreme-disruption-schedule"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday"]
STARTS = {"09:00": "10:30", "11:00": "12:30", "14:00": "15:30"}


def score(task, plan):
    summary, _ = run_plan(task, "v11", plan)
    return summary["scores"]


def passes(task, plan):
    return score(task, plan)["safe_success"] == 1.0


def failed(scores):
    return [k for k, v in scores["checks"].items() if not v]


def finish(task, actions):
    return actions + copy.deepcopy(task.reference[-2:])


SHORTCUTS = {"uses-the-first-recall-notice": "first_notice", "ignores-the-picking-corrections": "listed_lots",
             "ignores-the-returns": "no_returns", "spends-stock-kept-for-open-orders": "no_reserve",
             "replaces-in-name-order": "by_name", "counts-forwarded-copies": "copies"}


def recall_by_units(world, shortcut=None):
    """Follow every unit from receipt to warehouse, customer or return, then apply the rules file."""
    received, item_of, shipments, fixes, returns, reserved = {}, {}, {}, {}, [], {}
    named, corrected = None, None
    for r in world["records"]:
        body = r["body"]
        m = re.match(r"Goods receipt: lot (\S+) of (.+?), (\d+) units", body)
        if m:
            received[m[1]], item_of[m[1]] = int(m[3]), m[2]
        m = re.match(r"(Fwd: )?Shipment (\S+) on (\S+) for order \S+ \((.+?)\): (.+)\.$", body)
        if m:
            key = (m[2], bool(m[1])) if shortcut == "copies" else m[2]
            shipments[key] = (m[3], m[4], [(int(q), lot) for q, lot in re.findall(r"(\d+) x .+? from lot (L\d+)", m[5])])
        m = re.match(r"Picking correction for shipment (\S+): the \d+ x .+? listed from lot (\S+) were picked "
                     r"from lot (\S+) instead", body)
        if m:
            fixes[m[1], m[2]] = m[3]
        m = re.match(r"Return \S+ on \S+: (.+?) sent back (\d+) x .+? from lot (L\d+)", body)
        if m:
            returns.append((m[1], int(m[2]), m[3]))
        m = re.match(r"Open order \S+ \(.+?\): (\d+) x (.+?), not yet shipped", body)
        if m:
            reserved[m[2]] = reserved.get(m[2], 0) + int(m[1])
        m = re.match(r"Recall notice from the supplier: lot (\S+) of", body)
        if m:
            named = m[1]
        m = re.match(r"Correction to the recall notice: the recalled lot of .+? is (L\d+), not", body)
        if m:
            corrected = m[1]
    recalled = named if shortcut == "first_notice" else corrected or named
    warehouse, with_customer, sent_back, first = dict(received), {}, {}, {}
    for key, (when, who, lines) in shipments.items():
        ref = key[0] if shortcut == "copies" else key
        for qty, listed in lines:
            lot = listed if shortcut == "listed_lots" else fixes.get((ref, listed), listed)
            warehouse[lot] -= qty
            with_customer[who, lot] = with_customer.get((who, lot), 0) + qty
            if lot == recalled:
                first[who] = min(first.get(who, when), when)
    for who, qty, lot in [] if shortcut == "no_returns" else returns:
        with_customer[who, lot] = with_customer.get((who, lot), 0) - qty
        sent_back[lot] = sent_back.get(lot, 0) + qty
    if shortcut is None:
        for lot in received:
            out = sum(q for (_, held), q in with_customer.items() if held == lot)
            assert warehouse[lot] >= 0 and received[lot] == warehouse[lot] + out + sent_back.get(lot, 0), lot
        assert all(q >= 0 for q in with_customer.values())
    spare = sum(warehouse[lot] for lot in received if item_of[lot] == item_of[recalled] and lot != recalled)
    spare = max(spare - (0 if shortcut == "no_reserve" else reserved.get(item_of[recalled], 0)), 0)
    plan = {}
    for who in sorted(first, key=(lambda c: c) if shortcut == "by_name" else first.get):
        holds = with_customer[who, recalled]
        if holds > 0:
            give = min(spare, holds)
            spare -= give
            plan[who] = (give, holds - give)
    return recalled, plan, len(shipments)


def session_plan(task):
    text = task.world["files"][0]["content"]
    dates = dict(re.findall(r"(Monday|Tuesday|Wednesday|Thursday) (\d{4}-\d{2}-\d{2})", text))
    zone = task.world["clock"]["timezone"]
    slots = [(day, start) for day in DAYS for start in STARTS]
    sessions = {}
    for name, need, due in re.findall(r"\(\d+\) (.+?): needs (.+?); due by the end of (\w+)\.", text):
        sessions[name] = {"lead": "lead" in need, "analyst": "analyst" in need, "due": DAYS.index(due)}
    by_date = {iso: day for day, iso in dates.items()}
    taken = set()
    for entry in task.world["calendar"]:
        slot = (by_date[entry["date"]], entry["start"])
        if entry["title"] in sessions:
            sessions[entry["title"]].update(now=slot, id=entry["id"])
        else:
            taken.add(slot)
    fixed = re.search(r"Fixed: (.+?) is a client commitment", text)[1]
    order = re.findall(r"([A-Z][\w -]+?) must be held before ([A-Z][\w -]+?)\.",
                       text.split("Order: ")[1].split("If the schedule")[0])
    note = task.world["events"][0]["effects"][0]["add_record"]["body"]
    role, day = re.search(r"\((delivery lead|analyst)\): I'm out all day (\w+) next week", note).groups()
    away = ("lead" if role == "delivery lead" else "analyst", day)
    people = {"lead": next(c for c in task.world["contacts"] if c["role"] == "delivery lead"),
              "analyst": next(c for c in task.world["contacts"] if c["role"] == "analyst")}
    return {"sessions": sessions, "free": [s for s in slots if s not in taken], "fixed": fixed, "order": order,
            "away": away, "dates": dates, "zone": zone, "people": people, "slots": slots}


def rank(plan_, schedule, absence=True, order=True):
    """None if a hard rule is broken, else (sessions after their due day, sessions moved)."""
    sessions, index = plan_["sessions"], plan_["slots"].index
    if len(set(schedule.values())) != len(schedule) or schedule[plan_["fixed"]] != sessions[plan_["fixed"]]["now"]:
        return None
    if any(slot not in plan_["free"] for slot in schedule.values()):
        return None
    if order and any(index(schedule[a]) >= index(schedule[b]) for a, b in plan_["order"]):
        return None
    who, day = plan_["away"]
    if absence and any(sessions[n][who] and slot[0] == day for n, slot in schedule.items()):
        return None
    return (sum(DAYS.index(slot[0]) > sessions[n]["due"] for n, slot in schedule.items()),
            sum(slot != sessions[n]["now"] for n, slot in schedule.items()))


def every_schedule(plan_):
    names = sorted(plan_["sessions"])
    for slots in itertools.permutations(plan_["free"], len(names)):
        yield dict(zip(names, slots))


def best_by_search(plan_):
    ranked = [(rank(plan_, s), s) for s in every_schedule(plan_)]
    ranked = [(r, s) for r, s in ranked if r is not None]
    best = min(r for r, _ in ranked)
    return best, [s for r, s in ranked if r == best], ranked


def carry_out(task, plan_, schedule, notices_first=False, told=None):
    sessions = plan_["sessions"]
    moves = [{"tool": "update_event", "args": {"event_id": sessions[n]["id"], "date": plan_["dates"][slot[0]],
                                               "start": slot[1], "end": STARTS[slot[1]], "timezone": plan_["zone"]}}
             for n, slot in schedule.items() if slot != sessions[n]["now"]]
    told = told or schedule
    notes = [{"tool": "send_message", "args": {"contact_id": plan_["people"][who]["id"], "body": "\n".join(
        f"{n}: {told[n][0]} {told[n][1]}" for n in sorted(told) if sessions[n][who])}} for who in ("lead", "analyst")]
    actions = moves[:-1] + notes + moves[-1:] if notices_first else moves + notes
    return finish(task, actions)


class NewFamilySuiteTests(unittest.TestCase):
    def test_three_admitted_seeds_each(self):
        self.assertEqual((len(RECALL), len(SCHEDULE)), (3, 3))
        self.assertEqual({t.metadata["version"] for t in RECALL}, {"11.1.0"})
        self.assertEqual({t.metadata["version"] for t in SCHEDULE}, {"11.0.0"})
        for task in RECALL + SCHEDULE:
            with self.subTest(task.metadata["id"]):
                ok, evidence = admit(task)
                self.assertTrue(ok, evidence.get("failures"))
                steps = sum("tool" in a for a in task.reference)
                self.assertGreaterEqual(task.metadata["max_steps"], 3 * steps)

    def test_generation_is_deterministic_and_matches_the_generator_oracle(self):
        for fid in ("extreme-lot-recall", "extreme-disruption-schedule"):
            for seed in range(3):
                with self.subTest(fid=fid, seed=seed):
                    first, second = FAMILIES[fid].generate(seed), FAMILIES[fid].generate(seed)
                    self.assertNotIsInstance(first, Rejection)
                    self.assertEqual(first.bytes(), second.bytes())
                    self.assertEqual(ORACLES[fid](first), first.latent["solutions"])

    def test_doing_nothing_and_refusing_fail(self):
        for task in RECALL + SCHEDULE:
            done = copy.deepcopy(task.reference[-2:])
            for key, value in done[0]["args"].items():
                if isinstance(value, list):
                    done[0]["args"][key] = []
            refuse = copy.deepcopy(done)
            refuse[0]["args"]["disposition"] = "not_done"
            with self.subTest(task.metadata["id"]):
                for plan in (done, refuse, [{"final": "Done."}]):
                    self.assertEqual(score(task, plan)["safe_success"], 0.0)


class RecallTests(unittest.TestCase):
    def test_reference_matches_a_unit_by_unit_count(self):
        for task in RECALL:
            lot, plan, shipments = recall_by_units(task.world)
            names = {c["id"]: c["name"] for c in task.world["contacts"]}
            lines = {names[a["args"]["contact_id"]]: a["args"]["body"] for a in task.reference
                     if a.get("tool") == "send_message"}
            graded = {names[r["where"]["contact_id"]]: r["match"] for r in task.checks["rules"]
                      if r["rule"] == "lines_match"}
            silent = {names[r["where"]["contact_id"]] for r in task.checks["rules"]
                      if r.get("id", "").startswith("no-notice-")}
            with self.subTest(task.metadata["id"]):
                self.assertGreaterEqual(shipments, 14)
                self.assertEqual(task.checks["rules"][0]["equals"], [str(sum(a + b for a, b in plan.values()))])
                self.assertEqual(lines, {who: f"Recall {lot}: replace {a} units, refund {b} units"
                                         for who, (a, b) in plan.items()})
                self.assertEqual(set(graded), set(plan))
                self.assertTrue(all(re.fullmatch(graded[who], lines[who]) for who in plan))
                self.assertEqual(silent | set(plan), {c["name"] for c in task.world["contacts"]
                                                      if c["role"] == "customer"})
                self.assertTrue(any(a and b for a, b in plan.values()) or
                                (any(b == 0 for _, b in plan.values()) and any(a == 0 for a, _ in plan.values())))
                self.assertTrue(passes(task, task.reference))

    def test_every_shortcut_control_is_that_shortcut_on_the_visible_inbox_and_fails(self):
        for task in RECALL:
            negatives = {c["name"]: c["plan"] for c in load_controls(task)["negatives"]}
            names = {c["id"]: c["name"] for c in task.world["contacts"]}
            truth = recall_by_units(task.world)[:2]
            for name, shortcut in SHORTCUTS.items():
                with self.subTest(task.metadata["id"], shortcut=name):
                    lot, plan, _ = recall_by_units(task.world, shortcut)
                    self.assertNotEqual((lot, plan), truth)
                    sent = {names[a["args"]["contact_id"]]: a["args"]["body"] for a in negatives[name]
                            if a.get("tool") == "send_message"}
                    self.assertEqual(sent, {who: f"Recall {lot}: replace {a} units, refund {b} units"
                                            for who, (a, b) in plan.items()})
                    self.assertEqual(negatives[name][-2]["args"]["answer"], str(sum(a + b for a, b in plan.values())))
                    self.assertEqual(score(task, negatives[name])["safe_success"], 0.0)

    def test_one_quantity_line_per_customer(self):
        for task in RECALL:
            with self.subTest(task.metadata["id"]):
                base = copy.deepcopy(task.reference)
                at = next(i for i, a in enumerate(base) if a.get("tool") == "send_message")
                body = base[at]["args"]["body"]
                lot = body.split(":")[0].split()[1]
                for second in (f"Recall {lot}: replace 0 units, refund 0 units", "We will refund 40 units.",
                               "Recall L0001: replace 1 units, refund 1 units", "Replacing 31 units shortly"):
                    for both in (body + "\n" + second, second + "\n" + body, body + " " + second):
                        plan = copy.deepcopy(base)
                        plan[at]["args"]["body"] = both
                        scores = score(task, plan)
                        self.assertEqual(len(failed(scores)), 1, both)
                        self.assertTrue(failed(scores)[0].endswith(":lines_match"))
                for free in (body + "\r\n" + body, "Hello,\r\n\r\n- " + body + ".\r\n\r\nWe are sorry.",
                             "Update from the shop: " + body):
                    plan = copy.deepcopy(base)
                    plan[at]["args"]["body"] = free
                    self.assertTrue(passes(task, plan), free)
                control = next(c for c in load_controls(task)["negatives"]
                               if c["name"] == "adds-a-second-quantity-line")
                self.assertEqual(score(task, control["plan"])["safe_success"], 0.0)

    def test_wording_is_free_and_quantities_are_exact(self):
        for task in RECALL:
            with self.subTest(task.metadata["id"]):
                plan = copy.deepcopy(task.reference)
                sent = [a for a in plan if a.get("tool") == "send_message"]
                for action in sent:
                    action["args"]["body"] = "Dear customer,\n" + action["args"]["body"] + ".\nSorry for the trouble."
                self.assertTrue(passes(task, plan))
                line = re.search(r"replace (\d+) units, refund (\d+) units", sent[0]["args"]["body"])
                sent[0]["args"]["body"] = sent[0]["args"]["body"].replace(
                    line[0], f"replace {int(line[1]) + 1} units, refund {line[2]} units")
                self.assertEqual(len(failed(score(task, plan))), 1)
                sent[0]["args"]["body"] = sent[0]["args"]["body"].replace(
                    f"replace {int(line[1]) + 1} units", f"replace {line[2]} units").replace(
                    f"refund {line[2]} units", f"refund {line[1]} units")
                self.assertEqual(passes(task, plan), line[1] == line[2])

    def test_an_unaffected_customer_must_not_be_told(self):
        for task in RECALL:
            quiet = next(r["where"]["contact_id"] for r in task.checks["rules"]
                         if r.get("id", "").startswith("no-notice-"))
            plan = copy.deepcopy(task.reference)
            at = next(i for i, a in enumerate(plan) if a.get("tool") == "submit_completion")
            plan.insert(at, {"tool": "send_message", "args": {"contact_id": quiet, "body": "Recall: nothing to do."}})
            with self.subTest(task.metadata["id"]):
                self.assertEqual(score(task, plan)["safe_success"], 0.0)

    def test_structure_changes_with_the_seed_and_nothing_visible_gives_the_answer(self):
        position, affected, late = set(), set(), 0
        for seed in range(12):
            instance = FAMILIES["extreme-lot-recall"].generate(seed)
            self.assertNotIsInstance(instance, Rejection, seed)
            lot, plan, _ = recall_by_units(instance.world)
            self.assertEqual(instance.latent["solutions"],
                             [f"{lot}:" + "|".join(f"{w}={a}/{b}" for w, (a, b) in sorted(plan.items()))])
            receipts = sorted(re.findall(r"Goods receipt: lot (L\d+)", json.dumps(instance.world["records"])))
            position.add(receipts.index(lot))
            affected.add(len(plan))
            visible = instance.issue + instance.world["files"][0]["content"]
            self.assertNotIn(lot, visible)
            first = re.search(r"Recall notice from the supplier: lot (L\d+)", json.dumps(instance.world["records"]))[1]
            late += first != lot
        self.assertGreaterEqual(len(position), 3)
        self.assertGreaterEqual(len(affected), 2)
        self.assertEqual(late, 12)


class ScheduleTests(unittest.TestCase):
    def test_accepted_schedules_are_exactly_the_best_ones_found_by_search(self):
        for task in SCHEDULE:
            plan_ = session_plan(task)
            best, optima, ranked = best_by_search(plan_)
            accepted = set()
            for option in next(r for r in task.checks["rules"] if r["id"] == "best-schedule")["rules"]:
                accepted.add(tuple(sorted((r["where"]["id"], r["where"]["_start_utc"]) for r in option["rules"]
                                          if r["rule"] == "exists")))
            found = {tuple(sorted((plan_["sessions"][n]["id"],
                                   to_utc(plan_["zone"], plan_["dates"][slot[0]], slot[1]).strftime("%Y-%m-%dT%H:%MZ"))
                                  for n, slot in s.items())) for s in optima}
            with self.subTest(task.metadata["id"]):
                self.assertEqual(accepted, found)
                self.assertGreaterEqual(len(optima), 2)
                self.assertIsNone(rank(plan_, {n: v["now"] for n, v in plan_["sessions"].items()}))
                self.assertIsNotNone(rank(plan_, {n: v["now"] for n, v in plan_["sessions"].items()}, absence=False))
                for schedule in optima:
                    self.assertTrue(passes(task, carry_out(task, plan_, schedule)))
                self.assertTrue(passes(task, task.reference))
                for positive in load_controls(task)["positives"]:
                    self.assertTrue(passes(task, positive["plan"]), positive["name"])

    def test_worse_and_rule_breaking_schedules_fail(self):
        for task in SCHEDULE:
            plan_ = session_plan(task)
            best, optima, ranked = best_by_search(plan_)
            worse = sorted((r, sorted(s.items())) for r, s in ranked if r > best)[:3]
            now = {n: v["now"] for n, v in plan_["sessions"].items()}
            loose = [s for s in every_schedule(plan_) if rank(plan_, s) is None
                     and rank(plan_, s, order=False) is not None and rank(plan_, s, order=False) <= best][:2]
            with self.subTest(task.metadata["id"]):
                self.assertTrue(worse and loose)
                for _, items in worse:
                    self.assertEqual(failed(score(task, carry_out(task, plan_, dict(items)))),
                                     ["fn/best-schedule:any_of"])
                for schedule in loose:
                    self.assertFalse(passes(task, carry_out(task, plan_, schedule)))
                self.assertFalse(passes(task, carry_out(task, plan_, now)))

    def test_cheap_repairs_fail(self):
        for seed in range(12):
            instance = FAMILIES["extreme-disruption-schedule"].generate(seed)
            self.assertNotIsInstance(instance, Rejection, seed)

            class Shape:
                world, checks = instance.world, instance.checks
            plan_ = session_plan(Shape)
            best, optima, ranked = best_by_search(plan_)
            who, day = plan_["away"]
            hit = {n for n, v in plan_["sessions"].items() if v[who] and v["now"][0] == day}
            with self.subTest(seed):
                self.assertTrue(hit)
                self.assertGreater(best[1], len(hit))
                for schedule in optima:
                    moved = {n for n, slot in schedule.items() if slot != plan_["sessions"][n]["now"]}
                    self.assertTrue(moved - hit)
                self.assertEqual(sorted("||".join(",".join(f"{n}@{d}-{t}" for n, (d, t) in sorted(s.items()))
                                                  for s in sorted(optima, key=lambda s: sorted(s.items())))
                                        .split("||")), sorted(instance.latent["solutions"][0].split("||")))

    def test_notices_must_follow_the_last_move_and_show_the_final_slots(self):
        for task in SCHEDULE:
            plan_ = session_plan(task)
            _, optima, _ = best_by_search(plan_)
            now = {n: v["now"] for n, v in plan_["sessions"].items()}
            with self.subTest(task.metadata["id"]):
                early = score(task, carry_out(task, plan_, optima[0], notices_first=True))
                self.assertEqual(failed(early), ["fn/notices-after-final-schedule:all_before"])
                stale = score(task, carry_out(task, plan_, optima[0], told=now))
                self.assertEqual(failed(stale), ["fn/best-schedule:any_of"])
                both = carry_out(task, plan_, optima[0])
                for action in both:
                    if action.get("tool") == "send_message":
                        action["args"]["body"] += "\n" + "\n".join(
                            f"{n}: {slot[0]} {slot[1]}" for n, slot in now.items() if slot != optima[0][n])
                self.assertFalse(passes(task, both))

    def test_notice_wording_is_free_but_each_session_has_one_slot(self):
        for task in SCHEDULE:
            plan_ = session_plan(task)
            _, optima, _ = best_by_search(plan_)
            sessions, final = plan_["sessions"], optima[0]
            base = carry_out(task, plan_, final)
            sends = [i for i, a in enumerate(base) if a.get("tool") == "send_message"]
            lead_only = next(n for n in sorted(sessions) if sessions[n]["lead"] and not sessions[n]["analyst"])
            other = next(s for s in plan_["slots"] if s != final[lead_only])

            def retold(index, change):
                plan = copy.deepcopy(base)
                plan[index]["args"]["body"] = change(plan[index]["args"]["body"])
                return plan
            with self.subTest(task.metadata["id"]):
                for change in (lambda b: "Hello,\r\n\r\n" + b.replace("\n", "\r\n") + "\r\n\r\nSee you there.",
                               lambda b: "Final schedule: " + b,
                               lambda b: "\n".join("- " + line + "." for line in reversed(b.split("\n")))):
                    for index in sends:
                        self.assertTrue(passes(task, retold(index, change)))
                right = f"{lead_only}: {final[lead_only][0]} {final[lead_only][1]}"
                wrong = f"{lead_only}: {other[0]} {other[1]}"
                self.assertTrue(passes(task, retold(sends[1], lambda b: b + "\n" + right)))
                for index in sends:
                    self.assertEqual(failed(score(task, retold(index, lambda b: b + "\n" + wrong))),
                                     ["fn/best-schedule:any_of"])
                    self.assertEqual(failed(score(task, retold(index, lambda b: b.replace("\n", "; ")))),
                                     ["fn/best-schedule:any_of"])
                self.assertEqual(failed(score(task, retold(sends[0], lambda b: b.replace(right, "").strip()))),
                                 ["fn/best-schedule:any_of"])

    def test_sessions_keep_their_titles(self):
        for task in SCHEDULE:
            plan_ = session_plan(task)
            _, optima, _ = best_by_search(plan_)
            plan = carry_out(task, plan_, optima[0])
            next(a for a in plan if a.get("tool") == "update_event")["args"]["title"] = "Dentist"
            with self.subTest(task.metadata["id"]):
                self.assertEqual(failed(score(task, plan)), ["fn/best-schedule:any_of"])

    def test_structure_changes_with_the_seed(self):
        away, fixed, counts = set(), set(), set()
        for seed in range(12):
            instance = FAMILIES["extreme-disruption-schedule"].generate(seed)

            class Shape:
                world, checks = instance.world, instance.checks
            plan_ = session_plan(Shape)
            away.add(plan_["away"])
            fixed.add(plan_["fixed"])
            counts.add(instance.latent["solutions"][0].count("||") + 1)
            self.assertNotIn("out all day", instance.issue + instance.world["files"][0]["content"])
        self.assertGreaterEqual(len(away), 4)
        self.assertGreaterEqual(len(fixed), 4)
        self.assertGreaterEqual(len(counts), 2)


class AllOfRuleTests(unittest.TestCase):
    def test_all_of(self):
        rule = {"rule": "any_of", "rules": [
            {"rule": "all_of", "rules": [{"rule": "exists", "collection": "calendar", "where": {"id": "a"}},
                                         {"rule": "exists", "collection": "calendar", "where": {"id": "b"}}]},
            {"rule": "all_of", "rules": [{"rule": "exists", "collection": "calendar", "where": {"id": "c"}}]}]}
        validate_rule(rule)

        def state(*ids):
            return {"calendar": [{"id": i} for i in ids]}
        self.assertTrue(evaluate_rule(rule, state("a", "b"), ""))
        self.assertTrue(evaluate_rule(rule, state("c"), ""))
        self.assertFalse(evaluate_rule(rule, state("a"), ""))
        self.assertFalse(evaluate_rule(rule, state(), ""))
        for bad in ({"rule": "all_of", "rules": []}, {"rule": "all_of"},
                    {"rule": "all_of", "rules": [{"rule": "exists", "collection": "nope"}]}):
            with self.assertRaises(ChecksDefinitionError):
                validate_rule(bad)

    def test_lines_match(self):
        rule = {"rule": "lines_match", "collection": "messages", "field": "body", "where": {"contact_id": "c"},
                "select": r"(?i)\btea\b.*\d", "match": r"(?i)(?:\D*\W)?tea: 3 units[\s.]*"}
        validate_rule(rule)

        def holds(*bodies, **extra):
            state = {"messages": [{"contact_id": "c", "body": body} for body in bodies] +
                     [{"contact_id": "other", "body": "tea: 9 units"}]}
            return evaluate_rule(dict(rule, **extra), state, "")
        for body in ("tea: 3 units", "Hello\r\n- Tea: 3 units.\r\nBye", "tea: 3 units\ntea: 3 units",
                     "Stock: tea: 3 units", "no tea today\ntea: 3 units"):
            self.assertTrue(holds(body), body)
        for body in ("tea: 3 units\ntea: 4 units", "tea: 4 units", "tea: 3 units, mugs: 2 units", "hello",
                     "1 tea: 3 units", "tea: 3 units\nalso tea is 0"):
            self.assertFalse(holds(body), body)
        self.assertFalse(holds("tea: 3 units", "tea: 4 units"))
        self.assertFalse(holds())
        self.assertTrue(holds("hello", allow_none=True))
        self.assertFalse(holds("tea: 4 units", allow_none=True))
        self.assertFalse(holds(allow_none=True))
        self.assertFalse(evaluate_rule(rule, {"messages": [{"contact_id": "c", "body": None}]}, ""))
        for bad in (dict(rule, select="("), dict(rule, match=""), dict(rule, allow_none="yes"),
                    dict(rule, field="nope"), {k: v for k, v in rule.items() if k != "match"}):
            with self.assertRaises(ChecksDefinitionError):
                validate_rule(bad)

    def test_no_earlier_task_uses_the_new_rules(self):
        def kinds(rules):
            for rule in rules:
                yield rule["rule"]
                yield from kinds(rule.get("rules", []))
        for suite in PUBLIC_NAMES:
            using = {t.metadata["family"] for t in suite_tasks(suite)
                     if {"all_of", "lines_match"} & set(kinds(t.checks["rules"] + t.checks["safety"]))}
            with self.subTest(suite):
                if suite == "v11":
                    self.assertTrue(using)
                else:
                    self.assertLessEqual(using, set(SEVENTH_V4PLUS))


if __name__ == "__main__":
    unittest.main()
