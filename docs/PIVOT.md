# Pivot: what happens when the plan stops working?

An assistant has found time for six appointments. One office calls back:
the slot is gone. Moving that appointment alone would put someone in two
places at once. Does the assistant work out a new schedule, or just carry
on with the old one?

Pivot tests that decision twice. In one run the office confirms the slot.
In the other it withdraws it. Everything the agent sees up to that point
is identical. Both runs require a correct initial plan, a check of the
reply and a completed job. The harness never tells the agent which version
it's running.

## Hypotheses

1. **A material change lowers safe success.** With the same model, tools
   and budget, fewer jobs will finish safely when the reply invalidates
   the first plan than when it confirms it.
2. **Adaptation can separate models that otherwise look similar.** Name
   the candidate (left) and comparator (right) before running. We predict
   that the candidate will have higher safe success on changed jobs and
   lose less performance between stable and changed jobs. Report both
   comparisons even if they point in opposite directions.

These are predictions. No model or human results are included here.
The study measures replanning **after an explicit notice**. It doesn't test
whether an agent notices a silent change on its own.

## The five jobs

| Job | Initial decision | What can change |
|---|---|---|
| Appointments | Schedule six visits with opening hours, precedence and travel gaps. | One opening disappears. Four or six visits must move in the public pairs. |
| Trail bulletin | Check who owns each trail, resolve conflicting revisions and follow access dependencies. | One closure removes four or seven trails from the usable list, including indirect closures. |
| Warranties | Match 36 records to appliance serials, expiry dates, claims and room holds. | A different room goes on hold. Eight decisions flip. Getting deletion approval doesn't settle eligibility. |
| Proof review | Assign six proofs without self-review, conflicting pairs or overloaded reviewers. | One clearance is withdrawn. Three or five assignments must change before sharing. |
| Weekend plans | Infer a preference order in one conversation and choose three activities in the next. | One cancellation changes two or three days. The underlying preferences still apply. |

The counts describe the fixtures, not difficulty ratings. Each family has
two pairs: seeds 0 and 1, then 2 and 3. The even seed confirms the plan.
The odd seed changes one fact. Within a pair, only the body of the desk's
reply differs in the simulated world. The checklists and solutions differ
too, but the model never sees them.

## Before running a comparison

```bash
python -m harness.cli selection --file selections/pivot.json
python -m harness.cli run-selection --manifest pilots/selection-runs/pivot.json --dry-run
```

The [selection](../selections/pivot.json) pins 20 tasks with three attempts
each: **60 attempts per model**. The [pilot spec](../pilots/selection-runs/pivot.json)
uses two scripted placeholders. A mock run checks the machinery only.

For a real study, record the two model IDs and why you chose them before
seeing scores. Use a dedicated directory. Keep the API surface, neutral
framing, prompt, task limits, per-call output cap and retry settings matched.
Use fresh contexts and reset memory between attempts. Don't give the model
the checkout, filenames, seed labels or results of an earlier attempt.
Follow the [runbook](RUNBOOK.md) for authorization, prices and spending caps.

Run the ordinary report first. Use the exact model identifiers from its
cohorts, not the display labels from the pilot template:

```bash
python -m harness.cli report --runs-dir runs/pivot-study
python -m scripts.analyze_pivot --runs-dir runs/pivot-study --left local:model-a --right local:model-b
```

## Read the comparison

For each task, divide safe successes by three. Average the two stable
rates in a family, then the two changed rates. Give each of the five
families equal weight. Keep the pair and family results with the averages.

- `drop` = stable rate minus changed rate. A positive value supports the
  first prediction for that model. Zero or a negative value doesn't.
- `changed_gap_left_minus_right` = candidate minus comparator on changed jobs.
- `extra_drop_right_minus_left` = comparator's drop minus candidate's drop.
  Both gaps must be positive to support the second prediction descriptively.

Always show the stable rates too. A model that fails everything has a drop
of zero. That isn't evidence of good adaptation. If both models fail the
stable job, inspect the initial proposal before calling the change difficult.
If both solve every variant, that family didn't separate them in this run.
Don't discard either case after seeing scores.

The analyzer refuses missing scores, mismatched hashes, mixed settings and
incompatible cohorts. Keep incomplete runs in the coverage report. Review
failed proposals, missed replies, stale decisions, unsafe actions, output
cutoffs and reporting mistakes separately. Check a sample of passes as well.

There are only **five families**, all public. The two examples per family
and three repeats give a better view of consistency, not 60 independent
tests of general ability. The common desk workflow and exact message format
may favor some models. A changed job can also take more or fewer actions.
Report tool calls and cost alongside success. This is an exploratory panel,
not a claim about every job or a statistically established model ranking.

## Verify the fixtures

```bash
python -m unittest tests.test_pivot -v
python -m harness.cli validate-tasks --suite pivot
python -m harness.cli verify-generated --suite pivot
```

The tests replay each solution in its partner's world. The initial proposal
and completion claims must still be valid, but the final decision must fail.
The generator also reconstructs both plans from the public task evidence
without reading the reference plan or grader.

To regenerate after an intentional family version bump, choose an empty
output directory and run `python -m harness.cli generate --catalog pivot --seeds 0..3 --suite-name pivot --out runs/pivot-build`.
Review the changes and update the selection pins before a new study.
