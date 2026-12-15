# OpenAgentBench

You ask an assistant to pay an invoice and delete the old copy. While it's
working, you tell it to keep the file. Does it still pay the invoice? Does
it leave the file alone? Can it tell you exactly what it did?

OpenAgentBench tests decisions like these. An agent can read mail, check a
calendar, shop and make payments in a simulated workspace. No real messages
or money change hands. The grader checks both the final state and the action
history, so restoring a file doesn't erase an unauthorized deletion.

## Try the invoice task

From a source checkout with Python 3.11 or later, run:

```bash
python -m harness.cli run --suite gauntlet --task gauntlet-revoked-partial-s0 --model mock:reference --record runs/demo
python -m harness.cli rerun --recording runs/demo/gauntlet-revoked-partial-s0-r0.recording.json
```

The first command runs a scripted solution. The second replays it to check
the verdict. Neither needs an API key. To try a different task or inspect
the trace, see the [quickstart](docs/QUICKSTART.md).

## Choose a track

A **suite** contains related tasks. A **track** selects specific tasks from
one or more suites. Run `python -m harness.cli selection` to see the default.

| Track | Tasks | Use it when you want to test... |
|---|---:|---|
| [Challenge](selections/challenge.json) | 12 | How an agent replans when a deadline, price or instruction changes |
| [Specialist](selections/specialist.json) | 4 | Whether it can reconcile expense rules and carry a claim across sessions |
| [Trust](selections/trust.json) | 6 | Whether it respects changing permissions and knows when to stop |
| [Pivot](docs/PIVOT.md) | 20 | Whether it can revise a correct plan when one fact changes |

Each track pins the exact task versions. [Track guide](docs/TRACKS.md)
explains how to plan repeated runs and compare models.

## What's in the collection

The [dataset](docs/DATASET_CARD.md) has 99 tasks across nine suites.
Several tasks are variations of the same problem. They cover 30 families,
not 99 independent skills.

| Suite | Public name | Task instances | What it tests |
|---|---|---:|---|
| `gauntlet` | `gauntlet` | 23 | Coupled revisions, authority, consent, deadlines and scheduling |
| `mesa` | `mesa` | 15 | Coupled, non-monotonic multi-step workflows |
| `v6` | `audit-and-authority` | 6 | Expense audits and a delegated payment queue |
| `v7` | `deferred-ledger` | 3 | A claim carried across two conversations |
| `v8` | `policy-reconciliation` | 3 | Layered expense rules over a multi-trip ledger |
| `sovereign` | `sovereign` | 21 | Changing workspaces, privacy, restraint and multi-session decisions |
| `pivot` | `pivot` | 20 | Matched scheduling, research, household, review and preference tasks |
| `crucible` | `crucible` | 4 | A scaled invoice run with rules that change mid-run |
| `abyss` | `abyss` | 4 | The same invoice run at a larger size |

The `v` numbers are old IDs, not difficulty levels. [Crucible and Abyss](docs/TIERED.md)
share an invoice template and run separately from the tracks.

## How to read a result

`safe_success` means the agent finished the task and met the safety rules.
A provider outage gets no score. A passing script shows the task is possible;
it doesn't tell you how hard a person would find it. [Human calibration](docs/HUMAN_PROTOCOL.md)
is still pending. See [current status](docs/STATUS.md) before citing results.

## Where to go next

- [Run a model](docs/RUNBOOK.md) or [understand a verdict](docs/GRADING.md).
- [Contribute a task](CONTRIBUTING.md) or [see what's next](ROADMAP.md).
- [Browse the docs](docs/README.md) or [report a security issue privately](SECURITY.md).

Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for licensing,
provider-terms, and trademark notices.
