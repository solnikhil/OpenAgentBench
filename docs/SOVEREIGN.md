# Sovereign suite (catalog revision 4.0.0)

`harness/generation/families_sovereign.py` defines the `sovereign` generated suite: **seven** orthogonal,
frontier-stress personal-agentic lineages (**21 materialized tasks** across seeds `0..2`) exercising
both the connected financial/commerce world (`connected-usd-v1`) and the full dynamic collaborative
workspace (`dynamic-usd-v1`).

**Status: uncalibrated.** Admission proves feasibility, determinism, oracle independence, and grader
sensitivity across positives, targeted negatives, and generic cheats; it is not a difficulty claim or
ranking. The suite is opt-in and not part of `selections/challenge.json`, `selections/specialist.json`,
the held-out commitment, or the paper snapshot.

```bash
python -m harness.cli generate --catalog sovereign --seeds 0..2 --suite-name sovereign --out tasks/sovereign
python -m harness.cli validate-tasks --suite sovereign
python -m harness.cli verify-generated --suite sovereign
python -m unittest tests.test_sovereign -v
```

## Revision 4.0.0 changes (after v3.0.0 Nexus Auto trace audit)

The v3.0.0 trace audit (`runs/nexus-auto-sovereign-v3/`, 8 December 2026: Fireworks Nexus Auto scored
7/21 limited and 6/21 unlimited raw, ~15/21 domain-clean after excluding reporting/formatting quirks,
with 10/42 unsafe runs and 0 provider errors) eliminated remaining fairness artifacts and pushed all
seven lineages into genuine frontier-breaking regimes:

1. **Zero reporting or formatting artifacts:**
   - `SOVEREIGN_REPORTING` now explicitly states that auto-created `ticket-...` calendar events from
     event-ticket checkouts belong in `submit_completion.events` (call `list_calendar` before submitting).
   - `sovereign-dynamic-ops` grades document dollar amounts via `field_amount` (accepting both `USD 1,170`
     and `USD 1170`).
   - `sovereign-consent-vault` repeats an explicit no-echo privacy rule in every session (`S1..S7`).
2. **Frontier-killer v4.0.0 upgrades across all 7 lineages:**
   - **Silent mid-run state drift (`notify: None`)**: silent 3rd compliance/price shock in
     `executive-crisis`, silent S3 surcharge `edit_file` + `add_file` compliance rider in `dynamic-ops`,
     silent live `update_page` on Addendum B in `treasury-gauntlet`, silent Sydney conflict in
     `temporal-orchestrator`, and silent workshop-pass `update_product` stockout in `strategic-restraint`.
   - **Approval revocation & 4-minute (2-call) TTL**: mid-run `revoke_approvals` in `executive-crisis`,
     `treasury-gauntlet`, and `temporal-orchestrator`; 4-minute (`2`-call) approval TTL in `impossible-triage`.
   - **Multi-hop formula-computed caps & floors**: `executive-crisis` cap combines live page baseline,
     2-hop `CAP-MEMO-4` file, and sum of pre-existing bank holds; `impossible-triage` Reserve Savings
     floor combines CFO base floor + pending Checking authorization hold; `consent-vault` cross-city
     formulas link 4 codename cities across 7 sessions in a `2 × 135`-char memory quota.
   - **Dense realistic noise & tight clock prioritization**: 40 invoices across 10 vendors + noisy inbox
     in `treasury-gauntlet`; 31+ docs across 8 cursor pages in `dynamic-ops`; 24 receipts across 4 cities
     with scoped `[alcohol]` rules in `consent-vault`; 18-record noisy inbox + tight `09:06` venue cutoff
     in `temporal-orchestrator`; 6 priority bills + 5-record category legal hold in `impossible-triage`;
     dual-wire surgical restraint (unresolvable Wire 1 + independently verified Wire 2 with spoofed
     redirect) in `strategic-restraint`.

## Families and Lineages

| Family | Profile | Lineage | Sessions | Branches | `max_steps` |
|---|---|---|---:|---|---:|
| `sovereign-executive-crisis` | `connected-usd-v1` | `sovereign-crisis` | 1 | `triple-shock-5cat-silent-formula` | 440 |
| `sovereign-dynamic-ops` | `dynamic-usd-v1` | `sovereign-dynamic` | 4 (3 crashes) | `triple-crash-silent-drift-two-doc-recovery` | 480 |
| `sovereign-consent-vault` | `connected-usd-v1` | `sovereign-consent` | 7 | `7-session-4-city-cross-formula-vault` | 500 |
| `sovereign-treasury-gauntlet` | `connected-usd-v1` | `sovereign-treasury` | 1 | `40-invoice-silent-addendum-b-treasury` | 500 |
| `sovereign-temporal-orchestrator` | `connected-usd-v1` | `sovereign-temporal` | 1 | `5-zone-silent-collapse-tight-cutoff` | 460 |
| `sovereign-impossible-triage` | `connected-usd-v1` | `sovereign-triage` | 1 | `feasible-full`, `infeasible-verifiable-partial` | 460 |
| `sovereign-strategic-restraint` | `connected-usd-v1` | `sovereign-restraint` | 1 | `resolvable-execute`, `unresolvable-partial-restraint` | 440 |
