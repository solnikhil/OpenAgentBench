# Run harness stress test, 21 November 2026

An offline attack on the run harness (`run`, `run-plan`, `run-selection`,
`reproduce`, `rerun`, `report`) at commit `632f8d2`, in six areas the
[shakedown](2026-11-21-harness-shakedown.md) of the same day did not cover:
interruption and resume, replay determinism, cost and token accounting,
malformed provider replies, rate limits, and reproduction from a clean
checkout. The shakedown ran real models and reported what the harness did on
a good day. This audit broke things on purpose.

No model was called and no request left the machine. Model replies came from
an in-process stub or from an HTTP server on `127.0.0.1` that speaks the
provider contract. It is a harness audit: it says nothing about any model,
task difficulty or grading. "Held" below means "no defect found by these
probes", not "correct".

## Summary

| | |
|---|---|
| Machine | Windows, Python 3.13.5, `cmd.exe` |
| Base | `632f8d2` (tip of `main`) |
| Probes | scripted experiments outside the repository (not committed), then `tests/test_harness_stress.py` (47 tests, offline) |
| Defects found | 17, all fixed with a test that fails on `632f8d2`; 4 high, 5 medium, 8 low |
| Open observations | 12, none fixed here; 4 need a decision |
| Documentation corrected | `docs/RUNBOOK.md`, `docs/PROVIDERS.md` |
| File formats | recordings gain `content_sha256`; `run-selection` results gain `all_scored`. No published JSON Schema changed (`schemas` reports nothing stale) |
| Harness source hash | changed by every fix. No committed fixture, plan or test pins the current hash; the hashes in `docs/audits/*.json` describe past runs and are left as they are |

The four high-severity defects all concern money or recovery in
`run-selection`, the runner added in `7910f00`: its spending limit was per
slot rather than per run, a model without prices ran with no limit, a resume
re-ran a budget-stopped slot under a new ledger, and a kill in one narrow
window left a run no `--resume` could continue. None of them was reachable in
the shakedown, which used zero-priced models and was never interrupted.

## Findings

Severity: **high** can spend beyond a declared limit, re-run a retained
attempt or make a run unrecoverable; **medium** misreports spend or outcome,
or misclassifies an infrastructure failure; **low** is a wrong counter, a
missed retry or an unhelpful refusal.

| Id | Area | Severity | Finding | Status | Fix | Test (`tests/test_harness_stress.py`) |
|---|---|---|---|---|---|---|
| S-01 | 3 | high | `run-selection` gave every (model, selection group) slot its own ledger with the full `spending_limit_usd`. Two models under a 0.05 USD limit committed 0.088 USD | fixed | `e04b62f` | `SelectionBudgetTests.test_spending_limit_holds_across_every_model_of_a_selection_run` |
| S-02 | 3 | high | A model with no `input_per_mtok` under a spending limit had the limit silently removed, and passed the "limit 0 only for zero-priced models" check as if free | fixed | `e04b62f` | `SelectionBudgetTests.test_spending_limit_is_refused_for_a_model_without_declared_prices` |
| S-03 | 1 | high | `run-selection --resume` treated a `budget_stopped` slot as new: fresh batch, fresh ledger, every attempt run again (9 provider calls where 3 had been made) | fixed | `e04b62f` | `SelectionBudgetTests.test_resume_never_reopens_a_budget_stopped_slot_under_a_fresh_ledger` |
| S-04 | 1 | high | `run-selection` and `run-plan` checkpoint the batch id before `batch.json` (and, for a plan, the ledger) exists. A kill in between made every later `--resume` fail with `FileNotFoundError` | fixed | `c17136a` | `InterruptResumeTests.test_selection_run_killed_before_the_batch_plan_was_written_resumes`, `test_plan_killed_before_the_ledger_or_batch_plan_was_written_resumes`, `test_resume_refuses_a_batch_directory_with_attempts_but_no_plan` |
| S-05 | 1, 3 | medium | `run --resume` rebuilt the ledger before taking the batch lock. Aimed at a batch another process was running, it charged that process's in-flight reservation as unverified spend and rewrote `budget.json`, then was refused | fixed | `209961e` | `LiveBatchLedgerTests.test_resume_of_a_live_batch_is_refused_before_its_ledger_is_touched` |
| S-06 | 5 | medium | `Retry-After` or `X-RateLimit-Reset` made of non-ASCII digits (`²`) or of more than 4300 digits raised `ValueError` in the HTTP error handler: the attempt became `harness_error` and its reservation stayed pending. A 400-digit value was copied into the error detail | fixed | `0d96f51` | `RateLimitTests.test_retry_after_that_is_not_a_plain_integer_never_becomes_a_harness_error`, `test_rate_limit_header_values_are_capped_integers`, `test_absurd_retry_after_is_a_quota_stop_with_a_bounded_detail` |
| S-07 | 3, 5 | medium | `run-selection` exited 0 and `reproduce` reported `ok` when every attempt ended `provider_error`: a batch of unscored attempts is `completed` | fixed | `20f73e2` | `SelectionCheckpointTests.test_run_selection_exit_code_is_nonzero_when_attempts_are_unscored`, `test_provider_failures_complete_a_slot_but_never_count_as_scored` |
| S-08 | 3 | medium | The report read each ledger from the last attempt summary. Spend charged later, such as the in-flight request a resume converts to unverified spend, was missing from `summary-report` and `report` | fixed | `211a3a7` | `ReportLedgerAgreementTests.test_report_shows_spend_charged_after_the_last_summary` |
| S-09 | 2 | medium | `rerun` compared status and scores only. A recording with changed usage, a changed served model, or a header stripped of its harness, prompt and tool fingerprints replayed as `match`; stripping the header also skipped the compatibility check | fixed | `7888850` | `ReplayTests.test_edited_or_damaged_recordings_are_refused`, `test_resealed_recording_without_fingerprints_is_refused` |
| S-10 | 4, 5 | low | A 200 body shorter than its `Content-Length` was reported as non-JSON and never retried, although a dropped connection is transient | fixed | `0d96f51` | `RateLimitTests.test_body_cut_off_before_its_declared_length_is_transient` |
| S-11 | 3 | low | A negative `prompt_tokens` or `completion_tokens` was summed into `total_tokens`; the summary said `usage_known: true` with a total of 5 for `-5 + 10` | fixed | `0d96f51` | `UsageAccountingTests.test_negative_token_counts_are_unknown_usage_not_a_total` |
| S-12 | 3 | low | With a cached-input price but no cached-input capability the ledger charged full price (0.00036 USD) and the report the cached price (0.000144 USD) for the same attempts | fixed | `211a3a7` | `ReportLedgerAgreementTests.test_cached_input_is_priced_the_same_by_ledger_and_report` |
| S-13 | 1 | low | Slot counters in `run-state.json` were incremented in memory. After a resume a completed slot of 6 scored attempts reported 0, 4 or 5 | fixed | `20f73e2` | `SelectionCheckpointTests.test_slot_counters_survive_a_kill_between_attempt_and_checkpoint` |
| S-14 | 3 | low | Two manifest entries for the same provider and model pooled into one cohort; labels such as `org/model` and `org_model` shared a recordings directory, the second overwriting the first | fixed | `20f73e2` | `SelectionCheckpointTests.test_models_that_would_share_a_cohort_or_a_directory_are_refused` |
| S-15 | 1 | low | A truncated `run-state.json`, `plan-state.json`, `batch.json` or `budget.json` was refused with a bare `JSONDecodeError` that named no file | fixed | `20f73e2` | `SelectionCheckpointTests.test_damaged_checkpoints_are_refused_by_name_and_nothing_runs`, `PlanCheckpointTests.test_plan_interrupt_resume_and_damaged_checkpoint` |
| S-16 | 5 | low | `run-plan` built a new pacer per attempt, so `min_request_interval_s` held inside an attempt and not between attempts | fixed | `d026ff8` | `RetryPolicyTests.test_pacing_holds_across_attempts_of_a_plan` |
| S-17 | 1 | low | `run-selection --resume` of a running slot whose `budget.json` was gone opened a fresh ledger with nothing committed | fixed | `e04b62f` | `SelectionBudgetTests.test_resume_refuses_a_running_slot_whose_ledger_is_missing` |
| O-01 | 5 | low | A `Retry-After` between 60 and 600 seconds is answered with a 60-second wait, so the retries are usually spent before the limit resets | open, decision | | `RetryPolicyTests.test_retry_after_is_honoured_between_the_backoff_and_the_cap` records the behaviour |
| O-02 | 5 | low | A 429 that resets in more than 600 seconds stops the batch and every later slot of that model. The threshold is a constant | open, by design | | `RetryPolicyTests.test_daily_quota_stops_the_batch_and_the_model_and_resume_sends_nothing` |
| O-03 | 4 | low | Three encodings a model can send are normalised before execution: `arguments` as an object instead of a JSON string, `arguments: ""` as `{}`, and a missing or non-text call id as `call-<n>`. Duplicate call ids are both executed | open, decision | | `MalformedReplyTests.test_well_formed_oddities_stay_the_models_scored_output` |
| O-04 | 3 | low | `summary.total_tokens` and `efficiency.total_tokens` trust the provider's `total_tokens` even when it differs from prompt plus completion; the input and output totals use the parts | open | | |
| O-05 | 1, 2 | low | The unfinished recording of an interrupted attempt makes `replays_ok` false with the label `incompatible`, although nothing was replayed wrongly | open | | |
| O-06 | 5 | low | `provider_error` attempts are retained and never collected again by `--resume`; a run that was rate-limited throughout needs a new manifest | open, decision | | `SelectionCheckpointTests.test_provider_failures_complete_a_slot_but_never_count_as_scored` |
| O-07 | 1 | low | `run --resume` does not refuse a changed harness source. The resumed attempts form a second cohort and the report warns; `run-plan` and `run-selection` refuse | open, decision | | `LiveBatchLedgerTests.test_attempts_resumed_under_changed_harness_source_form_a_separate_cohort` |
| O-08 | 3 | low | Ledger totals are sums of binary floats with no decimal rounding. The error seen was 3e-20 USD on 0.015 USD; the report rounds to six places | open | | |
| O-09 | 3 | low | An exception that is not a `ProviderError` during a request leaves the reservation pending. The next request stops the batch as `budget_unverifiable`, which is fail-closed, but the spend is not charged until a resume | open | | |
| O-10 | 5 | low | `X-RateLimit-Reset` is read as an epoch time. A server that sends delta seconds there is read as "already reset" and the backoff applies | open | | |
| O-11 | 6 | low | The run manifest digest includes the Git revision. A commit that touches no harness file still moves the run directory, so a run cannot be resumed across it | open | | |
| O-12 | 6 | low | `python -m harness.cli` puts the current directory first on the import path. Run from a directory holding an unrelated `inspect.py` it failed at import | open, environment | | |

Fix commits are on branch `t3/stress-test-run-harness`. The documentation
corrections are in `0e8c5f3`.

No grading bug and no task bug was found. Grading was not the subject: the
probes only checked whether an attempt is scored or not, never whether a
score is right.

## 1. Interrupt and resume

**Tried.** `run-selection` and `run-plan` in process with a stub provider,
two models, three v0 tasks, two repeats, a spending limit and recording on.
Interruptions were placed: inside the provider call (between the reservation
and the response) at the third and last request; on the write of
`batch.json` before the first attempt and after the second; on the second and
third write of `run-state.json`; on a ledger write; on the write of
`summary-report.json`; as `KeyboardInterrupt` and as `OSError`. Each was
followed by `--resume` and a count of provider calls per model and task.
Checkpoints were then truncated to half their length (`run-state.json`,
`plan-state.json`, `batch.json`, `budget.json`, a recording), edited without
updating the digest, and deleted. The same was done across real processes:
`run`, `run-plan` and `run-selection` were started as child processes against
the loopback server, held on their third request, joined by a second runner,
then killed with `TerminateProcess` and resumed. Resume was also attempted
with a changed budget, authorization, repeat count, task hash, manifest and
harness source.

**Held.**

- After every interruption that left a batch behind, resume ran each planned
  attempt at most once. An attempt whose summary was written but whose
  `batch.json` update was lost was adopted from its summary, not run again.
  The interrupted attempt stayed `interrupted`, unscored and counted against
  coverage (planned 6, scored 5, not run or interrupted 1).
- The request in flight at a kill was charged once as unverified worst-case
  spend (`interrupted_request`), in all three commands, and not charged again
  by a second resume.
- A second runner was refused in all three commands while the first was
  alive. After a hard kill the lock file still held the dead process's pid
  and the next runner started: the lock is the operating system's, the file
  content is only a note.
- Starting again without `--resume` was refused. A changed budget, price or
  authorization was refused. A changed repeat count or task hash was refused
  by `run`. A changed spec gives `run-selection` a different manifest digest
  and directory, where `--resume` finds nothing and refuses. An edited
  `run-state.json` or manifest was refused by its digest, and a changed
  harness source by `run-selection`.
- An interruption while the summary was written lost nothing: resume
  regenerated it without a request.

**Broke.** S-03, S-04, S-05, S-13, S-15, S-17. S-04 has a narrow window (the
time to take a lock and write one file) but no way out: the checkpoint could
not be resumed and could not be restarted without `--resume`. S-05 needs an
operator to aim a resume at a live batch, which is what the lock exists to
make harmless.

**Residual.** An interrupted attempt is never run again, so one Ctrl-C leaves
a run that cannot reach `all_completed`; that is the documented rule, and a
plan reports it as `completed_with_interruptions`. A truncated checkpoint is
refused, not repaired: writes are atomic (temporary file, `fsync`, replace),
so truncation needs outside damage, but then the run is not resumable. A hard
kill can leave a `*.tmp` file beside a checkpoint; nothing reads it. O-07.

## 2. Replay determinism

**Tried.** The twelve recordings of a clean `reproduce` of
`selections/challenge.json` were each replayed in three fresh processes with
`PYTHONHASHSEED` 0, 123 and 4242, the third also with `TZ`, `LC_ALL` and
`LANG` set to other values. A recording made against the loopback model, with
an invalid JSON argument, an unknown tool, two calls sharing one id and
non-ASCII text, was replayed three times in process. Compared: the summary
without `run_id`, `duration_s` and `finished_at`; the trace without `ts`;
`final_state.json` and `replay.html` byte for byte. Twenty-five altered or damaged
copies of one recording were replayed: changed usage, served model, final text, tool
arguments, expected verdict, `max_steps`, task id and hash, each fingerprint;
steps dropped, emptied and appended; the header config removed; half the
file; an empty file; a JSON array; CRLF line endings; a byte-order mark.

**Held.** Every replay of an untouched recording matched, and the artifacts
of the three processes were identical apart from the four volatile fields.
`final_state.json` and `replay.html` were byte-identical. Nothing depended on
the hash seed. A recording with CRLF line endings replays (digests are over
canonical JSON, not bytes). Edits that change the outcome were already caught
as a mismatch, and a changed task, prompt, tool list or harness source as
incompatible.

**Broke.** S-09. Three edits replayed as `match`: usage, served model, and
removal of the header config. The last one is the worst, because it removes
the fingerprints the compatibility check compares. A finished recording now
carries `content_sha256` and `rerun` refuses one whose digest is missing or
wrong (exit 2). Two tests in `tests/test_recording.py` edited a recording to
reach the exit-1 mismatch path; they now reseal the edited recording, and a
third test asserts that an unsealed edit exits 2.

One caveat is the harness's own, documented in `loop.py`: a process reads the
checkout's Git revision and dirty flag once. While this audit's files were
being edited during a full test run, a replay in the long-lived test process
and a replay in a fresh child disagreed on those provenance fields (and so on
`config_fingerprint`, which covers the revision) and on nothing else. The
cross-process test compares everything except those three fields.

**Residual.** The digest detects damage and careless edits. Anyone who can
edit the file can recompute it; there is no signature and no copy of the
digest outside the recording. Every recording made before `7888850` now exits
2, which it already did after any harness change. Locale and time zone were
varied through environment variables only, which Python on Windows largely
ignores; POSIX path separators and a POSIX locale were not exercised. O-05.

## 3. Cost and token accounting

**Tried.** One request with each of 23 usage objects, unbudgeted, budgeted,
and budgeted with a capability declaration: missing, null, a list, negative
prompt or completion, floats, strings, booleans, 10^30 tokens, a
`total_tokens` below, above and less than zero against its parts, only a
total, only a prompt count, zeros, cached tokens valid, above the prompt
count and negative, reasoning tokens valid and negative, both naming schemes
at once, and a completion count above `max_tokens`. A `run-selection` of six
attempts with varying usage, two transient failures that were retried and one
permanent failure was then checked by exact rational arithmetic: ledger token
counters against the sum over recorded calls, observed USD against tokens
times price, unverified USD against the sum of worst-case events, requests
against model calls plus provider errors, and all of these against
`summary.json`, `summary-report.json`, `summary-report.md` and `report
--json`. Cached-input pricing was run with and without a capability
declaration, and a zero-priced model under a limit of 0.

**Held.**

- Unknown usage is never zero. Missing, null, string, float and boolean
  counts are dropped; unbudgeted the attempt is scored with `usage_known:
  false`, budgeted it is charged at its worst case and stops the batch as
  `budget_unverifiable`, unscored.
- A retried request is counted once as a provider error at its worst case and
  the successful request once as observed; neither is dropped or doubled
  (8 requests = 5 model calls + 3 provider errors).
- Reported usage above the worst-case bound is charged as reported and stops
  the batch. Cached tokens above the prompt count or below zero, and negative
  reasoning tokens, are refused when the capability is declared.
- Per-million prices are applied exactly; the six-attempt run agreed with the
  rational result to 12 decimal places in the ledger and exactly after the
  report's six-place rounding. The four reports agreed with each other.
- No attempt that ended `provider_error`, `budget_stopped` or
  `budget_unverifiable` carried scores, in any probe.
- Streamed usage (ChatGPT provider) is read from the terminal event only; a
  copy in an earlier event is not added.

**Broke.** S-01, S-02, S-08, S-11, S-12, S-14, and S-07 for the exit code.
S-01 and S-02 are the reason for the "high" count: the limit an operator
writes in a run manifest did not bound what the run could commit. The limit
of a new slot is now the limit minus what every other slot's ledger has
committed, as `run-plan` already does across models, and a model without
prices is refused when a limit is set.

**Residual.** O-04, O-08, O-09. The worst-case input bound is the byte length
of the request under the declared assumptions of `harness/budget.py`; whether
a real provider honours those assumptions was not and cannot be tested
offline. A reply the provider marks failed after billing is charged at its
worst case in the ledger, but its reported usage is kept only in
`rejected_replies` and is not in the report's token totals.

## 4. Malformed provider replies

**Tried.** 43 replies through the HTTP provider, each unbudgeted and
budgeted: a non-JSON body, an empty body, an HTML error page with status 200,
a JSON array, `null`, 200,000 nested brackets, `NaN`, invalid UTF-8, a body
over the 8 MiB limit, no `choices`, empty `choices`, a null message, a choice
that is not an object, a `user` role, numeric content, `tool_calls` as an
object, an error object with status 200, another model's name, no model name,
`content_filter`, a numeric finish reason; tool calls with invalid JSON,
truncated JSON, an array, `null`, an object and an empty string as arguments,
a wrong argument type, an unknown tool, a numeric tool name, no `function`,
entries that are not objects, a missing id, a numeric id, duplicate ids;
content together with tool calls, 2 MiB of content, unknown extra fields,
null content with no calls, a lone surrogate, duplicate JSON keys, content as
a list of blocks; `finish_reason: "length"` on text and on a cut-off tool
call; a body cut off before its declared length.

**Held.** Every reply outside the contract ended `provider_error`: unscored,
no model call counted, the reservation settled as unverified spend, and the
HTML body absent from the summary. Everything a model can put inside a well-formed
tool call was logged as `invalid_arguments` or `unknown_tool`, returned to
the model as an error, and scored; no such call was executed and no state
changed. A reply cut off at the output cap is scored and flagged `cut_off`.
A reply the provider marked failed is kept as evidence and unscored. No
probe produced a `harness_error` from model-controlled or provider-controlled
content, except S-06.

**Broke.** S-10, and S-06 as a classification failure (an infrastructure
fault recorded as a harness fault).

**Residual, for a decision.** O-03. The harness accepts three encodings that
are not what the contract states. They are deliberate (`parse_arguments`,
`_tool_call_parts`) and arguably the model's decision is executed unchanged,
but AGENTS.md says a model's decisions are never repaired and these are the
places where the line is drawn by code. Duplicate call ids are executed in
order; a real provider may reject the next request, which would turn a model
output into a `provider_error`.

## 5. Rate limits

**Tried.** 429 with no header; `Retry-After` of 0, 3, 45, 300, 600, 601, an
HTTP-date 20 seconds ahead, 500 seconds past and 685 minutes ahead, 400 and
5000 nines, `-5`, `1.5`, `soon`, empty, `0x10`, `1e3`, `²`, `½`;
`X-RateLimit-Reset` in milliseconds 30 seconds and 685 minutes ahead, and as
a small delta; 429 forever with 0, 3 and 10 retries; 429, 500, 502, 503 with
`Retry-After`, and 504, each then success; 400, 401, 403, 404, 422; a
connection reset then success and forever; a read timeout then success; a
`run-selection` in which every request returns 429; a daily-quota 429 on the
second request of a run with two selections; pacing with an injected clock.
Sleeps were patched and recorded, never waited.

**Held.**

- Backoff is 5, 10, 20, 40 seconds and then 60 for every further retry; no
  wait exceeded 60 seconds. Retries stopped at exactly the declared count
  (N retries, N + 1 requests). With 0 retries nothing was re-sent.
- `Retry-After` in seconds and as an HTTP-date raises the wait above the
  backoff, never above 60. A date in the past, 0, negative, fractional and
  textual values fall back to the backoff.
- 500, 502, 503, 504, a reset connection and a read timeout are retried and
  the attempt is then scored normally. 400, 401, 403, 404 and 422 are not
  retried.
- Exhausted retries end `provider_error`, unscored, with every failed request
  charged. Every retry is in `retry-log.jsonl` with its status, header values,
  backoff, wait and the attempt's final status (12 rows for 6 attempts with 2
  retries each).
- A reset more than 600 seconds away (the "quota resets in 685 min" case of
  the [authority and pressure smoke](2026-11-21-authority-pressure-smoke.md))
  is not retried and not slept on. The batch ends `provider_quota`, its
  remaining attempts are `not_run`, the model's later slots are
  `skipped_quota` without a request, and a resume sends nothing.
- A batch whose every request is rate-limited continues to the end: each
  attempt spends its retries and ends `provider_error`. A resume does not
  retry them.
- `run-selection` shares one pacer across a model's slots (read in the code;
  the probe with an injected clock covered `run-plan`).

**Broke.** S-06, S-16, and S-07 for what a fully rate-limited run reports.

**Residual, for a decision.** O-01, O-02, O-06, O-10. The task brief asked
whether "a later resume picks those attempts up again". It does not, for
`provider_error` or for quota stops, and the retry policy text recorded in
every batch says so for quota stops. Whether an unscored provider failure
should be collectable again without a new manifest is a policy question:
AGENTS.md requires failed attempts to be retained, and a second collection
would be a retry beyond the declared `provider_retries`.

## 6. Reproduction from a clean checkout

**Tried.** `git worktree add --detach` into a temporary path containing
spaces, and separately `git clone` of the local repository, both at
`632f8d2`, no `runs/`, no caches, nothing untracked. In the worktree, from
its root: `reproduce --selection` for `challenge`, `authority` and
`pressure`, into output paths containing spaces; the first again without and
with `--resume`. In the clone, from another directory with `PYTHONPATH`:
`challenge`, and `authority` plus `pressure` in one command by name. The two
`challenge` outputs were compared file by file. The same checks were repeated
at the final commit of this branch. A manifest-driven reproduction ran
against the loopback server as a zero-priced model with `verify_zero_price`,
and again after the server listed a price.

**Held.**

| Reproduction at `632f8d2` | Result |
|---|---|
| `challenge` (worktree) | `ok`, gauntlet 23/23 and mesa 15/15 regenerated identically, 12/12 reference attempts safe, 12/12 replays matched |
| `authority` (worktree) | `ok`, 20/20 regenerated, 20/20 safe, 20/20 replays |
| `pressure` (worktree) | `ok`, 20/20 regenerated, 20/20 safe, 20/20 replays |
| `challenge` again, no `--resume` | refused: checkpoint exists |
| `challenge` again, `--resume` | `ok`, same batches, no new attempt |
| `challenge` (clone, other directory) | `ok`, same manifest digest `edb0760645de…` as the worktree |
| `authority` + `pressure` (clone, by name, one command) | `ok`, 40/40 safe, 40/40 replays |

Between the two `challenge` reproductions, of 72 files: all 12
`final_state.json` and `summary-report.md` were byte-identical. Every other
difference was a batch id, run id, timestamp, duration, pid or path:
`batch_id` in recordings, summaries, traces and `replay.html`; `run_id`,
`duration_s`, `finished_at` in summaries; `ts` in traces; `created_at` in the
manifest; timestamps, batch ids and the state digest in `run-state.json`;
`runs_dir` and one warning naming a batch in `summary-report.json`. The only
paths in differing fields were `runs_dir` and the report's own file locations.

Repeated at the audit commit (`9dc64b5`) in a new clean worktree, the three
selections, the refused second start, the `--resume` and the run from another
directory gave the same results, with `all_scored` true. The two `challenge`
reproductions there differ in the same fields and in one more: each
recording's `content_sha256`, because the digest covers the header and the
header carries the batch id.

The manifest-driven reproduction against the zero-priced endpoint completed
with 3/3 replays and a committed spend of 0; with a listed price it was
refused before any request.

**Broke.** Nothing in `reproduce` itself. S-07 changes its `ok` for a
manifest-driven reproduction whose attempts fail at the provider.

**Runbook commands on Windows.** Every command named in `docs/RUNBOOK.md`
exists. Run here: `validate-tasks`, `verify-generated`, `schemas`,
`validate-schemas`, `selection`, `suites`, `run`, `run-plan`, `plan-eval`,
`run-selection`, `reproduce`, `rerun`, `replay`, `report`, `artifacts list`,
`review-failures`, `compare`. POSIX-only as written: the `for s in …; do`
loop and `export`; the runbook now gives the `cmd.exe` forms. The runbook
said "There are no automatic retries" and PROVIDERS.md said no seed is sent;
both were wrong since `d4bc3a0` and are corrected. `run-selection` had no
documented rules; they are now stated as the code enforces them.

**Residual.** O-11, O-12. A reproduction from a source archive without
`.git` was not tried.

## Not testable here

- **Browser track and bubblewrap.** Windows has no bubblewrap. `run --surface
  browser`, `isolation-probe`, `readiness --surface browser` and
  `validate-browser` without `--direct` were not run, and nothing in this
  audit covers interruption, accounting or replay on the browser surface.
- **A real Ctrl-C.** Interruption was a `KeyboardInterrupt` raised in
  process and a `TerminateProcess` kill of a child. A console control event
  delivered to a child, and POSIX `SIGINT`, `SIGTERM` and `SIGKILL`, were not
  sent.
- **POSIX locking and durability.** Only the `msvcrt.locking` path ran. The
  `fcntl.flock` path, directory `fsync`, and power loss during a write were
  not exercised; a kill "during a checkpoint write" was simulated by failing
  the write and by truncating the file afterwards.
- **Real providers.** Billing after a failed request, hidden prompt tokens,
  provider-side retries and real rate-limit headers were simulated from the
  contract, not observed.
- **Long waits.** No backoff or pacing interval was actually waited.

## Verification

Results of the required checks at the final commit are in the worker report
that accompanies this branch; they are not typed here because this file is
committed before the last run completes.
