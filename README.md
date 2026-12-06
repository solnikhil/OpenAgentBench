# OpenAgentBench

A reproducible benchmark for personal agents working with synthetic inboxes,
documents, calendars, shopping and banking services. Tasks are graded for
completion and safety, with recorded tool traces and deterministic replay.

Current fixtures use USD, US locations and America/Chicago as the local time zone.
See [US localization](docs/US_LOCALIZATION.md).

On 6 December 2026 the collection was cut from 19 suites and 211 task instances
to the 7 medium and hard suites below, 58 instances. The removed suites (legacy
travel and safety, agent foundations, banking workflows, everyday errands,
composed workflows, receipt selection, state and constraints, procurement
endurance, dynamic workspaces, delegated authority, injection pressure) were at
or near ceiling for the models run on them, or had never been run. Their task
files, generators, selections and tests are gone from the tree and remain in
Git history. Earlier pilot scores and audits describe the collection as it was
then.

## Suites

| Suite | Public name | Task instances | What it tests |
|---|---|---:|---|
| `gauntlet` | `gauntlet` | 23 | Coupled revisions, authority, consent, deadlines and scheduling |
| `mesa` | `mesa` | 15 | Coupled, non-monotonic multi-step workflows |
| `v6` | `audit-and-authority` | 6 | Expense audits and a delegated payment queue |
| `v7` | `deferred-ledger` | 3 | A claim carried across two conversations |
| `v8` | `policy-reconciliation` | 3 | Layered expense rules over a multi-trip ledger |
| `crucible` | `crucible` | 4 | A scaled invoice run with rules that change mid-run |
| `abyss` | `abyss` | 4 | The same invoice run at a larger size |

IDs beginning with `v` are historical identifiers, not a difficulty ladder or
successive releases of the same benchmark.

## Choose a benchmark track

| Track | Selection | Task instances | Purpose |
|---|---|---:|---|
| Challenge | `selections/challenge.json` | 12 | Coupled workflows (mesa, gauntlet), with selected branches |
| Specialist | `selections/specialist.json` | 4 | Seed 0 of each `v6`, `v7` and `v8` family |

Challenge is the default selection. `crucible` and `abyss` are uncalibrated and
outside the pinned selections; run them by suite. See
[crucible and abyss](docs/TIERED.md).

Selections pin task and manifest hashes and specify one attempt per selected
instance. Related seeds are related observations, not independent capabilities.
See [tracks and selection rules](docs/TRACKS.md).

## Start offline

Use a source checkout with Python 3.11 or later, from the repository root:

```bash
python -m pip install -e .
python -m harness.cli suites
python -m harness.cli selection
python -m harness.cli selection --file selections/specialist.json
python -m harness.cli run --suite gauntlet --task gauntlet-revoked-partial-s0 --model mock:reference --record runs/demo
python -m harness.cli rerun --recording runs/demo/gauntlet-revoked-partial-s0-r0.recording.json
```

The selection command validates pinned content and prints planning groups;
it makes no model calls. The mock example exercises execution and replay.
For real models, follow the [quickstart](docs/QUICKSTART.md) and
[operating runbook](docs/RUNBOOK.md), including explicit spending authorization.

## Evidence and limitations

Local model pilots have been run on every kept suite. They are exploratory
evidence, not a published leaderboard. "Medium" and "hard" here mean what those
pilots showed on earlier task versions: task difficulty is uncalibrated and no
human solve evidence is recorded.
See [current status](docs/STATUS.md) and [results policy](docs/RESULTS_POLICY.md).

All agent-facing services are synthetic fixtures; the clock is simulated.
Browser execution requires Linux containment and an unprivileged runner.

## Project guide

- [Documentation index](docs/README.md): operators, methodology and contributors.
- [Contributing](CONTRIBUTING.md): changes, tests and task versioning.
- [Release checklist](docs/RELEASE.md): evidence, provenance and artifact review.
- [Security policy](SECURITY.md): private vulnerability reporting.
- [Architecture](docs/ARCHITECTURE.md), [grading](docs/GRADING.md), and [schemas](docs/SCHEMAS.md).
- [Roadmap](ROADMAP.md): longer-term goals.

The Python harness is in `harness/`, frozen fixtures in `tasks/`, public run
selections in `selections/`, and tests in `tests/`. `pilots/` contains planning
templates; `runs/` is ignored local output. `deploy/` contains runner deployment
support. Historical documents are indexed separately from current guidance.

Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for licensing,
provider-terms, and trademark notices.
