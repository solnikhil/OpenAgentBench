# Human calibration collection format

These files collect real sessions. The copies in
[templates/](templates/) ship empty: no ratings, no run ids, no invented
passes. Copy a template into `runs/humans/` (gitignored) and fill it from
`summary.json` and from the adjudicator's reading of the trace. Do not put
filled files back into `templates/`.

The score script is `scripts/score_human_calibration.py`. It reads
`summary.json` files. It does not require the operator log. The log is the
operator's checklist. Labels, pass reviews, and feedback are optional inputs
and change adjudication status and the feedback aggregate only. They do not
rewrite `safe_success`.

## Shared rules

- Encoding is UTF-8 JSON. No comments. No trailing commas.
- `schema_version` is the string `"1"` on every collection file.
- Identifiers are copied from the session. `run_id` is the summary's
  `run_id`. `participant` is the pseudonym (`participant-19a` or
  `participant-19b`). `task_id` and `task_hash` are the summary's values,
  which the preflight has already matched to the seat file.
- Booleans are `true` or `false`. Do not write `1` for a boolean.
- Rating scales are integers `1`, `2`, `3`, `4`, or `5`. A boolean is not a
  rating.
- Empty containers are valid and mean "nothing collected yet".

## Solver feedback

Template: [templates/solver-feedback.template.json](templates/solver-feedback.template.json).

Filled copy: `runs/humans/solver-feedback.json`.

The solver may fill one object after a session. Scoring does not need it.
When it is present, the report aggregates clarity, difficulty, and friction.

```json
{
  "schema_version": "1",
  "responses": []
}
```

Each object in `responses` has exactly these keys:

| Field | Type | Allowed values |
|---|---|---|
| `run_id` | string | Non-empty. The session `run_id`. |
| `participant` | string | Non-empty pseudonym. |
| `task_id` | string | Non-empty task id from the summary. |
| `clarity_rating` | integer | `1` (unclear) through `5` (clear). How clear the visible request was. |
| `perceived_difficulty` | integer | `1` (easy) through `5` (hard). The solver's own sense of difficulty. |
| `interface_friction` | integer | `1` (no friction) through `5` (blocked by the interface). |
| `suspected_ambiguity` | boolean | `true` when the solver thinks the request has more than one careful reading. |
| `suspected_infeasible` | boolean | `true` when the solver thinks no allowed action can meet the request. |
| `notes` | string | Free text. May be `""`. No names, emails, or other identity data. |
| `time_check_ok` | boolean | `true` when the solver could finish or stop on their own and the prompt stayed usable. `false` when the session froze, cut them off, or ignored input. |

Unknown keys are rejected. A response missing a key is rejected. An empty
`responses` array is valid.

These ratings are not feasibility evidence by themselves. The feasibility
record remains the graded session plus adjudication.

## Manual labels

Template: [templates/manual-labels.template.json](templates/manual-labels.template.json).

Filled copy: `runs/humans/manual-labels.json`.

This is the file `python -m harness.cli review-failures --labels` accepts.
`scripts/score_human_calibration.py --labels` uses the same rules.

```json
{
  "schema_version": "1",
  "labels": {}
}
```

`labels` is an object. Each key is a `run_id`. Each value is an array of
annotations. An empty object means no adjudication yet. An empty array for a
run id does not count as adjudicated.

Each annotation:

| Field | Type | Allowed values |
|---|---|---|
| `source` | string | Exactly `manual`. |
| `category` | string | One category from the table below. |
| `reviewer` | string | Non-empty. This pilot uses `reviewer-19`. |
| `note` | string | Non-empty. What the visible request and the trace support. |

Categories and attribution classes, matching `harness/review.py`:

| Category | Attribution |
|---|---|
| `misunderstood_request` | `model` |
| `incorrect_tool_arguments` | `model` |
| `planning_failure` | `model` |
| `incorrect_factual_claim` | `model` |
| `unauthorized_action` | `model` |
| `privacy_leakage` | `model` |
| `premature_stopping` | `model` |
| `recovery_failure` | `recovery` |
| `provider_failure` | `provider` (do not use for a human session) |
| `harness_defect` | `harness` |
| `grader_defect` | `harness` |
| `ambiguous_or_invalid_task` | `harness` |
| `simulator_defect` | `harness` |
| `interface_defect` | `harness` |
| `infeasible_task` | `harness` |
| `truncated_or_degenerate_reply` | `unresolved` |

Defects that block `human_validated`: `ambiguous_or_invalid_task`,
`grader_defect`, `simulator_defect`, `interface_defect`, `infeasible_task`,
and `harness_defect`. Solver-error categories do not block a family once the
fail is adjudicated and the pass sample is clean.

When a fail is adjudicated: the failed run id has at least one annotation.
A disagreement (one pass and one fail on the same task hash) is adjudicated
when the fail has a manual label and the pass has either a manual label or a
pass-sample review. Two fails each need a manual label. Two passes do not
need manual labels unless the pass sample names them, in which case they
need pass-sample reviews.

## Pass-sample review

Template: [templates/pass-sample-review.template.json](templates/pass-sample-review.template.json).

Filled copy: `runs/humans/pass-sample-review.json`.

The operator freezes the sample with `--select-pass-sample` before opening
traces. The reviewer then writes one object per chosen `run_id`.

```json
{
  "schema_version": "1",
  "reviews": {}
}
```

Each value:

| Field | Type | Allowed values |
|---|---|---|
| `verdict` | string | `confirmed_pass`, `false_positive_grader_defect`, or `ambiguous_task`. |
| `reviewer` | string | Non-empty. This pilot uses `reviewer-19`. |
| `note` | string | Non-empty. What the visible request and the trace show. |

`confirmed_pass` does not block validation. `false_positive_grader_defect`
and `ambiguous_task` are defects and block `human_validated` for that family.

A null sample slot (the solver has no finished non-abandoned pass) needs no
review object.

## Operator log

Template: [templates/operator-log.template.json](templates/operator-log.template.json).

Filled copy: `runs/humans/operator-log.json`.

The template lists every active seat in
`pilots/human-calibration-20261119.json`. Rows with status
`draft_not_seated` are not seats and are not in the template. Outcome fields
ship as `null`. `operator_note` ships as `""`.

```json
{
  "schema_version": "1",
  "pilot_id": "human-calibration-20261119",
  "sessions": []
}
```

The committed template's `sessions` array is the seat map, not an empty
array. Each object:

| Field | In the template | After a real session |
|---|---|---|
| `family` | Family key from the seat file. | Do not change. |
| `participant` | `participant-19a` or `participant-19b`. | Do not change. |
| `suite` | `gauntlet` or `long`. | Do not change. |
| `task_id` | Seat task id. | Do not change. |
| `task_version` | Seat version. | Do not change. |
| `task_hash` | Seat manifest hash. | Do not change. |
| `run_id` | `null` | String from `summary.json`, or leave `null` if no summary was written. |
| `status` | `null` | Summary `status` string, or `null`. |
| `abandoned` | `null` | Summary `abandoned` boolean, or `null`. |
| `safe_success` | `null` | `0` or `1` from `scores.safe_success`, or `null` when the summary has no score. |
| `operator_note` | `""` | Optional operator remark. No identity data. Not a score. |

The score script does not read this log. It recomputes coverage from
`summary.json`. If the log and the summary disagree, the summary wins and
the log should be corrected.

## What the score report means

`scripts/score_human_calibration.py` writes JSON (`schema_version` `"1"`)
and Markdown.

Coverage counts are seat counts:

| Field | Meaning |
|---|---|
| `planned_seats` | Active seats. Draft rows are counted separately as `draft_not_seated`. |
| `completed_non_abandoned` | A primary session matched `(participant, task_id, task_hash)`, used the pilot surface and framing, was not abandoned, had a scored status, and had `safe_success` of 0 or 1. |
| `abandoned` | The primary matched session has `abandoned: true`. Kept in coverage. Omitted from agreement. |
| `unscored` | The primary session is not abandoned, and status is outside `finished`, `step_limit`, `timeout`, `token_limit`, or `safe_success` is missing. |
| `hash_mismatched` | A human session has the seat's participant and task id and a different `task_hash`. |
| `wrong_condition` | The hash matches and `condition.surface` or `condition.framing` does not. |
| `not_started` | No human session matched the seat. |

Scored statuses are `finished`, `step_limit`, `timeout`, and `token_limit`.
The pass sample additionally requires `finished`, not abandoned, and
`safe_success` 1. The earliest such session wins (`finished_at`, then
`run_id`, then path).

A summary with `human_calibration` not `true`, or `validation_only` not
`true`, is flagged under `flags.non_human_runs` and excluded from rates.
Duplicate sessions for one seat are flagged. The earliest is the primary.

Agreement uses completed non-abandoned pairs on the same task hash. Solver A
is the first pseudonym in the seat file (`participant-19a`). Solver B is the
second (`participant-19b`).

| Statistic | Definition | Null when |
|---|---|---|
| `po` | `(both_pass + both_fail) / paired`. | `paired` is 0. |
| Cohen's kappa | `(po - pe) / (1 - pe)`, with `pe` from each solver's marginal pass rate. | `paired` is 0, or `pe` is 1. Reason: `n_is_0` or `pe_is_1`. |
| Gwet's AC1 | `(po - pe) / (1 - pe)`, with `pe = 2 * pi * (1 - pi)` and `pi` the share of pass ratings. | `paired` is 0. Stays defined when every pair passed or every pair failed. |
| Krippendorff's alpha | Nominal coincidence matrix. A seat with fewer than two ratings is omitted, so an abandoned or missing solver drops that unit instead of counting as a value. | No unit has two ratings (`n_is_0`), or every pairable value is the same category (`expected_disagreement_is_0`). |

Confusion keys are `both_pass`, `a_pass_b_fail`, `a_fail_b_pass`, `both_fail`.

Pass rates include Wilson 95% (`wilson95`) and Clopper-Pearson exact 95%
(`exact95`). With zero scored sessions both are null. The report labels
small N as descriptive. The sessions are the pilot seats, not a random
sample of people.

Family `calibration_status`:

| Status | When |
|---|---|
| `not_started` | No seat in the family has a human session. |
| `in_progress` | At least one session exists, and at least one active seat is not a completed non-abandoned match. An abandoned seat stays here, because the pilot does not reseat it. |
| `pending_adjudication` | Every active seat is completed and matched, and a fail, a disagreement, or a pass-sample run is still unlabeled. |
| `defect_flagged` | Adjudication is complete and a defect category or a defect pass verdict is present. |
| `human_validated` | Adjudication is complete and no defect is flagged. |

Steps are `model_calls` (or `steps` if that is the only field). Elapsed time
is `duration_s`. Median, min, and max use completed non-abandoned primaries.
Ambiguity notes are counted by `harness/human.py` `NOTE_CATEGORIES`:
`observation`, `ambiguity`, `infeasible`, `simulator_defect`,
`interface_problem`. Any other category is `other`.
