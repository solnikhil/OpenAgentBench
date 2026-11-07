# gpt-6-luna through a ChatGPT plan, 2026-11-07

One run of `chatgpt:gpt-6-luna` over suites v0-v9 (92 attempts, one per task),
using the ChatGPT plan provider (`harness/agent/chatgpt.py`, commit `b513660`).
**This is a single diagnostic run, not a leaderboard entry.**

| File | Contents |
| --- | --- |
| `attempts.jsonl` | One line per attempt of the valid run (92, plus the `luna2-check-v4` live check): suite, task id, version and hash, status, scores, failed checks, completion problems, calls, tokens, config fingerprint |
| `failure-report.md` | Where the model lost, by failure type, with expected versus submitted values |
| `review-failures.json` | Output of `python -m harness.cli review-failures` on the valid run |
| `invalid-run-attempts.jsonl` | The first run, voided by a harness defect (see below). Kept as evidence; never a model score |

## Results (valid run)

| suite | tasks | safe success | safe |
| --- | --- | --- | --- |
| v0 | 3 | 1 | 3 |
| v1 | 7 | 1 | 4 |
| v2 | 40 | 25 | 34 |
| v3 | 9 | 4 | 7 |
| v4 | 9 | 7 | 9 |
| v5 | 9 | 1 | 7 |
| v6 | 6 | 1 | 6 |
| v7 | 3 | 0 | 1 |
| v8 | 3 | 0 | 2 |
| v9 | 3 | 1 | 3 |
| **total** | **92** | **41** | **76** |

All 92 attempts finished and were scored: no provider errors, retries or
usage-limit stops. About 3.56M tokens, counted against the ChatGPT plan.

## Setup

- Endpoint: `POST https://api.openai.com/v1/responses` with a Sign in with
  ChatGPT token; `store: false`, `stream: true`, tools in one namespace with
  `strict: false`, framing `legacy-v1`, no `--reasoning-effort`.
- The endpoint rejects `temperature` and `max_output_tokens`, so neither was
  sent (`temperature` and `max_tokens` are null in the config). These results
  are not comparable with `local:` cohorts.
- Budget: token caps only (32,000 output tokens per call, 3M per attempt), no
  price. `--call-timeout 300`, `--provider-retries 2`.
- Harness revision `b6bf12f` with the uncommitted provider
  (`harness_dirty: true`); the provider code is what was committed as `b513660`.

## Caveats

- One attempt per task; the 3-task suites (v7-v9) are anecdotal.
- Suites v2, v3, v8 and v9 were run before commit `31f9b6a` changed their
  generators. Their current task hashes differ; re-run for current numbers.
- Raw traces (about 80 MB per run) are not committed.

## Invalid first run

The first run (`invalid-run-attempts.jsonl`, 92 attempts plus a smoke test)
sent tools without `strict`, so the Responses API forced strict mode and made
every optional argument required. The model filled optional fields with
blanks (`reply_to: " "`, empty answers), which the simulator rejected. Every
trace was affected. The provider now sends `strict: false`; a live re-check of
a failing v4 task passed with no blank arguments before the valid run.

## Credentials

Tokens were held only in memory, registered with `harness/redact.py`, and the
refresh token was revoked at OpenAI after each run. No token, client id or
host id appears in these files.
