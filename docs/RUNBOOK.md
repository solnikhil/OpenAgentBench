# Operating runbook: evaluating a model

This is the one workflow for evaluating a model on a frozen suite, from a
clean checkout to a reviewed report. Every step is offline except step 5,
which is the only step that can spend money and which refuses to run without a
written authorization. The operator summary of inputs and limits is
[HANDOFF.md](HANDOFF.md); VPS deployment is [DEPLOYMENT.md](DEPLOYMENT.md).

## 1. Clean checkout and validation

```bash
git clone https://github.com/solnikhil/OpenAgentBench.git && cd OpenAgentBench
python -m unittest discover -s tests -v
for s in v0 v1 v2 v3; do python -m harness.cli validate-tasks --suite $s; done   # admission + manifests
python -m harness.cli verify-generated --suite v2    # regenerate, compare bytes
python -m harness.cli verify-generated --suite v3
python -m harness.cli coverage --suite v2            # no task needs an unsupported tool
python -m harness.cli schemas && python -m harness.cli validate-schemas
python -m harness.cli readiness --out runs/readiness.json                          # API track
python -m harness.cli readiness --surface browser --out runs/readiness-browser.json  # browser track
```

The block is POSIX shell. In Windows `cmd.exe` the loop is
`for %s in (v0 v1 v2 v3) do python -m harness.cli validate-tasks --suite %s`,
`&&` works as written, and step 5's `export NAME=value` is `set NAME=value`.
`python -m harness.cli` resolves the package from the current directory, so
run it from the checkout (or set `PYTHONPATH` to the checkout when running
from elsewhere; relative `--output-dir` paths are then relative to where you
are). `validate-browser` without `--direct`, `isolation-probe` and the browser
track need bubblewrap and do not run on Windows.

All must exit 0. `validate-tasks` prints one evidence line per task and a
final manifest line; any drift means a task changed without a version bump.
Readiness exits nonzero on a required failure, makes no inference call and
says which checks ran offline. For the browser track it must pass as the
unprivileged runner account (the containment probes include the process
limit, which root cannot enforce).

## 2. Freeze what is evaluated

| Fingerprint | Where |
|---|---|
| Task hashes and suite manifest | `tasks/<suite>/MANIFEST.json` (`suite_manifest_sha256`) |
| Generator provenance and seed rule | `MANIFEST.json` `provenance`, `seed_selection` |
| Tool profile, surface, framing, tool schemas, system prompt | `tool_profile`, `surface`, `framing`, `tools_sha256`, `system_prompt_sha256` |
| Harness source | `harness_source_sha256` (actual bytes, includes uncommitted edits) |
| Sampling and budgets | `config` block and `config_fingerprint` of each summary |

Different values form different cohorts. `report` never pools them. API and
browser results, and each framing, are separate conditions.

## 3. Write an explicit plan

Templates (replace every placeholder; `plan-eval` refuses any left):

| Template | Suite | Attempts |
|---|---|---|
| `pilots/shakedown-template.json` | v2, 3 starter tasks | 3 x 3 x 5 = 45 |
| `pilots/expanded-pilot-template.json` | v2, all tasks | 3 x 40 x 5 = 600 |
| `pilots/v3-connected-api-template.json` | v3 | 3 x 9 x 5 = 135 |
| `pilots/v3-browser-template.json` | v3, `surface: browser` | 3 x 9 x 5 = 135 |
| `pilots/v3-disclosed-framing-template.json` | v3, `framing: disclosed` | 3 x 9 x 5 = 135 |

Each model needs its exact identifier, endpoint, `api_key_env` (the variable
name, never the key), `role`, prices per million input and output tokens
(and optionally `cached_input_per_mtok`) copied by a person from the
provider's current price sheet, and a `capabilities` declaration
([PROVIDERS.md](PROVIDERS.md)). Plan-level: `pricing` provenance (version,
source, effective date), `spending_limit_usd`, optional `exclusions` (task id
and reason), `failure_review`, `human_assignments`.

```bash
python -m harness.cli plan-eval --spec my-plan.json --out runs/plan.json
python -m harness.cli readiness --plan runs/plan.json   # declarations + credential variables, no request
```

`plan-eval` makes no network call. It refuses placeholders, literal
credentials, unsupported capability declarations, stale manifests and a
worst-case ceiling above the limit (`attempts x max_steps x (max_input x
input_price + max_output x output_price)`). Recompute the plan whenever the
task count, repeats or prices change.

## 4. Authorize

Copy `pilots/authorization-template.json` with the `plan_sha256` printed by
`plan-eval`, the authorizing person and a `spending_limit_usd` no larger than
the plan's limit. Without this file nothing chargeable runs.

## 5. Execute (the only chargeable step)

```bash
export OPENAGENTBENCH_KEY_STRONG=...   # one variable per model, as named in the plan
python -m harness.cli run-plan --plan runs/plan.json --authorization auth.json \
  --output-dir runs/pilot --record runs/pilot-recordings
```

`run-plan` re-verifies the plan against the current harness, prompt, tool
schemas, manifest, task hashes and provider declarations, then runs models
one after another. Each model's ledger limit is the authorization minus what
every model committed. Before every request the ledger reserves the worst
case and stops if it could exceed the limit; missing usage, usage above the
bound or an unaccountable request stops the batch (`budget_unverifiable`).
There are no automatic retries unless the plan declares `provider_retries`
(default 0, at most 10). A declared retry re-sends a request that failed
transiently (HTTP 408, 409, 425, 429, 5xx, a dropped or cut-off connection, a
timeout, a reply the provider marked `error`) after `min(60, max(5 x 2^n,
Retry-After))` seconds; the wait is not counted against the attempt timeout,
every failed request is charged at its worst case and logged as
`provider_retry`, and an attempt whose retries run out ends `provider_error`,
unscored. A 429 whose `Retry-After` or `X-RateLimit-Reset` is more than 600
seconds away is a spent quota: it is not retried, the batch ends
`provider_quota` and its remaining attempts are `not_run`.

Recovery: the plan keeps a digest-checked checkpoint
`runs/pilot/plan-<sha12>/plan-state.json`. After a crash, reboot or Ctrl-C,
run the same command with `--resume` (same plan and authorization). It
re-reads every ledger (an in-flight request becomes unverified worst-case
spend), continues an interrupted batch without re-running any attempted,
crashed or interrupted attempt, then continues with the next model. A second
concurrent `run-plan` on the same plan, or `run` on the same batch, refuses
immediately (OS lock). Starting a plan that already has a checkpoint without
`--resume` is refused. You never edit a ledger or raise a ceiling to recover.
A batch whose only gaps are operator interruptions ends
`completed_with_interruptions`; a crash or a budget stop ends the plan and
later models are `skipped`.

Browser track: a plan with `"surface": "browser"` runs every attempt's
browser in a fresh bubblewrap sandbox and is refused if containment fails
([ISOLATION.md](ISOLATION.md)).

Disk pressure: before each attempt the batch checks free space
(`OPENAGENTBENCH_MIN_FREE_MB`, default 200); below it the batch stops as
`incomplete` with `stop_reason: disk_pressure` and the rest is `not_run`.

Single ad-hoc runs use the same budget enforcement and locks:

```bash
python -m harness.cli run --suite v2 --model local:<id> --base-url <url> \
  --budget pilots/my-budget.json --pricing pilots/my-pricing.json --repeat 5 --record recs/
python -m harness.cli run ... --resume runs/<batch-id>/batch.json   # same flags
```

## 5b. Multi-model selection runner and one-command reproduction

To run one or more pinned `selections/*.json` tracks across multiple models under a frozen `run-manifest.json`, atomic `run-state.json` checkpoints, shared retry logging (`retry-log.jsonl`), optional zero-price guards and request pacing, and automatic `summary-report.json` / `summary-report.md` generation:

```bash
python -m harness.cli run-selection --manifest my-selection-run.json --dry-run
python -m harness.cli run-selection --manifest my-selection-run.json --output-dir runs/release-run
python -m harness.cli run-selection --manifest my-selection-run.json --output-dir runs/release-run --resume
```

The run lives in `<output-dir>/run-<manifest_sha12>/`. A spec is frozen into a
manifest whose digest covers every setting, pin, price and the harness source
and revision, so a changed spec, task, budget or harness is a different run
directory: `--resume` there finds no checkpoint and refuses, and nothing is
pooled. Rules the runner enforces:

- `spending_limit_usd` is one limit for the whole run. Each (model, selection
  group) slot has its own ledger whose limit is what the other slots have not
  committed; a slot that cannot start under it is `budget_stopped`. The limit
  needs `input_per_mtok` and `output_per_mtok` on every model; a model without
  prices is refused, never run unbounded. Token caps are per attempt and per
  slot batch.
- `--resume` continues `running`, `interrupted` and `incomplete` slots from
  their batch and ledger (an in-flight request becomes unverified worst-case
  spend) and never re-runs a scored, crashed, interrupted or provider-error
  attempt. `completed`, `provider_quota`, `skipped_quota` and `budget_stopped`
  slots are final. A second runner on the same run directory is refused by the
  lock, as is starting again without `--resume`.
- A slot is `completed` when every planned attempt was attempted, including
  attempts that ended `provider_error`. `all_scored` in the result says whether
  every planned attempt has a score. The exit code is 0 only when every slot
  is completed, every attempt is scored and every requested replay matched;
  otherwise 2 (130 after Ctrl-C).
- A provider quota stop marks the model's remaining slots `skipped_quota`
  without a request. Provider-error attempts are retained and are not retried
  by `--resume`; collecting them again needs a new manifest (set
  `supersedes_manifest_sha256`).
- Two model entries may not name the same provider and model, and labels must
  map to distinct directories.

For one-command offline reproduction (schema check, generated-suite verification, reference execution, and deterministic recording replay) or manifest-driven reproduction:

```bash
python -m harness.cli reproduce --selection selections/challenge.json --output-dir runs/reproduce
python -m harness.cli reproduce --manifest my-selection-run.json --output-dir runs/reproduce-live --resume
```

`reproduce` writes `reproduction-report.json` next to the run and exits 0 only
when `ok` is true. A second `reproduce` into the same output directory is
refused unless `--resume` is given (it then re-verifies and makes no new
attempt); use a fresh `--output-dir` for an independent reproduction. Two
reproductions of the same checkout agree on the manifest digest, every
`final_state.json` and `summary-report.md`; batch ids, run ids, timestamps,
durations and paths differ. The manifest digest includes the Git revision, so
a source archive without `.git` produces a different run directory name.

## 6. Report

```bash
python -m harness.cli report --runs-dir runs/pilot --pricing pilots/my-pricing.json
```

Per cohort: planned, recorded, scored, not-run and interrupted attempts;
infrastructure errors (never in denominators); safe success per task, per
family and for the suite with a lineage-level Hoeffding interval (template
lineages are the independent unit; declared weighting and qualifications are
printed); pass^k; durations, model calls and tokens (unknown usage counted
separately, never as zero); observed cost; each ledger's observed plus
unverified spend. No ranking.

## 7. Replay

Use `python -m harness.cli replay <run-dir>` to inspect a saved trace.
Use `rerun --recording <file>` below to execute the recorded model replies
through the harness and check reproducibility. Neither operation samples the
model again. Replayed attempts are excluded from model reports and must not
be counted as additional repeats or evidence of model consistency.

```bash
python -m harness.cli rerun --recording runs/pilot-recordings/<model>/<task>-r0.recording.json
python -m harness.cli rerun --browser-mode direct --recording ...   # browser recording, in-process
```

Replays make no network call, cover every session, refuse altered prompts,
tools, configuration or truncated recordings, and exit 0 only if status and
scores match. Exit 1 is a result mismatch; exit 2 is a recording that cannot
be used: unreadable, incomplete, for a changed task, prompt, tool list or
harness source, or edited after it was written (a finished recording carries
`content_sha256` over its header, steps and expected verdict; the digest
detects damage and edits, it is not a signature). Any harness source change
therefore makes earlier recordings exit 2. Browser replays reproduce every
observation (the engine is deterministic; no rendering or timing dependence).

## 8. Failure review

```bash
python -m harness.cli review-failures --runs-dir runs/pilot --out runs/review.json
```

Read every failed, provider-error, harness-error, budget-stopped and
interrupted attempt (`replay runs/<batch>/<run-id>`) and a sample of passes.
Labels keep model decisions, provider failures, harness and grader defects,
simulator defects, interface (browser) defects, infeasible tasks, ambiguous
tasks, recovery failures, privacy leakage, unauthorized actions and premature
stopping apart. A genuine task defect: fix the generator, bump its family
version, regenerate, re-admit, mark affected results invalid (original
artifacts kept), and rerun only the comparisons that depended on it under a
new authorization.

## 9. Compare

```bash
python -m harness.cli compare --runs-dir runs/pilot --left local:<a> --right local:<b>
```

`compare` refuses cohorts with different suites, task hashes, repeat plans,
incomplete coverage or settings other than model identity, and reports
paired lineage differences with a conservative bound. It is not a leaderboard.

## Retention and storage

`artifacts list|prune|delete|backup|restore --root runs ...`. Pruning removes
traces, HTML replays and final states of old runs but keeps every summary,
batch file and ledger, and writes `retention.json` saying which runs can no
longer be inspected step by step. Every command refuses paths outside the
artifact root and symlinks.

## Free-tier endpoints

Before using a free endpoint, record its account-specific request/token quotas
and data-use terms alongside the plan. A task attempt can require many API
requests; a daily request allowance is not a daily task allowance. Use only
endpoints confirmed free for the selected account and model, with no paid
fallback or automatic model substitution. Keep rate-limit failures visible
as provider failures, not model scores, and use the documented recovery rules
rather than silently retrying or discarding affected attempts. If a quota stop
leaves one model with fewer completed attempts, report its planned and scored
coverage and do not present the incomplete cohorts as a paired comparison.
Reserve private held-out tasks for endpoints whose data-use terms meet the
evaluation policy.

## Adding another model later

Write a plan with only the new model and the same suite, repeats, budgets and
caps. Task hashes, tool and prompt fingerprints and the grader stay identical
(`tests/test_budget.py::PlanExecution::test_adding_a_model_changes_no_task_or_grader_fingerprint`).
