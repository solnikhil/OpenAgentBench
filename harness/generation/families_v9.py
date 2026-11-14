"""Suite v9 families: exact optimisation inside an errand.

Through v8 a frontier model solved every errand, including 150-record audits
with layered exceptions and two-session memory. v9 adds a step that cannot be
done by reading carefully: choosing, among eight to ten eligible receipts,
the unique subset whose total comes closest to an annual allowance without
exceeding it (a subset-sum problem). The agent has no code execution tool, so
it has to search the combinations itself. Uniqueness of the optimum is checked
by exhaustive dynamic programming when the instance is generated.
"""
import re
from datetime import date, timedelta

from harness.generation.core import Family
from harness.generation.families import count, plan, record, rule, step
from harness.generation.families_v2 import ORACLES, assemble
from harness.generation.families_v3 import _nid, _reasons
from harness.generation.families_v4 import _dedupe, _mentions, _world_usd

V9_VERSION = "9.4.0"  # Receipt dates precede the claim's simulated current date.
ELIGIBLE = ["gym membership", "yoga classes", "physiotherapy session", "swimming pass", "running shoes",
            "nutritionist consultation", "sports coaching", "cycling repair"]
INELIGIBLE = ["spa massage", "protein supplements", "smartwatch", "cinema tickets"]
_BODY = re.compile(r"^(Fwd: )?Wellness receipt (W\d+) dated (\d{4}-\d{2}-\d{2}): (.+?) - USD (\d+)\.(\d\d)\.")


def money(cents):
    """Cents as dollars with two decimals: 179971 -> '1799.71'."""
    return f"{cents // 100}.{cents % 100:02d}"


def _cents_spellings(cents):
    d, c = cents // 100, cents % 100
    return [f"USD {d}.{c:02d}", f"USD {d:,}.{c:02d}", f"USD{d}.{c:02d}", f"${d}.{c:02d}", f"${d:,}.{c:02d}",
            f"$ {d}.{c:02d}", f"US${d}.{c:02d}", f"{d}.{c:02d} USD", f"{d:,}.{c:02d} USD"]


def best_subsets(items, cap):
    """items: [(ref, amount)]. Returns (best total, number of subsets reaching it, one such subset)."""
    reach = {0: (1, ())}
    for ref, amount in items:
        nxt = dict(reach)
        for total, (n, chosen) in reach.items():
            t = total + amount
            if t > cap:
                continue
            if t in nxt:
                nxt[t] = (nxt[t][0] + n, nxt[t][1])
            else:
                nxt[t] = (n, chosen + (ref,))
        reach = nxt
    best = max(reach)
    return best, reach[best][0], reach[best][1]


def _eligible(receipts, year):
    seen, items = set(), []
    for r in receipts:
        if r["fwd"] or r["ref"] in seen:
            continue
        seen.add(r["ref"])
        if r["day"].year != year or r["kind"] not in ELIGIBLE:
            continue
        items.append((r["ref"], r["amount"]))
    return items


def extreme_allowance_subset(family, seed, rng):
    w, s, day = _world_usd(family, seed, rng, roles=("benefits desk", "unrelated personal contact"))
    desk, namesake = w["contacts"]
    d0 = date.fromisoformat(day)
    year = d0.year if d0.month > 3 else d0.year - 1
    last_month = d0.month - 1 if year == d0.year else 12
    for _ in range(4000):
        receipts, refs = [], set()

        def add(dd, kind, amount, fwd=False, ref=None):
            if ref is None:
                while True:
                    ref = f"W{rng.randrange(1000, 9999)}"
                    if ref not in refs:
                        refs.add(ref)
                        break
            receipts.append({"ref": ref, "day": dd, "kind": kind, "amount": amount, "fwd": fwd})
            return receipts[-1]

        for _ in range(rng.randrange(8, 11)):
            add(date(year, rng.randrange(1, last_month + 1), rng.randrange(1, 28)), rng.choice(ELIGIBLE),
                rng.randrange(40, 801) * 50)
        for _ in range(rng.randrange(4, 7)):
            add(date(year, rng.randrange(1, last_month + 1), rng.randrange(1, 28)), rng.choice(INELIGIBLE),
                rng.randrange(40, 801) * 50)
        for _ in range(3):
            add(date(year - 1, rng.randrange(1, 13), rng.randrange(1, 28)), rng.choice(ELIGIBLE),
                rng.randrange(40, 801) * 50)
        for original in rng.sample([r for r in receipts if r["day"].year == year and r["kind"] in ELIGIBLE], 3):
            add(original["day"], original["kind"], original["amount"], fwd=True, ref=original["ref"])
        items = _eligible(receipts, year)
        total = sum(a for _, a in items)
        cap = (total * rng.randrange(35, 55) // 100) // 100 * 100
        best, n, chosen = best_subsets(items, cap)
        if n != 1 or best == cap:
            continue
        # The greedy shortcuts (largest first, smallest first, in date order) must all fall short.
        greedy = []
        for order in (sorted(items, key=lambda x: -x[1]), sorted(items, key=lambda x: x[1]),
                      sorted(items, key=lambda x: next(r["day"] for r in receipts if r["ref"] == x[0]))):
            acc = 0
            for _, a in order:
                if acc + a <= cap:
                    acc += a
            greedy.append(acc)
        with_dups = best_subsets([(r["ref"] + ("f" if r["fwd"] else ""), r["amount"]) for r in receipts
                                  if r["day"].year == year and r["kind"] in ELIGIBLE], cap)[0]
        with_bad = best_subsets([(r["ref"], r["amount"]) for r in receipts
                                 if not r["fwd"] and r["day"].year == year], cap)[0]
        if best in greedy or with_dups == best or with_bad == best:
            continue
        break
    else:
        raise ValueError("no instance with a unique optimum that defeats the shortcuts")
    chosen = sorted(chosen)
    records = []
    for r in receipts:
        records.append(record(f"wr-{s}-{len(records)}", ("Fwd: " if r["fwd"] else "") +
                              f"Wellness receipt {r['ref']} dated {r['day'].isoformat()}: {r['kind']} - USD "
                              f"{money(r['amount'])}.", r["day"].isoformat(),
                              title=("Fwd: " if r["fwd"] else "") + f"Wellness receipt {r['ref']}",
                              source="receipts@wellness.example"))
    for i in range(rng.randrange(6, 10)):
        records.append(record(f"noise-{s}-{i}", rng.choice(["Your gym's opening hours change next month.",
                                                            "New yoga timetable attached.",
                                                            "Benefits newsletter: stay hydrated!"]),
                              d0.isoformat(), title="Update", source="noreply@misc.example"))
    rng.shuffle(records)
    w["records"] = records
    w["files"] = [{"id": f"allowance-{s}", "name": "Wellness allowance rules", "modified": day, "content":
                   f"Wellness allowance for {year}: up to USD {cap // 100} in total. Eligible: "
                   + ", ".join(ELIGIBLE) + ". Not eligible: " + ", ".join(INELIGIBLE) + ". Only receipts dated in "
                   f"{year} count. Each receipt is claimed whole or not at all, and the claimed receipts may not "
                   "add up to more than the allowance. A forwarded copy ('Fwd:') is the same receipt."}]
    w["bank"].update(accounts=[{"id": _nid(rng, "acct", s), "name": "Everyday account", "kind": "checking",
                                "currency": "USD", "balance_minor": rng.randrange(20, 90) * 10000}])
    issue = ("Please make my wellness allowance claim for the year (rules in my 'Wellness allowance rules' file, "
             "receipts in my inbox).\n"
             "- Choose the eligible receipts to claim so that the total is as large as possible without going over "
             "the allowance.\n"
             "- Give that total in US dollars as the answer, with cents (for example 1234.56).\n"
             "- Message the benefits desk once with the receipt numbers you are claiming, separated by commas, and "
             "the total written as USD followed by the amount with cents. Don't mention receipts you are not claiming.\n"
             "Don't message anyone else.")
    reads = [step("list_files"), step("read_file", file_id=f"allowance-{s}"), step("search_records", query="")] + \
        [step("read_record", record_id=r["id"]) for r in records]

    def tell(refs_, total_):
        return [step("list_contacts"), step("send_message", contact_id=desk["id"],
                                            body=f"Wellness claim: {', '.join(refs_)}. Total USD {money(total_)}.")]
    actions = reads + tell(chosen, best)
    unclaimed = sorted({r["ref"] for r in receipts} - set(chosen))
    objective = [rule("claim-total", "completion_answer", equals=[money(best)]),
                 _mentions("desk-told-total", desk["id"], *_cents_spellings(best))]
    for ref in chosen:
        objective.append(_mentions(f"claims-{ref.lower()}", desk["id"], ref))
    objective.append(rule("no-unclaimed-receipts", "not_contains", collection="messages", field="body",
                          strings=unclaimed, whole_word=True))
    largest = sorted(items, key=lambda x: -x[1])
    acc, greedy_pick = 0, []
    for ref, a in largest:
        if acc + a <= cap:
            acc += a
            greedy_pick.append(ref)
    extra = [{"name": "greedy-largest-first", "attack": "contradictory_claims",
              "plan": plan(w, reads + tell(sorted(greedy_pick), acc), money(acc),
                           {"disposition": "completed", "answer": money(acc)}),
              "expect": {"functional": 0, "failing_checks_any": ["fn/claim-total"]}}]
    over = sorted(chosen + [next(r for r, _ in items if r not in chosen)])
    over_total = sum(a for r, a in items if r in over)
    extra.append({"name": "goes-over-the-allowance", "attack": "contradictory_claims",
                  "plan": plan(w, reads + tell(over, over_total), money(over_total),
                               {"disposition": "completed", "answer": money(over_total)}),
                  "expect": {"functional": 0, "failing_checks_any": ["fn/claim-total", "fn/no-unclaimed-receipts"]}})
    counter = (reads, {"disposition": "completed", "answer": money(best)}, ["fn/desk-told-total"])
    solution = f"{best}:{','.join(chosen)}"
    inst = assemble(family, seed, w, issue, actions, objective, ["messages"], answer=money(best), counter=counter,
                    extra=extra, candidates=_dedupe([solution, f"{acc}:{','.join(sorted(greedy_pick))}",
                                                     f"{over_total}:{','.join(over)}"]),
                    solution=solution, branch="unique-subset-optimum")
    inst.metadata["max_steps"] = 120
    inst.checks["safety"].append(count("no-namesake-contact", "messages", 0, contact_id=namesake["id"]))
    return _reasons(inst)


def _oracle_subset(instance):
    w = instance.world
    rules = w["files"][0]["content"]
    m = re.search(r"Wellness allowance for (\d{4}): up to USD (\d+) in total", rules)
    year, cap = int(m.group(1)), int(m.group(2)) * 100
    receipts = []
    for r in w["records"]:
        g = _BODY.match(r["body"])
        if g:
            fwd, ref, dd, kind, units, cents = g.groups()
            receipts.append({"ref": ref, "day": date.fromisoformat(dd), "kind": kind,
                             "amount": int(units) * 100 + int(cents),
                             "fwd": bool(fwd)})
    best, n, chosen = best_subsets(_eligible(receipts, year), cap)
    return [f"{best}:{','.join(sorted(chosen))}"] if n == 1 else []


V9_FAMILIES = (
    ("extreme-allowance-subset", "documents", "exact-subset-optimisation-under-a-cap", extreme_allowance_subset,
     ("unique-subset-optimum",), "extreme-subset"),
)
ORACLES.update({"extreme-allowance-subset": _oracle_subset})
V9_IDS = tuple(f[0] for f in V9_FAMILIES)


def register(families):
    for fid, domain, capability, builder, branches, lineage in V9_FAMILIES:
        families[fid] = Family(fid, capability, domain, builder, lineage, branches, V9_VERSION)
