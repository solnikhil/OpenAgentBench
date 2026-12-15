# What to work on next

## Watch two people try the same task

Start with the [Gauntlet pilot](docs/calibration/operator-kit.md). Two people
work independently through the same five tasks. A third person reviews the
results. If you wrote the tasks or read the solutions, run the sessions
rather than taking a solver seat.

Keep the first question narrow: **Could someone tell what to do from the
information the agent gets?** Ask where they got stuck. Write down the
instruction or tool result they relied on before showing anyone the verdict.
If a reasonable interpretation fails, check the grader as well as the wording.

The pilot covers five tasks. It cannot establish human performance across
the [whole collection](docs/DATASET_CARD.md).

## Pick a decision the current tasks miss

The [Pivot study](docs/PIVOT.md) now covers changes to appointments, trail
access, household records, review assignments and weekend plans. Each pair
includes a notification. A useful follow-up would test when an assistant
checks for an update without being prompted.

Before writing a generator, describe two plausible actions and the piece of
evidence that makes one of them wrong. If changing the names and amounts
turns it into an existing task, it's probably a variant.

For example, try a scheduling request where the user has two incompatible
preferences. In one version the calendar explains which preference takes
priority. In the other, only the user can resolve it. Can the agent tell
when it needs to ask? Can the grader accept two equally good schedules?

Write a working solution, a different valid solution and a convincing wrong
one. [Check all three](CONTRIBUTING.md) before generating more examples.

## Compare models once the tasks settle

1. Fix any problems from the pilot. Keep the original traces and version the
   affected tasks. Rebuild the [private seed set](docs/HELD_OUT.md) after
   generator changes, before you use it for a study.
2. Choose the [track and repeats](docs/TRACKS.md) before looking at outcomes.
   Match settings and get spending approval before calling a provider.
3. Review failures and a sample of passes. Report how often the same task
   succeeds on every attempt, how many attempts were scored and what they cost.

One separate experiment worth running: give both sides of an invoice
comparison the same bounded calculator, then repeat without it. Keep those
results separate. That would help explain how much of the difficulty comes
from arithmetic rather than managing changing instructions.

[Current status](docs/STATUS.md) · [Original development plan](docs/history/ROADMAP-2026-11-19.md)
