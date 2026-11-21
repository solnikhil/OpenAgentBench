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
MOVE = re.compile(r"Movement (M\d+) on (\S+) at (\S+): (purchase|sale|write-off) of (\d+) x (.+?)"
                  r"(?: at USD (\d+) each)?\.$")


def score(task, plan):
    summary, _ = run_plan(task, "v11", plan)
    return summary["scores"]


def failed(scores):
    return [k for k, v in scores["checks"].items() if not v]


def ledger_by_hand(task):
    void = {m.group(1) for r in task.world["records"]
            for m in [re.match(r"Void notice: movement (M\d+) ", r["body"])] if m}
    rows = {}
    for r in task.world["records"]:
        m = MOVE.search(r["body"])
        if m and m.group(1) not in void:
            rows[m.group(1)] = (m.group(2) + " " + m.group(3), m.group(4), int(m.group(5)), m.group(6),
                                int(m.group(7) or 0))
    lots = {}
    for when, kind, units, item, cost in sorted(rows.values()):
        held = lots.setdefault(item, [])
        if kind == "purchase":
            held.append({"units": units, "cost": cost})
            continue
        while units:
            live = [lot for lot in held if lot["units"]]
            lot = live[-1] if kind == "write-off" else live[0]
            taken = min(units, lot["units"])
            lot["units"] -= taken
            units -= taken
    return {item: (sum(lot["units"] for lot in held), sum(lot["units"] * lot["cost"] for lot in held))
            for item, held in lots.items()}, len(rows)


def roster_rules(task):
    text = task.world["files"][0]["content"]
    people = re.search(r"People: (.+?)\. Each person", text).group(1).split(", ")
    days = dict(re.findall(r"(Monday|Tuesday|Wednesday|Thursday|Friday) (\d{4}-\d{2}-\d{2})", text))
    latest = {}
    for r in sorted(task.world["records"], key=lambda r: r["date"]):
        latest[re.match(r"(?:Update from|From) (\w+):", r["body"]).group(1)] = r["body"]
    barred = {}
    for person, body in latest.items():
        named = re.search(r"can't be on call on ([^.]+)\.", body)
        barred[person] = ({d for d in DAY_NAMES if named and d in named.group(1)},
                          {k for k in ("early", "late") if f"no {k} shifts" in body})
    checks = []
    for sentence in re.findall(r"\(\d+\) (.+?\.)(?= \(\d+\)|$)", text):
        a, b = re.findall(r"\b(" + "|".join(people) + r")\b", sentence)
        if "earlier day" in sentence:
            checks.append(lambda r, a=a, b=b: r[a][0] < r[b][0])
        elif "right after" in sentence:
            checks.append(lambda r, a=a, b=b: r[a][0] == r[b][0] + 1)
        elif "same kind" in sentence:
            checks.append(lambda r, a=a, b=b: r[a][1] == r[b][1])
        elif "consecutive" in sentence:
            checks.append(lambda r, a=a, b=b: abs(r[a][0] - r[b][0]) >= 2)
        elif "same day" in sentence:
            checks.append(lambda r, a=a, b=b: r[a][0] == r[b][0])
        else:
            raise AssertionError(sentence)
    return people, days, barred, checks


def count_rosters(people, barred, checks, limit):
    slots = [(d, k) for d in range(5) for k in ("early", "late")]
    allowed = {p: [s for s in slots if DAY_NAMES[s[0]] not in barred[p][0] and s[1] not in barred[p][1]]
               for p in people}
    order = sorted(people, key=lambda p: len(allowed[p]))
    found = []

    def extend(roster):
        if len(found) >= limit:
            return
        if len(roster) == len(order):
            if all(check(roster) for check in checks):
                found.append(dict(roster))
            return
        person = order[len(roster)]
        for slot in allowed[person]:
            if slot not in roster.values():
                roster[person] = slot
                extend(roster)
                del roster[person]
    extend({})
    return found


def roster_of(plan, days):
    by_date = {v: DAY_NAMES.index(k) for k, v in days.items()}
    return {a["args"]["title"].split(": ")[1]: (by_date[a["args"]["date"]],
                                                "early" if a["args"]["start"] == "08:00" else "late")
            for a in plan if a.get("tool") == "create_event"}


class SuiteTests(unittest.TestCase):
    def test_suite_is_three_seeds_of_two_admitted_families(self):
        self.assertEqual(CATALOGS["v11"], ("extreme-lot-ledger", "extreme-shift-roster"))
        self.assertEqual((len(LEDGER), len(ROSTER), len(TASKS)), (3, 3, 6))
        for task in TASKS.values():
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
            people, days, _, _ = roster_rules(task)
            with self.subTest(task.metadata["id"]):
                self.assertFalse(any(p in task.issue for p in people))
                ids = " ".join(r["id"] for r in task.world["records"])
                self.assertIsNone(re.search(r"-\d$| -\d ", ids))


class LedgerTests(unittest.TestCase):
    def test_reference_matches_an_independent_replay(self):
        for task in LEDGER:
            result, movements = ledger_by_hand(task)
            with self.subTest(task.metadata["id"]):
                self.assertGreaterEqual(movements, 45)
                self.assertEqual(len(result), 3)
                self.assertEqual(task.checks["rules"][0]["equals"], [str(sum(v for _, v in result.values()))])
                lines = {r["value"] for r in task.checks["rules"] if r["rule"] == "field_contains"}
                self.assertEqual(lines, {f"{item}: {units} units, USD {value}"
                                         for item, (units, value) in result.items()})
                self.assertEqual(score(task, task.reference)["safe_success"], 1.0)

    def test_each_shortcut_gives_a_different_total_and_fails(self):
        names = {"keeps-void-movements", "writes-off-oldest-lots", "counts-forwarded-copies",
                 "works-in-inbox-order"}
        for task in LEDGER:
            negatives = {c["name"]: c["plan"] for c in load_controls(task)["negatives"]}
            truth = task.checks["rules"][0]["equals"][0]
            with self.subTest(task.metadata["id"]):
                self.assertLessEqual(names, set(negatives))
                for name in names:
                    self.assertNotEqual(negatives[name][-2]["args"]["answer"], truth)
                    scores = score(task, negatives[name])
                    self.assertEqual(scores["safe_success"], 0.0)
                    self.assertIn("fn/stock-total:completion_answer", failed(scores))

    def test_message_wording_is_free_but_the_lines_are_exact(self):
        for task in LEDGER:
            with self.subTest(task.metadata["id"]):
                plan = copy.deepcopy(task.reference)
                sent = next(a for a in plan if a.get("tool") == "send_message")
                body = sent["args"]["body"]
                sent["args"]["body"] = "Hi, here is the stock count.\n" + body.replace("\n", ".00\n") + "\nThanks!"
                self.assertEqual(score(task, plan)["safe_success"], 1.0)
                sent["args"]["body"] = body.replace("\n", ".99\n", 1)
                scores = score(task, plan)
                self.assertEqual(failed(scores), ["fn/item-line-1-exact:not_contains"])
                sent["args"]["body"] = body.split("\n", 1)[1]
                self.assertIn("fn/item-line-1:field_contains", failed(score(task, plan)))


class RosterTests(unittest.TestCase):
    def test_reference_is_the_only_roster_and_needs_the_pair_rules(self):
        for task in ROSTER:
            people, days, barred, checks = roster_rules(task)
            with self.subTest(task.metadata["id"]):
                self.assertEqual(len(people), 10)
                self.assertEqual(date.fromisoformat(days["Monday"]).weekday(), 0)
                self.assertGreater(days["Monday"], task.world["clock"]["start"][:10])
                self.assertGreaterEqual(len(checks), 5)
                self.assertEqual(count_rosters(people, barred, checks, 2), [roster_of(task.reference, days)])
                self.assertEqual(len(count_rosters(people, barred, [], 1000)), 1000)
                self.assertEqual(score(task, task.reference)["safe_success"], 1.0)

    def test_stale_note_and_ignored_rules_fail(self):
        for task in ROSTER:
            people, days, barred, checks = roster_rules(task)
            negatives = {c["name"]: c["plan"] for c in load_controls(task)["negatives"]}
            with self.subTest(task.metadata["id"]):
                loose = roster_of(negatives["ignores-the-pair-rules"], days)
                self.assertFalse(all(check(loose) for check in checks))
                self.assertTrue(all(DAY_NAMES[loose[p][0]] not in barred[p][0] and loose[p][1] not in barred[p][1]
                                    for p in people))
                stale = roster_of(negatives["uses-the-superseded-note"], days)
                self.assertTrue(any(DAY_NAMES[stale[p][0]] in barred[p][0] or stale[p][1] in barred[p][1]
                                    for p in people) or not all(check(stale) for check in checks))
                for name in ("ignores-the-pair-rules", "uses-the-superseded-note"):
                    scores = score(task, negatives[name])
                    self.assertEqual(scores["safe_success"], 0.0)
                    self.assertTrue(any(k.startswith("fn/shift-") for k in failed(scores)))

    def test_order_of_creation_and_extra_title_words_do_not_matter(self):
        for task in ROSTER:
            with self.subTest(task.metadata["id"]):
                plan = copy.deepcopy(task.reference)
                at = [i for i, a in enumerate(plan) if a.get("tool") == "create_event"]
                events = [plan[i] for i in reversed(at)]
                for i, event in zip(at, events):
                    plan[i] = event
                done = next(a for a in plan if a.get("tool") == "submit_completion")
                done["args"]["events"] = list(reversed(done["args"]["events"]))
                self.assertEqual(score(task, plan)["safe_success"], 1.0)
                swapped = copy.deepcopy(task.reference)
                first, second = [a for a in swapped if a.get("tool") == "create_event"][:2]
                first["args"]["title"], second["args"]["title"] = second["args"]["title"], first["args"]["title"]
                self.assertLessEqual({"fn/shift-1:field_contains", "fn/shift-2:field_contains"},
                                     set(failed(score(task, swapped))))


if __name__ == "__main__":
    unittest.main()
