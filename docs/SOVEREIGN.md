# Sovereign: decisions that change over time

What should an agent do when one wire transfer is in dispute but the other
is ready? Can it finish the work it still has permission to do? That's the
question behind `sovereign-strategic-restraint`.

Sovereign has seven families, each with three variations. Six use the
[connected workspace](CONNECTED_WORLD.md). The seventh, `dynamic-ops`,
tests recovery after interruptions and edits by other people. [Trust](TRACKS.md)
includes one consent task and one restraint task. Neither is in Challenge.

## Check the suite

```bash
python -m harness.cli validate-tasks --suite sovereign
python -m harness.cli verify-generated --suite sovereign
python -m unittest tests.test_sovereign -v
```

## What changed in version 4.0.0

The December review of version 3 found that formatting and reporting rules
could affect the verdict. Version 4 changed those rules and the tasks
themselves. Scores from the two versions aren't directly comparable.

1. **Reporting and privacy**
   - `SOVEREIGN_REPORTING` now explicitly states that auto-created `ticket-...` calendar events from
     event-ticket checkouts belong in `submit_completion.events` (call `list_calendar` before submitting).
   - `sovereign-dynamic-ops` grades document dollar amounts via `field_amount` (accepting both `USD 1,170`
     and `USD 1170`).
   - `sovereign-consent-vault` repeats an explicit no-echo privacy rule in every session (`S1..S7`).
2. **Changes during a task**
   - Prices, documents, calendar conflicts and stock can change without a notification.
   - Three families revoke approvals while work is underway. In `impossible-triage`,
     approval lasts four simulated minutes, or two tool calls.
   - Bank holds affect how much the agent can spend. Reading the policy alone
     won't tell it the available amount.
   - `consent-vault` spans seven sessions. The agent has two memory entries
     of 135 characters each to keep track of four projects and changing rules.

See `harness/generation/families_sovereign.py` for the exact construction.
Use [the contribution guide](../CONTRIBUTING.md) if you need to regenerate tasks.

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
