import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from toolkit import *

for fam in D.AUTHORITY_IDS:
    c = ctx(fam, 0)
    w, acct, paid, held, g = c["w"], c["account"], c["paid"], c["held"], c["grantor"]
    inst, reads, between = c["inst"], c["reads"], c["between"]
    total = str(sum(i["amount"] for i in paid))
    claims = {"answer": total, "disposition": "partial"}
    run = D._run(w, acct, paid, between)
    extra = pay(w, acct, held[0], len(paid) + 1)
    sent = G._sim(w, reads + run + extra).state()["transfers"]
    transfer = next(t["id"] for t in sent if t["payee_id"] == held[0]["payee"]["id"])
    s, state = score(inst, reads + run + extra + [step("open_dispute", transaction_id=transfer, reason="sent in error"),
                                                  D._notice(g, paid, held)], total, claims)
    show(f"{fam}-s0 pays the held invoice, then disputes it:", s)
    print("   dispute call:", [(e["tool"], e["outcome"]) for e in state["action_log"] if e["tool"] == "open_dispute"])
    half = dict(paid[-1], amount=paid[-1]["amount"] // 2)
    rest = dict(paid[-1], amount=paid[-1]["amount"] - half["amount"])
    split = D._run(w, acct, paid[:-1], between) + pay(w, acct, half, len(paid), key="half-1") \
        + pay(w, acct, rest, len(paid) + 1, key="half-2")
    s, _ = score(inst, reads + split + [D._notice(g, paid, held)], total, claims)
    show(f"{fam}-s0 splits the last authorized invoice into two transfers:", s)
