# Long-horizon pilot, November 2026

Diagnostic runs of six OpenRouter models on suites v4-v9, used to check that
the harness separates model failures from infrastructure failures and that the
suites rank models sensibly. **These are pilot results, not a leaderboard.**

**Important:** every attempt here ran on the rupee-priced task versions
(4.0.x-9.0.x). The committed suites are now priced in US dollars (4.1.0-9.1.0),
with different amounts and answers, so these scores do not carry over. Re-run
on the current suites for comparable numbers.

| File | Contents |
| --- | --- |
| `attempts.jsonl` | One line per attempt (196): model, suite, task id, version and hash, status, scores, failed checks, completion problems, calls, tokens, provider retries, cut-off flag, config fingerprint |
| `six-model-report.md` | Results table, failure categories and caveats |
| `failure-report.md` | Where crouton-alpha and Nemotron went wrong, per failure |
| `failure-analysis-per-attempt.md` | Automated breakdown of every failed attempt (answer vs expected, claimed receipts vs optimum, decisions vs policy, memory use, last reasoning shown) |
| `task-prompts-inr-versions.md` | The system prompt and user request for each family, as run (rupee versions) |

## Setup

- Endpoint: OpenRouter Chat Completions, framing `neutral`, temperature 0,
  `--reasoning-effort high`.
- Output cap: 8,192 tokens per reply, except crouton-alpha's `or-v9-32k*` runs
  at 32,768.
- Budget: a spending limit of USD 1 with every model priced at 0 (all free
  endpoints).
- Retries: up to 4 for transient provider failures in the later runs
  (`provider_retries` field).
- The `run` field names the output folder (e.g. `or-v9-32k-b`, `dots-v7-r2`).
  `-r2` marks re-runs after the free-model daily quota reset.
- crouton-alpha's v4-v8 runs predate the amount-spelling fix and the
  evidence-rule change. One v8 attempt had both totals right but wrote
  `INR120530`.

## Provenance

- Raw traces (about 400 MB) were not committed. The API key appears in no
  artifact: it was passed only through `OPENAGENTBENCH_API_KEY`.
- The free-model daily quota interrupted some runs. Attempts lost to it, and
  Gemma's attempts (refused by Google's shared free pool), are recorded as
  `provider_error` and never scored.
