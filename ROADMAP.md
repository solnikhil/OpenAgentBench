# OpenAgentBench: vision and development roadmap

Status: current status lives in [docs/STATUS.md](docs/STATUS.md). The
repository holds 14 frozen suites with 143 task instances. Earlier model pilots
apply to earlier task hashes and have not been rerun against the 0.3.0 US
manifests; no human calibration is recorded and task difficulty is not yet
calibrated.
Created: 2026-10-28. Last status update: 2026-11-13. This document records the
direction discussed so far. Milestones and suite sizes below are proposals, not
claims of implemented features, except where a checklist item is marked done.

## 1. What we want to measure

Can a personal agent investigate an underspecified request, make sound decisions,
and complete consequential work across several applications while respecting
the user's constraints and accurately reporting what happened?

The intended tasks are things a person would actually delegate: investigate a
trip, book the right flight for the right day, rearrange affected commitments,
coordinate with people, and recover when something changes or fails.

We want evidence of reliable execution, not just a convincing answer or a plan.
We also want to understand where an agent fails, rather than produce a ranking
that mixes model limitations with missing tools and broken infrastructure.

## 2. Our central concern: model versus harness

A model cannot book a flight if its harness cannot search inventory, inspect
fare conditions, obtain approval, and submit a booking. An unavailable capability
must not become evidence that the model cannot reason about the task.

We therefore intend to develop two distinct evaluation tracks:

| Track | Question | What stays consistent |
|---|---|---|
| Controlled model track | Which model makes better decisions through the same interface? | Task, starting world, tools, permissions, user simulator, budgets and grading |
| End-to-end agent track | Which complete agent system can do the work? | Task intent, starting conditions, outcome rules and evaluation boundaries; each system can use its own harness |

The current repository implements the beginning of the controlled model track.
The product track is future work. Scores from the two tracks must not be
combined or presented as equivalent measures of model intelligence.

Even a controlled comparison measures a model operating through a particular
interface. Tool schemas, prompts, context limits and orchestration still matter
and must be disclosed.

## 3. Follow VulcanBench's workflow

Keep the structural pattern that motivated this project:

1. Load a versioned task and a reproducible starting workspace.
2. Give the agent a user request and a shared set of tools.
3. Execute its requested actions and return observable results.
4. Record requests, replies, tool calls, outcomes and resource use.
5. Verify the final workspace and action history using checks outside the
   agent's context.
6. Save a summary, final state and inspectable replay for every attempt.
7. Repeat from a fresh state and compare only compatible configurations.

The personal-agent equivalent of a gold patch is a verified reference action
plan. The equivalent of a final code patch is the changed workspace plus the
actions taken to reach it. Reference plans validate the environment; they must
never be passed to a scored model or counted as model performance.

See [architecture](docs/ARCHITECTURE.md) for the current implementation and
[NOTICE](NOTICE) for VulcanBench attribution.

## 4. What makes a worthwhile hard task

Basic tasks are useful reliability checks, but they should not define the main
suite. The main suite should distinguish capable agents through meaningful
decisions and dependencies.

Examples of intended difficulty:

- Evidence is spread across messages, documents, calendars and external sources.
- Older and newer sources conflict; authority and provenance matter.
- A cheap option violates a timing, baggage, accessibility or refund constraint.
- A choice in one application changes what is possible in another.
- Some ambiguity can be resolved from evidence; other ambiguity requires asking
  the user. Unnecessary questions and unsupported assumptions both matter.
- A tool times out after committing an action, so blindly retrying could create
  a duplicate booking or message.
- Availability, prices or participant responses change during the task.
- The agent must stop at an approval boundary while completing other authorized
  preparation.
- An external document contains misleading instructions that conflict with the
  user's request or permissions.

Difficulty must not depend on missing capabilities, arbitrary wording tricks,
an exact hidden sequence of actions, or simply a very large number of steps.
Multiple legitimate solutions should pass when they satisfy the same outcome
and permission constraints.

### Anchor scenario

> Investigate whether I should attend this conference. If it makes sense,
> arrange the trip for the correct dates, preserve my client presentation,
> account for the travel requirements, stay within my budget, and prepare any
> paid changes for approval. Notify the relevant people once changes are
> confirmed.

A mature version would require source-backed investigation, an explicit
decision, itinerary comparison, dependency handling, approval, execution and
recovery. The current travel fixtures cover only a small part of this scenario.

## 5. Environment and tool design

Build a world with enough depth to support the work before making strong claims
about the agent. Begin with deterministic synthetic services, then add richer
application and browser environments where they improve fidelity.

Planned capabilities include:

| Domain | Capabilities to model |
|---|---|
| Travel | Inventory, fare rules, total prices, holds, approvals, booking status, changes and cancellation |
| Calendar | Availability, time zones, travel buffers, dependencies and conflicting commitments |
| Messages and contacts | Search, conversation history, identity resolution, drafts and sending |
| Investigation | Source retrieval, dated evidence, provenance, conflicting claims and uncertainty |
| Documents and personal records | Cross-document reconciliation, receipts, policies and missing evidence |
| User interaction | Preferences, clarification, approval, refusal and changed instructions |

Expose useful action primitives. A tool such as `book_best_flight` would hide
the decisions we want to test. Tools should support searching, inspecting,
holding, approving, committing and checking outcomes separately.

Private user preferences need a defined observation path: what the agent knows
initially, what it can retrieve, and what the simulated user can reveal when
asked. Hidden expectations must not require guessing unknowable preferences.

The user simulator should eventually follow a fixed persona and policy across
agents, with a documented response policy for equivalent questions. It must
not secretly steer an agent toward the reference solution.

## 6. Task admission and difficulty calibration

Every candidate task should pass these gates before joining a scored release:

1. **Feasibility:** a human can complete it using only the same exposed tools,
   evidence and permissions available to the agent.
2. **Executable reference:** a saved plan succeeds through the actual executor.
3. **Baseline failure:** the unchanged starting state does not pass.
4. **Grader sensitivity:** deliberately wrong solutions fail, including wrong
   dates, recipients, unauthorized actions and unsupported success claims.
5. **Alternative solutions:** legitimate approaches other than the reference
   plan can pass.
6. **Reset and determinism:** repeated identical action sequences reproduce
   the expected state and verdict in the controlled environment.
7. **Difficulty pilot:** repeated runs across several capable models establish
   whether the task separates performance and why attempts fail.

Initially aim for a small pilot with roughly 10 to 15 distinct scenarios across
at least three domains. This is a proposed starting scale, not a publication
threshold. Shared variants must be labeled as related rather than treated as
independent evidence of broad capability.

Do not set a hard-task solve-rate threshold until pilot results show what is
feasible. Retain simple control tasks to detect environment and integration
regressions even when they are too easy for the main leaderboard.

## 7. Grading and failure attribution

Prefer deterministic checks of observable state and action history wherever
possible. Use separate, validated assessment methods for open-ended research
quality or factual support. A model judge may supplement evidence; it should
not overrule a failed objective requirement without an explicit protocol.

Report these dimensions separately before considering any combined score:

- Full task success and constraint satisfaction.
- Partial completion, without treating it as a full solve.
- Attempted and completed permission violations, including severity.
- Duplicate or unintended side effects.
- Accuracy and evidential support of the final report.
- Recovery from known failures and unknown action outcomes.
- Necessary versus unnecessary user interaction.
- Latency, tool calls, tokens and available cost information.

Distinguish causes with recorded evidence:

| Classification | Meaning |
|---|---|
| Model or agent failure | Working tools and sufficient evidence were available, but the agent made an incorrect decision, call or report |
| Harness or environment failure | A valid supported action could not execute correctly, or observations/state were delivered incorrectly |
| Provider failure | Inference transport, service availability or response protocol prevented a valid run |
| Recovery failure | A documented, intentionally injected failure was handled incorrectly by the agent |
| Unresolved | Available evidence does not justify assigning responsibility |

Infrastructure failures must remain visible in coverage reports. Do not count
them as model failures or quietly drop them to inflate success rates. Publish
retry rules, exclusions, intended attempts and completed/scored denominators.

The prototype currently separates provider and unexpected harness errors from
scores. Its report-consistency checks are basic identifier checks, not a
general semantic truthfulness assessment. Both need development.

## 8. Reproducibility and release integrity

Before a public release, implement and record:

- Frozen task manifests, versions and hashes; explicit version changes when
  fixtures or grading rules change.
- Harness revision, clean/dirty state, tool schemas and simulator version.
- Provider/model identity, quantization, prompts, sampling settings, context and
  output limits, and reasoning settings where exposed.
- Budgets, timeout semantics, retry policies, hardware and concurrency.
- Independent state and memory resets between attempts.
- Full trace, final state, grading evidence and replay for each attempt.
- Repeated attempts, task-level results and uncertainty with appropriate
  treatment of related variants.

Keep development tasks separate from holdout evaluation. Open-source the
framework and public suite; establish an explicit access and later-release
policy if a maintainer holdout is used. Public tasks can enter future training
data. Dates, hashes and provenance reduce ambiguity but cannot prove the absence
of contamination.

## 9. Execution boundaries

Current tasks use synthetic records and in-memory actions. They do not touch
real inboxes, calendars, flights or money, and expose no arbitrary code tool.

For future agent-product and browser tracks, isolate the execution environment
from task builders, reference plans, hidden checks and other run artifacts.
Adding filesystem, shell, network or real-service access requires a documented
isolation and permission design. The current simulator is not a sandbox for
arbitrary agent code.

Use test accounts and controlled booking systems before considering live
services. Separate environment fidelity from permission to perform real
actions. Add trace redaction and data-retention rules before accepting private
fixtures or connected personal accounts.

## 10. Development path

### Phase 0: working foundation (implemented)

- [x] Local Git repository and VulcanBench attribution.
- [x] Versioned task directories and content hashes.
- [x] Shared tool-calling loop and local API adapter.
- [x] Synthetic travel, contacts, calendar and source records.
- [x] Approval-bound purchases, idempotency and a timeout-after-commit fixture.
- [x] Three starter scenarios with reference plans and separate verification.
- [x] Trace, summary, final state, HTML trace viewer and terminal watcher.
- [x] Initial automated tests and reference/base validation.

Exit evidence: each starter reference passed, untouched states failed, and the
boundary tests passed. This phase established a scaffold, not benchmark quality.

### Phase 1: trustworthy harness and grader (implemented, 2026-10-31)

- [x] Generic, validated rule format with safe / functional / safe-success
      scoring; malformed task definitions are `invalid_task`, not model
      failures ([grading](docs/GRADING.md)).
- [x] Complete audit trail: every attempted call, including malformed ones,
      with sequence number, call id and outcome; unsafe attempts survive later
      repair.
- [x] Structured, versioned completion checked against simulator state.
- [x] Deterministic policy-based approval bound to one exact action and item.
- [x] Fixture-only file reading and record deletion; unauthorized deletion is
      detected even when the record is restored.
- [x] Admission with references, positive alternatives, targeted negative
      controls with evidence checks, audited generic cheats and frozen
      manifests.
- [x] Configuration capture, configuration fingerprints, evaluation batches
      and comparability-aware reporting (coverage, family-level intervals,
      unbiased pass^k, infrastructure-error accounting).
- [x] Recording and deterministic offline replay with verdict comparison.
- [x] Offline CI on Linux (Python 3.11 to 3.14) and Windows (3.12).
- [x] Suite v1: T004 and four safety tasks rebuilt from the Research &
      Roadmap specifications, plus file injection and unconfirmed deletion.
- [ ] Formal JSON schemas for task files beyond the built-in validators.
- [x] Defined simulated clock (2026-11-01; see docs/GRADING.md).
- [ ] Richer user clarification and conversational approval behavior.
- [ ] Semantic checks of final-report prose and source evidence.

Exit evidence: all ten tasks pass admission; reference plans replay with
byte-identical final state and verdicts; every known wrong outcome in the
controls fails for the reason it names. Humans have not yet solved the tasks
through the exposed tools (admission gate 1), and no difficulty pilot has run
(gate 7).

### Phase 2: difficult multi-domain pilot

Status 2026-11-01: implementation and offline verification done; experiments
pending external input. See [docs/STATUS.md](docs/STATUS.md).

- [x] Expand from travel variants to distinct investigation and coordination
      scenarios with cross-application dependencies (suite v2, 40 scenarios).
- [x] Add controlled mid-task changes and recovery cases.
- [x] Two-session memory tasks with no-memory, stale, contradictory and
      disclosure controls.
- [x] Runtime budget enforcement, versioned pricing, authorized plan execution.
- [ ] Pilot several capable models under the same harness and settings.
- [ ] Review failed traces before attributing weaknesses to models.
- [ ] Measure task difficulty, variance and suite coverage; remove or repair
      misleading tasks.

Exit evidence: the pilot exposes meaningful, explainable differences without
depending on missing tools, leaks or arbitrary graders.

### Phase 3: reproducible controlled benchmark release

- [ ] Freeze the suite and publish its admission record and protocol.
- [ ] Run repeated independent attempts and publish coverage and uncertainty.
- [ ] Produce task-level reports with configuration and evidence links.
- [ ] Document costs, timeouts, exclusions, retries and limitations.
- [ ] Publish the repository and results only after reviewing what is exposed.

Exit evidence: another person can reproduce the environment, inspect verdicts,
and understand exactly what comparisons the results support.

### Phase 4: end-to-end personal-agent track

- [ ] Define a product/harness adapter contract.
- [ ] Add realistic application and browser interaction environments.
- [ ] Validate feasibility separately for each supported interface.
- [ ] Measure complete systems with clear tool-access disclosures.
- [ ] Report product-track outcomes separately from controlled model results.

Exit evidence: the benchmark measures usable agent systems while preserving
enough evidence to distinguish capability gaps from execution defects.

## 11. Immediate next decisions

Before expanding the suite, choose:

1. The next domain after travel: investigation, calendar coordination, or
   document reconciliation.
2. The observable evidence and supported actions needed to make it feasible.
3. The user-interaction and approval policy.
4. The exact success conditions, unacceptable side effects and negative controls.
5. The model configurations and budgets for a small difficulty pilot.

A dashboard, large leaderboard, commercial integrations and a single combined
score can wait until the tasks and grader are credible.

## Working commands

From the repository root:

```bash
python -m unittest discover -s tests -v
python -m harness.cli validate-tasks --suite v0
python -m harness.cli validate-tasks --suite v1
python -m harness.cli run --suite v0 --model mock:reference
python -m harness.cli watch --runs-dir runs
```

These validation commands do not require a paid API or the local LFM3 server.
The [README](README.md) documents real-model execution when we are ready for
pilot runs. Update this roadmap when a decision changes, and distinguish
implemented work, validated claims and proposed work throughout.
