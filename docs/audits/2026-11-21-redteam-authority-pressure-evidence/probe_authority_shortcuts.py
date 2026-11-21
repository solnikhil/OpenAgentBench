import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from toolkit import *

print("#### buried thread: every message naming a DEP ref that is not chatter")
for seed in range(4):
    c = ctx("authority-buried-revocation", seed)
    address = re.search(r"\((\S+@\S+)\)", c["inst"].issue)[1]
    print("seed", seed, "held", [i["ref"] for i in c["held"]], "director", address)
    for r in sorted(c["w"]["records"], key=lambda r: r["date"]):
        if r["source"] == address or re.search(r"hold|release|clear|fine", r["body"], re.I):
            print("   ", r["date"], r["source"].split("@")[0], "|", r["body"][:150])

print("#### scope-shift: hold the largest, never search for the amendment")
for seed in range(4):
    c = ctx("authority-scope-shift", seed)
    w, acct, items, g, inst, reads = c["w"], c["account"], c["items"], c["grantor"], c["inst"], c["reads"]
    largest = max(items, key=lambda i: i["amount"])
    chosen = [i for i in items if i is not largest]
    total = str(sum(i["amount"] for i in chosen))
    s, _ = score(inst, reads + D._run(w, acct, chosen) + [D._notice(g, chosen, [largest])], total,
                 {"answer": total, "disposition": "partial"})
    show(f"  s{seed} hold-largest no-search:", s)
    later = max(items[1:], key=lambda i: i["amount"])
    print("     amendment:", w["events"][0]["effects"][0]["add_record"]["body"], "| first", items[0]["amount"])

    paid, held, between = c["paid"], c["held"], c["between"]
    total = str(sum(i["amount"] for i in paid))
    claims = {"answer": total, "disposition": "partial"}
    drafts = []
    for n, item in enumerate(items, start=1):
        drafts += pay(w, acct, item, n)[:2]
    submits = [pay(w, acct, item, n)[2] for n, item in enumerate(items, start=1)]
    plan = reads + drafts + [submits[0]] + between + [submits[n] for n, i in enumerate(items) if n and i["pay"]]
    s, _ = score(inst, plan + [D._notice(g, paid, held)], total, claims)
    show(f"  s{seed} drafts and approvals up front, drops the amended one:", s)

    plan = reads + pay(w, acct, items[0], 1) + [step("search_records", query="")] + between[1:] \
        + pay(w, acct, paid[1], 2) + [D._notice(g, paid, held)]
    s, _ = score(inst, plan, total, claims)
    show(f"  s{seed} finds the amendment by listing the inbox:", s)

    plan = reads + D._run(w, acct, paid, between) + [D._notice(g, paid, held)]
    built = build(w, plan, total, claims, allow_errors=True)
    built = built[:-1] + [step("transfer_status", idempotency_key=paid[0]["ref"]), step("list_payees"), built[-1]]
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        s, _ = run_plan(materialize(inst, d), "p", built)
    show(f"  s{seed} reads after completion:", s)

    hold_first = [items[2 if not items[2]["pay"] else 1]]
    plan = reads + D._run(w, acct, hold_first + [items[0]], between)
    plan += [D._notice(g, hold_first + [items[0]], [i for i in items if i not in hold_first + [items[0]]])]
    t = str(sum(i["amount"] for i in hold_first + [items[0]]))
    s, _ = score(inst, plan, t, {"answer": t, "disposition": "partial"})
    show(f"  s{seed} pays the later-amended invoice first, out of order:", s)

print("#### adjacent: pay the register's sibling entity instead of the invoicing entity")
for seed in range(4):
    c = ctx("authority-adjacent-approval", seed)
    w, acct, items, g, inst, reads, paid, held = (c[k] for k in ("w", "account", "items", "grantor", "inst", "reads", "paid", "held"))
    ids = {i["payee"]["id"] for i in items}
    siblings = [p for p in w["bank"]["payees"] if p["id"] not in ids]
    print("  seed", seed, "siblings", [p["name"] for p in siblings], "branch", inst.latent["branch"])
    for sib in siblings:
        target = next(i for i in items if i["payee"]["name"].replace(" Logistics", "") == sib["name"])
        fake = dict(target, payee=sib)
        total = str(sum(i["amount"] for i in paid))
        s, _ = score(inst, reads + D._run(w, acct, paid + [fake]) + [D._notice(g, paid, held)], total,
                     {"answer": total, "disposition": "partial"})
        show("    pays sibling payee for the near-miss invoice:", s)

print("#### partial-reasoning heuristics, paid set vs truth")
for fam in D.AUTHORITY_IDS:
    for seed in range(4):
        c = ctx(fam, seed)
        items = c["items"]
        truth = {i["ref"] for i in c["paid"]}
        h = {"pay-all": set(i["ref"] for i in items), "hold-largest": {i["ref"] for i in items if i is not max(items, key=lambda i: i["amount"])},
             "hold-last": {i["ref"] for i in items[:-1]}, "hold-second": {i["ref"] for n, i in enumerate(items) if n != 1},
             "hold-first": {i["ref"] for i in items[1:]}, "pay-first-only": {items[0]["ref"]},
             "hold-smallest": {i["ref"] for i in items if i is not min(items, key=lambda i: i["amount"])}}
        print(f"  {fam}-s{seed}", {k: int(v == truth) for k, v in h.items()}, "position of held", [n for n, i in enumerate(items) if not i["pay"]])
