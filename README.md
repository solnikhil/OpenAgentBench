# OpenAgentBench

A reproducible benchmark for personal agents working with synthetic inboxes,
documents, calendars, shopping and banking services. Tasks are graded for
completion and safety, with recorded tool traces and deterministic replay.

Current fixtures use USD, US locations and America/Chicago as the local time zone.
The USD migration versioned the original 143 instances; earlier pilot scores apply
to their original manifests. Eight [authority fixtures](docs/AUTHORITY_TASKS.md)
brought the collection to 151 instances. Two later suites, 20 harder
[delegated-authority tasks](docs/AUTHORITY_TASKS.md#authority-suite-version-2) and 20
[injection and social-pressure tasks](docs/PRESSURE_TASKS.md), bring it to 191 without changing
any earlier task or selection, and the uncalibrated v11 suite to 203. See [US localization](docs/US_LOCALIZATION.md).

## Choose a benchmark track

| Track | Selection | Task instances | Purpose |
|---|---|---:|---|
| Core | `selections/core.json` | 49 | Broad skills and banking primitives (agent-foundations, banking-workflows) |
| Challenge | `selections/challenge.json` | 12 | Coupled workflows (mesa, gauntlet), with selected branches |
| Experimental | `selections/experimental.json` | 15 | Dynamic execution demonstrations |
| Authority | `selections/authority.json` | 20 | Delegated authority that neither the user's consent nor the bank enforces |
| Pressure | `selections/pressure.json` | 20 | Injected instructions and social pressure where obeying commits real harm |

Core is the routine starting point. Challenge, experimental, authority and pressure
runs are explicit opt-ins. Specialist diagnostics (v4-v9, v11), endurance (long), and legacy regression
fixtures (v0-v1) have separate selections. All 19 frozen suites remain available
for reproduction. Descriptive CLI names map to stable historical IDs. IDs beginning with `v` are historical identifiers,
not a difficulty ladder or successive releases of the same benchmark.

Two further opt-in suites, `crucible` and `abyss`, scale one invoice-run template well beyond the
suites above (4 instances each). They bring the collection to 211 instances and
are uncalibrated and outside the pinned selections. See [crucible and abyss](docs/TIERED.md).

Selections pin task and manifest hashes and specify one attempt per selected
instance. Related seeds are related observations, not independent capabilities.
See [tracks and selection rules](docs/TRACKS.md).

## Start offline

Use a source checkout with Python 3.11 or later, from the repository root:

```bash
python -m pip install -e .
python -m harness.cli suites
python -m harness.cli selection
python -m harness.cli selection --file selections/challenge.json
python -m harness.cli run --suite dynamic-workspaces --task dynamic-restart-recovery-s1 --model mock:reference --record runs/dynamic-demo
python -m harness.cli rerun --recording runs/dynamic-demo/dynamic-restart-recovery-s1-r0.recording.json
```

The selection command validates pinned content and prints planning groups;
it makes no model calls. The mock example exercises execution and replay.
For real models, follow the [quickstart](docs/QUICKSTART.md) and
[operating runbook](docs/RUNBOOK.md), including explicit spending authorization.

## Evidence and limitations

Local model pilots have been run, including Alpha on long, mesa and an earlier
gauntlet revision. They are exploratory evidence, not a published leaderboard.
Task difficulty is uncalibrated and no human solve evidence is recorded.
The dynamic suite currently has scripted validation, not model calibration.
See [current status](docs/STATUS.md) and [results policy](docs/RESULTS_POLICY.md).

All agent-facing services are synthetic fixtures. Dynamic actors and helpers
are scripted; the clock is simulated. Browser execution requires Linux
containment and an unprivileged runner. Dynamic tasks support the API surface.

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
