# Harness stress follow-up, 2 December 2026

A short note on what happened to the harness work after the
[21 November stress audit](2026-11-21-harness-stress.md). It adds no fix, no
test and no new finding. It records a review and what was not done.

## Review of the thirteen fix commits

The commits from "Resume a run that was killed before its batch plan was
written" to "Compare cross-process replays without the Git state a process
reads once" were read as diffs by the integrating agent, the same model
that wrote them, so this is not an independent review.

| Checked | How | Result |
|---|---|---|
| `harness/multirun.py`, `pilot.py`, `batch.py`, `budget.py`, `cli.py`, `reporting.py`, `agent/providers.py`, `agent/recording.py` | Read the full diff of each | No defect found by reading |
| `run --resume` under a budget: the ledger is now opened inside the batch lock, after the `extra` metadata passed to `run_batch` has been built with `ledger` still unset | Read `_run_batch`: on resume the stored `batch.json` is kept and `extra` is not applied, and the attempt closure reads the ledger after the lock is held | The late ledger does not change what a resumed batch records |
| The fixes on the integrated tree, together with the regenerated `authority`, `pressure` and `horizon` suites | `python -m unittest tests.test_harness_stress tests.test_recording tests.test_multirun tests.test_budget tests.test_e2e_plan` | 96 tests, OK |

Reading a diff finds less than attacking it. None of the fixes was
re-attacked with a new experiment in this follow-up.

## A second pass that did not finish

A second stress pass and an independent code review were started on other
models and cancelled before either reported. The second pass left two
commits and uncommitted edits in its own worktree. None of that is on this
branch, and none of it was verified. The three changes visible in it all
address observations the first audit already lists as open:

| Change it had started | Observation in the first audit | Checked here |
|---|---|---|
| Report an unfinished recording as `incomplete` and keep it out of `replays_ok` | O-05 | By reading only: `ReplayProvider` refuses a recording that is not complete, `recording.rerun` returns exit code 2 for it, and `replays_ok` requires exit code 0 for every recording. The run already exits 2 through `all_scored`, so the exit code is right and only the label misleads |
| Compute the summary's `total_tokens` from its parts before trusting the provider's total | O-04 | Not checked |
| Compute observed cost in decimal arithmetic | O-08 | Not checked |

So the cancelled pass surfaced nothing that the first audit had missed, as
far as its unfinished state shows. That is weak evidence: it stopped early.

## Still open

O-01 to O-12 of the 21 November audit are unchanged. Four of them are
decisions for the repository owner and not defects to fix unasked: the
60-second answer to a longer `Retry-After` (O-01), the normalisation of
three tool-call encodings and the execution of duplicate call ids (O-03),
`--resume` never collecting `provider_error` attempts again (O-06), and
`run --resume` accepting a changed harness source as a second cohort
(O-07).

The areas the first audit listed as not testable on this machine are still
untested: the browser track and anything that needs bubblewrap, a real
console interrupt or POSIX signal, the `fcntl` lock path, and real provider
billing and rate-limit headers.
