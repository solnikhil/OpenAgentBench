# Operating runbook: evaluating a model

This is the one workflow for evaluating a model on a frozen suite, from a
clean checkout to a reviewed report. Every step is offline except step 5,
which is the only step that can spend money and which refuses to run without a
written authorization.

## 1. Clean checkout and validation

```bash
git clone https://github.com/solnikhil/OpenAgentBench.git && cd OpenAgentBench
python -m unittest discover -s tests -v
python -m harness.cli validate-tasks --suite v2      # admission + frozen manifest
python -m harness.cli verify-generated --suite v2    # regenerate v2, compare bytes
python -m harness.cli coverage --suite v2            # no task needs an unsupported tool
```

All four must exit 0. `validate-tasks` prints one evidence line per task and a
final manifest line; any drift means a task changed without a version bump.

## 2. Freeze what is evaluated

The evaluated cohort is fixed by these fingerprints, all recorded in the plan
and in every attempt summary:

| Fingerprint | Where |
|---|---|
| Task hashes and suite manifest | `tasks/v2/MANIFEST.json` (`suite_manifest_sha256`) |
| Generator provenance and seed rule | `MANIFEST.json` `provenance`, `seed_selection` |
| Tool schemas and system prompt | `tools_sha256`, `system_prompt_sha256` |
| Harness source | `harness_source_sha256` (actual bytes, includes uncommitted edits) |
| Sampling and budgets | `config` block and `config_fingerprint` of each summary |

Different values form different cohorts. `report` never pools them.

## 3. Write an explicit plan

Copy `pilots/shakedown-template.json` (3 starter tasks, 5 repeats, 3 models,
45 attempts) or `pilots/expanded-pilot-template.json` (every v2 task, 5
repeats, 3 models: 40 x 5 x 3 = 600 attempts). Replace every placeholder:

- each model's exact identifier, endpoint, `api_key_env` (the variable name,
  never the key) and `role` (`strong`, `cheaper`, `weaker`);
- prices per million input and output tokens, copied by a person from the
  provider's current price sheet, with `pricing.pricing_version`, `source`
  and `effective_date`. The harness never fetches or guesses prices;
- `spending_limit_usd`.

```bash
python -m harness.cli plan-eval --spec my-plan.json --out runs/plan.json
```

`plan-eval` makes no network call. It refuses placeholders, literal
credentials, stale manifests and a worst-case ceiling above the limit. The
ceiling is `attempts x max_steps x (max_input x input_price + max_output x
output_price)`; the runtime budget enforces the same per-call caps, so the
ceiling bounds actual spend. Recompute the plan whenever the task count,
repeats or prices change.

## 4. Authorize

Copy `pilots/authorization-template.json`, put the `plan_sha256` printed by
`plan-eval`, the authorizing person and a `spending_limit_usd` no larger than
the plan's limit. Without this file nothing chargeable runs.

## 5. Execute (the only chargeable step)

```bash
export OPENAGENTBENCH_KEY_STRONG=...   # one variable per model, as named in the plan
python -m harness.cli run-plan --plan runs/plan.json --authorization auth.json \
  --output-dir runs/pilot --record runs/pilot-recordings
```

`run-plan` re-verifies the plan against the current harness, prompt, tool
schemas, manifest and task hashes, then runs models one after another. Each
model's ledger limit is the authorization minus what earlier models committed.
Before every request the ledger reserves the worst case (see
`harness/budget.py`) and stops if it could exceed the limit; missing usage, a
usage report above the bound, or an unaccountable request stops the batch
(`budget_unverifiable`). A stopped batch records the remaining attempts as
`not_run`, and later models are skipped. There are no automatic retries.

Single ad-hoc runs use the same enforcement:

```bash
python -m harness.cli run --suite v2 --model local:<id> --base-url <url> \
  --budget pilots/my-budget.json --pricing pilots/my-pricing.json --repeat 5 --record recs/
```

If the process is interrupted, resume the same batch; finished, crashed and
interrupted attempts are kept and never re-run, and an in-flight request is
charged at its worst case:

```bash
python -m harness.cli run --suite v2 --model local:<id> --base-url <url> \
  --budget pilots/my-budget.json --pricing pilots/my-pricing.json --repeat 5 \
  --resume runs/<batch-id>/batch.json
```

## 6. Report

```bash
python -m harness.cli report --runs-dir runs/pilot --pricing pilots/my-pricing.json
```

The report gives, per cohort: planned, recorded, scored, not-run and
interrupted attempts; infrastructure errors (never in denominators); safe
success per task, per family and for the suite with a family-level Hoeffding
interval; pass^k; durations, model calls and tokens (unknown usage counted
separately, never as zero); observed cost from provider-reported usage and
the versioned price; and each batch ledger's observed plus unverified
(worst-case) spend against its limit. It prints no ranking.

## 7. Replay

```bash
python -m harness.cli rerun --recording runs/pilot-recordings/<model>/<task>-r0.recording.json
```

Replays make no network call, cover both sessions of memory tasks, refuse
altered prompts, tools, configuration or truncated recordings, and exit 0
only if status and scores match.

## 8. Failure review

```bash
python -m harness.cli review-failures --runs-dir runs/pilot --out runs/review.json
```

Read every failed trace (`replay runs/<batch>/<run-id>`). Automatic labels
are suggestions with evidence. Record manual labels separately
(`--labels labels.json`, see [grading](GRADING.md#reporting)) for model
decisions, provider failures, harness or grader defects, ambiguous tasks,
recovery failures, privacy leakage, unauthorized actions and premature
stopping. Also hand-check a sample of passes for false-positive grading, and
investigate any task every model passes or fails before calling it easy or
hard. A genuine task defect means: fix the generator, bump its family
version, regenerate, re-admit, mark affected results invalid, and rerun only
the comparisons that depended on it.

## 9. Compare

```bash
python -m harness.cli compare --runs-dir runs/pilot --left local:<a> --right local:<b>
```

`compare` refuses cohorts with different suites, task hashes, repeat plans,
incomplete coverage or different settings other than model identity, and
reports paired family differences with a conservative bound. It is not a
leaderboard.

## Adding another model later

Write a plan with only the new model and the same suite, repeats, budgets and
caps. Nothing in `tasks/` or `harness/` changes, so task hashes, tool and
prompt fingerprints and the grader stay identical
(`tests/test_budget.py::PlanExecution::test_adding_a_model_changes_no_task_or_grader_fingerprint`).
Its cohort is comparable with earlier cohorts exactly when `config_fingerprint`
differs only in the model identity and endpoint host; any harness change
creates a new, explicitly incompatible cohort.
