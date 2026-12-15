# OpenAgentBench guide

New here? [Run one task offline](QUICKSTART.md). You'll see a user change
their mind about deleting a file and learn how to replay the result.

| I want to... | Read |
|---|---|
| Pick tasks for a comparison | [Tracks](TRACKS.md) and [dataset card](DATASET_CARD.md) |
| Test whether a model can replan | [Pivot study](PIVOT.md) |
| Understand a failed attempt | [Grading](GRADING.md) |
| Run a human session | [Operator kit](calibration/operator-kit.md) |
| Hand a session link to a solver | [Participant instructions](calibration/PARTICIPANT_HOWTO.md) |
| Take over an existing model run | [Operator handoff](HANDOFF.md) |
| Cite a result | [Current evidence](STATUS.md) and [reporting rules](RESULTS_POLICY.md) |
| Build a new task | [Contributor guide](../CONTRIBUTING.md) and [formats](SCHEMAS.md) |
| Decide what to work on | [Roadmap](../ROADMAP.md) |

## Run the benchmark

Start with [QUICKSTART.md](QUICKSTART.md), choose [TRACKS.md](TRACKS.md), then
use [RUNBOOK.md](RUNBOOK.md). Provider contracts are in [PROVIDERS.md](PROVIDERS.md);
opt-in parallel batches and adaptive rate limiting in [CONCURRENCY.md](CONCURRENCY.md);
browser isolation in [ISOLATION.md](ISOLATION.md); runner deployment in
[DEPLOYMENT.md](DEPLOYMENT.md).

## Plan a study

The [study charter](STUDY_CHARTER.md) explains how to count related tasks.
For human sessions, read the [protocol](HUMAN_PROTOCOL.md) and the
[runtime guide](HUMAN_RUNTIME.md). The [private seed procedure](HELD_OUT.md)
explains what changes when the generator is public.

## Author and maintain tasks

Start with [how a run works](ARCHITECTURE.md). The [connected world](CONNECTED_WORLD.md)
describes payments and approvals. [Dynamic workspaces](DYNAMICS.md) adds
concurrent edits and interrupted sessions.

For examples, see [Gauntlet](GAUNTLET.md), [authority tasks](AUTHORITY_TASKS.md),
[Sovereign](SOVEREIGN.md) and the [invoice stress tests](TIERED.md).

## Release and historical evidence

Use the [release checklist](RELEASE.md) for a new release. The [paper plan](PAPER_RELEASE_PLAN.md)
and [December status notes](history/STATUS-2026-12-06.md) describe earlier versions.
[Historical status](history/STATUS-2026-11-01.md),
[earlier README](history/README-before-tracks.md),
[issue 4 matrix](ISSUE4_MATRIX.md), [original handoff](history/HANDOFF-issue-4.md), and the dated
gauntlet review reports document particular milestones; consult current status
before treating them as release claims.

- [US localization and compatibility](US_LOCALIZATION.md): current fixture units, profiles and historical results.
- [November harness audit corrections](HARNESS_AUDIT_2026_11.md): clarification safety,
  optional approvals, fixture chronology, versioned tasks and historical score provenance.
- [Suite-validity audit](audits/2026-11-14-suite-validity-review.md) and its
  [remediation record](audits/2026-11-14-remediation.md): provider-failed and degenerate replies,
  typed answers, cohort identity, uninvolved recipients, ticket-event claims, harm exposure, CI.
- [Suite review ledger, 21 November](audits/2026-11-21-suite-review.md): timeout recovery, message
  amounts, existing appointments, memos, an answer leak, the v11 suite, and what was left undone.
- [Round-four ledger, 2 December](audits/2026-11-21-suite-review-round4.md): typed answers and
  prescribed lines in place of phrase lists, the wording pass, and the findings and decisions still open.
