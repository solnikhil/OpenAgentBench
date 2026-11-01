# Human feasibility protocol

Status: **prepared, not run.** No participant has solved any task. No human
feasibility, difficulty or agreement result exists. Agent runs, reference
replays and scripted baselines are never substitutes for this evidence.

## What participants see

`python -m harness.cli solve` runs a person through the same agent loop a
model uses (`harness/human.py`). The participant sees exactly:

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
   participant only types at the `workspace>` prompt.
2. Assign a pseudonymous ID (`participant-07`). Do not record names, emails or
   other identity data anywhere, including notes.
3. Use `pilots/human-assignment-template.json` to assign at least two
   independent participants per v2 family. A family is human-validated only
   when both have attempted it and every disagreement is adjudicated.
4. Run one task per session:

```bash
python -m harness.cli solve --suite v2 --task <task-id> --participant participant-07 --out runs/humans
```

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

## Pending

Recruiting participants, running at least 80 sessions (2 per family for 40
families), and adjudication. Until then every family is "not human-validated".
