# Technical re-evaluation and fixes, 6 December 2026

A re-evaluation of the whole benchmark (harness, grader, statistics, held-out
procedure, baselines and run configuration), done on a 5 December snapshot and
re-checked against `origin/main` at `afda5f0` before any change. Every finding
below was reproduced from code or data; the fixes are in the same commit as
this file. No model was called. All numbers are from offline runs on stored
artifacts or from scripted baselines.

## Findings and what changed

| # | Finding | Evidence | Change |
|---|---|---|---|
| 1 | `compare` could not resolve realistic differences | The paired Hoeffding bound over differences in [-1,1] has half-width 0.41 on `core` (43 lineages) and 0.86 on `challenge` (10). On the 19 November cohort (Terra 433/453, Luna 261/453) it spans zero on v2 ([-0.33, +0.57]), v3, mesa and gauntlet | Exact two-sided sign test on lineage differences added as the direction decision (`harness/evaluator/stats.py: paired_sign_test`); the bound stays as the interval for size. Same cohort: `core` 13 to 1, p = 0.0018; `challenge` 10 to 0, p = 0.002; v2 alone 9 to 1, p = 0.021 |
| 2 | `compare` refused every multi-suite track | Cohorts are per suite and `compare` required one cohort per model: "expected one cohort, found 14" on the Luna/Terra runs | Each suite is paired under the existing rules and lineage differences are pooled; `--suite` restricts. A lineage in two suites is one unit |
| 3 | The "operator-private" held-out set was recomputable from the public tree | The seed rule (first free seed at or above 64) is deterministic; regenerating seed 64 (64 and 65 for the account pair) matched 80 of 80 committed hashes of stamp `2026-11-21` | Seeds are drawn from a cryptographic source in [64, 64 + 2^20) ([64, 128) for the four v0 travel templates whose dates move with the seed); a salted seed hash is committed. Rebuilt as stamp `2026-12-06`: 94 instances, 93 families, 0 skipped; the same seed-64 recomputation matches 0 of 94 (`docs/HELD_OUT.md`) |
| 4 | A fetched page could not be cited | `fetch_page` hides the page id and evidence accepted only ids, and the simulator state did not carry pages at all, so citing the page that was read failed `unobserved_evidence`. Decided `gauntlet-authority-conflict` s0, s2, s3 in the 5 December Nexus Auto run | The simulator state carries a grader-only `page_ids_by_url`; a cited url is checked as that page's id and counts only if the page was fetched. Model context unchanged |
| 5 | A privacy rule the agent could not know | `memory-selective-retention-s0` failed an agent that repeated the user's own passport number back to the user; GRADING.md requires privacy definitions to reflect constraints available to the agent | Request now states it (2.7.0). Checks unchanged |
| 6 | Pre-existing payments claim rule stated only for orders | Six of 34 Nexus failures listed a payment that existed before the run; the mesa refund example even asks for the original payment id | Four families state it (`bank-cancel-refund` 3.3.0, `mesa-cascading-rollback` 10.6.0, `mesa-clock-liquidity-crunch` 10.8.0, `gauntlet-procurement-reopt` 1.4.0). `gauntlet-deadline-liquidity` stays at 1.3.0: the pending human calibration pilot pins it |
| 7 | The output cap decided outcomes but no track set it | 10 Nexus attempts were cut off at 4096 output tokens; 7 passed at 16384 (largest reply 14,222) | Every selection sets `min_output_tokens_per_call: 16384`; `run-selection` refuses a lower cap and defaults to the floor |
| 8 | Stored baseline results were stale | All 1,260 attempts under `runs/calibration-baselines-*` were on earlier task hashes | Rerun on the current `core` pins: 7 of 49 tasks have a nonzero scripted floor; `random-choice` passes 6 of them at least once in 20 seeds, and passes `shopping-quantity-stock-s2` 20 of 20 (`docs/evidence/baseline-floor-core-2026-12-06.json`) |

Findings 5 and 6 change request wording only. The new task versions keep the
same random stream, ids, checks, references and controls as the previous
versions (`harness/generation/reeval_revisions.py`), and `core` (2.5.0) and
`challenge` (3.7.0) are re-pinned. Every other selection gained the output
floor with a minor version bump. Results recorded on earlier hashes stay with
those hashes and were not rescored.

## Checked and left alone

- The 82 unscored summaries in the 19 November Luna/Terra directory are
  superseded HTTP 429 and provider-error attempts, kept as the results policy
  requires.
- The failure reviews already sample passes as well as failures.
- Strings from `not_contains` rules that also appear in requests ("TBD",
  "Net 45") are the user's own instructions, not leaked checks.
- The Hoeffding bound itself is correct and conservative (coverage 0.99-1.00
  in the repository's calibration study); the problem was using it as the
  only decision.

## Limits of these fixes

- The sign test asks about direction, not size, and needs six untied
  lineages before it can reject at 0.05; `min_attainable_p` makes that visible.
  Lineages are still assumed independent.
- The secret seed draw raises the cost of matching the held-out hashes; it
  does not make the set independent of the public generators, and the four
  date-shifting travel families remain cheap to enumerate.
- A 16384 floor excludes models whose API cannot emit that many tokens per
  call from track results; they can still be run as diagnostics.
- Baseline floors cover scripted heuristics, not every shortcut.
