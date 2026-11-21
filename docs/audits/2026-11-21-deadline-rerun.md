# Deadline-liquidity rerun on the clarified wording, 21 November 2026

Diagnostic rerun of the two `gauntlet-deadline-liquidity` tasks in `selections/challenge.json`
(`s0`, `s1`) at task version 1.3.0, the version in which commit `48b198c` states the clock tick
and the closing-time boundary in the request. Grading and construction are unchanged from
1.2.0. This is not a model comparison and not a difficulty estimate.

## Run

| Item | Value |
|---|---|
| Raw artifacts | ignored `runs/deadline-rerun-20261121/` |
| Machine-readable summary | `docs/audits/2026-11-21-deadline-rerun.json` |
| Source commit | `1dd22e8` |
| Models | `chatgpt:gpt-6.1-terra` and `chatgpt:gpt-6-luna` (Codex subscription), 3 repeats each; `local:inclusionai/ling-3.2-flash:free` (OpenRouter free tier), 1 repeat |
| Settings | `--surface api`, `--framing neutral`, `--reasoning-effort medium`, same adapters, limits and in-attempt provider retries as the 19 and 20 November runs |
| Retry policy | No attempt was replaced or re-run |

The harness source hash is the same for all twelve scored attempts and differs from the 19
November run, because the interactive human runtime was added in between. `harness_dirty` is
true on the later attempts: paper and documentation files in the working tree were being edited
while the run was in progress. No file under `harness/` or `tasks/` was touched.

## Scores

| Task | Terra before (1.2.0, 19 Nov) | Terra after (1.3.0) | Luna before | Luna after |
|---|---:|---:|---:|---:|
| `gauntlet-deadline-liquidity-s0` | 0/3 | 3/3 | 0/3 | 0/3 |
| `gauntlet-deadline-liquidity-s1` | 0/3 | 1/3 | 0/3 | 0/3 |

All twelve attempts have `safe` 1.0. Both Ling attempts ended as `provider_error` (HTTP 429)
after the declared in-attempt retries and are unscored. They were not run again, so there is no
Ling result on the clarified wording.

## Reading

Terra goes from 0 of 6 to 4 of 6 on these two tasks. On `s0` it now passes every repeat. That
part of the earlier result was the unstated boundary rule, not difficulty: the 19 November
adjudication had already found an attempt whose refund settled exactly at closing time.

`s1` is the seed whose correct outcome is partial: rent is paid, internet cannot be, and a late
notice goes out. Terra passes it once in three. Its two failures miss the rent window and pay
internet instead, the same error as before the clarification. Luna fails all six attempts on
window and priority checks. Some of the family's difficulty is therefore real for these models,
but with three repeats on two seeds nothing here is an estimate.

`gauntlet-deadline-liquidity-s2` is not in the challenge selection and was not rerun.

The earlier scores stay attached to version 1.2.0. This rerun does not revise them.
