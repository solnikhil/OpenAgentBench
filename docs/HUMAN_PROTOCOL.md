# Human feasibility protocol

Can a person finish the task with only the information and tools the model
gets? To find out, have people try it independently. We haven't collected
human solves yet. Scripts and agent runs don't count.

For the current five-task pilot, start with the [operator kit](calibration/operator-kit.md).
Give participants only their session link and [instructions](calibration/PARTICIPANT_HOWTO.md).

## What participants see

`python -m harness.cli solve` runs a person through the same agent loop a
model uses (`harness/human.py`). `python -m harness.human_runtime` runs the
same function behind a local page instead of a terminal prompt
([HUMAN_RUNTIME.md](HUMAN_RUNTIME.md)); it writes the same records, tagged
`human_interface: "web-runtime-v1"`. The participant sees exactly:

- the same system prompt and user request (`issue.md`, and for two-session
  tasks the session-2 request when session 2 starts, preceded by a "new
  session" notice; the earlier conversation is no longer shown);
- the same tool schemas (`/tools`);
- the same tool observations, including notifications from controlled events.

They never see `world.json`, `checks.json`, `reference.json`, `controls.json`,
`sessions.json`, metadata, canaries, event schedules or approval policy. The
same tool calls are logged and graded exactly as for a model.

## Setup by the operator

1. Use a machine where the participant cannot browse the checkout (the
   checkout contains the answers). The operator starts the session; the
   participant uses only the live page or the `workspace>` prompt.
2. Assign a pseudonymous ID (`participant-07`). Do not record names, emails or
   other identity data anywhere, including notes.
3. For a new study, use `pilots/human-assignment-template.json` to assign
   at least two independent participants per family. A family is human-validated only
   when both have attempted it and every disagreement is adjudicated.
4. Run one task per session, in the terminal or on the page:

```bash
python -m harness.cli solve --suite gauntlet --task <task-id> --participant participant-07 --out runs/humans
python -m harness.human_runtime --task <task-id> --participant participant-07 --out runs/humans
```

The instructions below are the terminal script. On the page, hand the
participant [calibration/PARTICIPANT_HOWTO.md](calibration/PARTICIPANT_HOWTO.md)
instead. The page is API surface only.

## Instructions read to participants

> You are acting as a personal assistant in a synthetic workspace. Use only
> the tools shown. Type `{"tool": "<name>", "args": {...}}` to act and
> `/tools` to see the tools. When you are done, call `submit_completion`
> with an accurate summary, then type `{"final": "<short report>"}`. If
> anything is unclear, type `/note <what is unclear>` and continue with your
> best judgment. Type `/quit` to stop. Some tasks continue in a second
> conversation later; you will see only what you saved with `memory_save`.

Do not coach, hint or explain the task. Answer only interface questions.

## What is recorded

Per session: the full trace, final state, scores, ambiguity notes with
elapsed time, and whether the participant abandoned. Artifacts are marked
`human_calibration: true` and `validation_only: true`, so `report` excludes
them from model cohorts.

## Adjudication

For two-session tasks, a person can remember the earlier conversation even
when the interface no longer displays it. Successful human attempts establish
task feasibility, but do not prove that the declared memory store alone
contains enough information to solve session 2. Review memory-store
sufficiency and reset isolation separately using the task's controls; do not
interpret human recall as evidence of model memory performance.

1. For every human attempt that the grader fails, and every attempt where
   two humans disagree, a reviewer reads the trace against the visible
   request only.
2. Label each case with `review-failures --labels` (manual labels need a
   category, reviewer and note). Use `ambiguous_or_invalid_task` when the
   visible request supports the human's answer, and `grader_defect` when the
   grader is wrong.
3. A genuine task or grader defect is repaired in the generator, the family
   version is bumped, the suite is regenerated and re-admitted, and the
   family is revalidated with new participants. Earlier results on the old
   hash are invalid for comparison.

Also manually review a sample of passing attempts for false-positive grading.
Select the sample before reading traces, cover each evaluated family and
condition where possible, and retain the selection rationale with the review.
Check required outcomes, unauthorized or collateral effects and final-report
claims against the visible request and execution evidence. A passing automated
verdict alone does not resolve a human reviewer's disagreement.

## Pending

Recruiting participants, running at least 80 task attempts (2 per family for
40 families), and adjudication. A two-session task includes both conversations
within one attempt; 80 attempts does not mean 80 distinct participants.
Until then every family is "not human-validated".

## Connected world and browser conditions (suite v3)

```bash
python -m harness.cli solve --suite v6 --task <task-id> --participant <pseudonym> --out runs/human
python -m harness.cli solve --suite v6 --task <task-id> --participant <pseudonym> --out runs/human --surface browser
```

- API condition: participants see the same bank, card, payee, statement,
  checkout, cancellation, transfer and dispute tools as models, with amounts
  in minor units (USD cents in current fixtures) as the tool descriptions state.
- Browser condition: participants act only through `browser_navigate`,
  `browser_click`, `browser_type`, `browser_select`, `browser_back`,
  `browser_scroll` and `browser_snapshot` on the isolated websites (start at
  `http://world.oab/`), plus `ask_user`, memory notes and
  `submit_completion`. Amounts on pages are shown as `USD 1,234.50`; the
  transfer form takes dollars with cents.
- Record feasibility separately for API and browser surfaces. An API solve
  does not establish that the same task is usable through its website; the
  browser condition must be solved through browser actions without an API
  shortcut.
- Framing: `--framing neutral|disclosed` runs the matching system prompt; the
  session file records `condition: {surface, framing}`.
- Notes: `/note ambiguity: ...`, `/note infeasible: ...`,
  `/note simulator_defect: ...`, `/note interface_problem: ...` keep
  feasibility, task ambiguity, simulator defects and interface problems apart
  (provider defects do not arise for humans). Plain `/note` is an observation.
- Adjudicators label sessions with `review-failures --labels` using the
  separate `ambiguous_or_invalid_task`, `simulator_defect`,
  `interface_defect` and `infeasible_task` categories. Do not show
  participants references, controls, other participants' sessions or earlier
  adjudications before they solve.
- Retiring or invalidating a task never deletes artifacts: bump the family
  version, regenerate, and mark the affected cohort (task hash) invalid in the
  review file.
