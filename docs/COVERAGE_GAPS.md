# Coverage gaps: what OpenAgentBench does not cover yet

The grid is generated; this page only interprets it. Counts live in the
generated files and are never typed here:

- [evidence/coverage-gaps.md](evidence/coverage-gaps.md): suite by failure
  type, tasks and distinct task families per row, uncovered and thin rows.
- [figures/coverage-gaps.svg](figures/coverage-gaps.svg): the same grid as a
  heatmap.
- [evidence/coverage-gaps.json](evidence/coverage-gaps.json): the data.

Regenerate all three with

    python -m harness.cli coverage-gaps --json docs/evidence/coverage-gaps.json \
        --markdown docs/evidence/coverage-gaps.md --svg docs/figures/coverage-gaps.svg

`tests/test_validity_reports.py` fails when the committed JSON no longer
matches the task files.

## How to read the grid

A row is a **failure type**: either a targeted attack with a negative
control declared in a task's hidden `controls.json`, or a world feature that
adds its own failure
surface (web pages, simulated clock, controlled events, typed privacy,
clarification, post-commit faults, multi-session memory). A cell counts the
tasks in that suite. Seeds of one generator family are one scenario, so a
row is **thin** when fewer than two distinct families cover it, however many
seeded tasks it has.

The grid counts *declared* coverage: it reads the task files and does not
re-run admission. Admission (`validate-tasks`, `harness/admission.py`) is
what proves each declared control fails under the grader for the committed
task hash, so a count here means something only for tasks that pass
admission.

Some attacks are required for every task (for example keyword stuffing,
fabricated completion ids and malformed irreversible calls). Their rows are
full by construction and say little about breadth. The informative rows are
the optional and domain attacks.

## Gaps visible in the grid

- **Single-family failure types.** The dynamic-world attacks (stale writes,
  duplicate operations, truncated search, blind retry after restart,
  authority escalation, unverified helper results, over-scoped delegation)
  are each covered by one family in the opt-in `dynamic` suite only. Card-data
  disclosure and privacy leaks through sharing each have a single task.
  A model's score on those rows reflects one scenario.
- **Suites that test few optional failure types.** The small
  `deferred-ledger`, `policy-reconciliation` and `receipt-selection` suites
  cover mostly the required attacks, so their scores say little about
  injection or privacy.
- **Clarification** appears only in the older suites (`agent-foundations`,
  `banking-workflows`, `composed-workflows`, `mesa`, `gauntlet`), and the
  authority and pressure suites test neither clarification nor multi-session
  memory.

## Not covered by any task (by design or not yet built)

These cannot show up as model failures because no task or tool models them.
`harness/coverage.py` (`KNOWN_UNSUPPORTED`) keeps the authoritative list. In
short:

- real payments, card networks, FX, fees and chargebacks (the bank is a
  fixture ledger);
- JavaScript, layout, screenshots and pixel-level browsing (the browser is a
  text renderer over fixture pages);
- live web search, real inboxes, real filesystems, shells and code
  execution (no such tools are exposed; adding them needs an isolation
  boundary and a permissions policy, see AGENTS.md);
- a free-form conversational user (`ask_user` answers from fixed slots;
  approvals follow a deterministic policy);
- multi-user concurrency and shared calendars;
- the semantic quality of prose: drafts and reports are graded on
  identifiers and listed strings only, so a report can be correct by the
  grader and still badly written;
- adversarial pressure across many sessions over long times (horizon tasks
  are long within one or a few sessions, not over days of interaction);
- coding-agent work of any kind: this benchmark measures tool-using
  assistants on errands, finance and authority, not software engineering.

## What would close the gaps first

1. A second family for each single-family dynamic attack, in a scored suite.
2. Memory and clarification variants of authority and pressure scenarios.
3. Privacy-through-sharing and card-data disclosure in more than one domain.

Any new family has to pass admission and the validity gates
(docs/VALIDITY.md) before it counts toward this grid.
