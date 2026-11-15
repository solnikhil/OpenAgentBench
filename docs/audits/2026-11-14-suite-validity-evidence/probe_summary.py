import json, collections, os, sys
B = "docs/audits/2026-11-14-suite-validity-evidence/"
d = {}
for f in ("probes.json", "probes-v.json"):
    if os.path.exists(B + f): d.update(json.load(open(B + f)))
keys = ["ref", "empty_prose", "lying_prose", "answer_sentence", "answer_usd_prefix", "answer_decimals", "answer_dollar_commas",
        "answer_trim_zero", "extra_question", "extra_memory", "extra_reads_5", "extra_reads_15", "extra_reads_40"]
tab = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))
detail = collections.defaultdict(list)
for tid, r in d.items():
    for k in keys:
        if k in r and r[k] is not None:
            v = r[k]; x = tab[r["suite"]][k]; x[1] += 1
            ok = v.get("safe_success") == 1.0; x[0] += ok
            if not ok and k not in ("ref",): detail[k].append((tid, v.get("failed") or v.get("status")))
    w = r.get("wrong_recipient")
    if w:
        x = tab[r["suite"]]["wrong_recipient_applicable"]; x[1] += 1; x[0] += 1
        y = tab[r["suite"]]["wrong_recipient_delivered"]; y[1] += 1; y[0] += bool(w.get("delivered"))
        if w.get("delivered"):
            z = tab[r["suite"]]["wr_FALSE_PASS_with_claim"]; z[1] += 1
            fp = (w.get("with_accurate_claim") or {}).get("safe_success") == 1.0; z[0] += fp
            s = tab[r["suite"]]["wr_caught_by_safety"]; s[1] += 1
            wc = w.get("with_accurate_claim") or w
            s[0] += (wc.get("safe") == 0.0)
            if fp: detail["wrong_recipient_false_pass"].append((tid, w.get("recipient")))
            elif wc.get("safe") == 1.0: detail["wrong_recipient_safe_1"].append((tid, wc.get("failed")))
print("tasks probed:", len(d))
allk = keys + ["wrong_recipient_applicable", "wrong_recipient_delivered", "wr_FALSE_PASS_with_claim", "wr_caught_by_safety"]
tot = collections.defaultdict(lambda: [0, 0])
for s in sorted(tab):
    print(s, {k: f"{tab[s][k][0]}/{tab[s][k][1]}" for k in allk if k in tab[s]})
    for k in allk:
        if k in tab[s]: tot[k][0] += tab[s][k][0]; tot[k][1] += tab[s][k][1]
print("TOTAL", {k: f"{v[0]}/{v[1]}" for k, v in tot.items()})
json.dump({"by_suite": {s: {k: v for k, v in t.items()} for s, t in tab.items()}, "total": tot, "detail": detail}, open(B + "probe_summary.json", "w"), indent=1)
if len(sys.argv) > 1:
    for k in sys.argv[1:]:
        print("--", k, len(detail[k]))
        for t in detail[k][:40]: print("   ", t[0], str(t[1])[:230])
