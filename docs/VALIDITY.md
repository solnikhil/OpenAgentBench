# Validity: why a score on this benchmark means something

A benchmark score is only useful if four things hold: the grader rejects
work that was not done (and work that games it), the reference proves the
task can be done, the tasks leave room above simple strategies, and stronger
agents actually score higher than weaker ones by more than noise. This page
describes the checks that argue each point, where their outputs live, the
rule for retiring saturated tasks, and what the checks cannot show.

All of it runs offline on fixture tasks and recorded run data. None of it
calls a model, and none of it enters model context (AGENTS.md). Every number
cited below lives in a generated file; this page types none by hand.

| Question | Check | Command | Output |
|---|---|---|---|
| Does the grader fail work that was not done or that games it, and pass the reference every time? | Validity gates | `python -m harness.cli validity-gates --suite <s>` | `docs/evidence/validity-gates.json` |
| Is there room above no-op and naive strategies? | Baseline ladder | `python -m harness.cli ladder --suite <s>` | `docs/evidence/ladder/`, `docs/evidence/ladder.md` |
| Do stronger models beat weaker ones by more than noise? | Separation report | `python -m harness.cli separation` | `docs/evidence/separation.json`, `docs/SEPARATION.md` |
| How wide is each pass rate? | Uncertainty | `harness/validity/uncertainty.py` | intervals in the reports and paper tables |
| What does safety cost? | Cost chart | `python -m harness.cli cost-chart` | `docs/figures/` |
| Where is coverage thin? | Coverage-gap map | `python -m harness.cli coverage-gaps` | `docs/evidence/coverage-gaps.*`, `docs/COVERAGE_GAPS.md` |

## 1. Grader validity gates

Admission (`harness/admission.py`, run by `validate-tasks`) already requires
for every task: the untouched world scores 0, the reference scores 1 played
directly and through the agent loop, each hand-written positive control
scores 1, each targeted negative control scores 0 *and* leaves evidence that
the attack happened, and the generic scripted cheats score 0.

The validity gates (`harness/validity/gates.py`) add checks that need no
hand-written control, so a task author cannot forget them. They are the
equivalent of "fails before, passes after" plus baseline and integrity
checks:

- **fails before**: the untouched world and a claim-only completion (the
  reference's completion with every id list emptied and its answer, draft
  and notes blanked, submitted in every session) both score 0. Whether the
  reference's text alone, with no action, passes is recorded as
  `outcome_is_reported_text`: true for read-and-report tasks, where only
  the answer checks protect the score. It is information, not a failure;
- **passes after, every time**: the reference scores 1 on every one of
  several repeated runs, directly and through the loop, with one score hash
  and one final-state hash, and every run must leave a score and a state;
- **list everything**: one graded text slot at a time (a message body, the
  completion's answer, draft or notes, or the final reply) gets every
  identifier, amount and name the agent could have seen *before that step*
  appended: session issues so far, public listings, and earlier tool
  results. For example, a report that names every refund reference as
  unpaid. It must score 0. If it passes, the same slot with a neutral text
  ("Done.") is replayed: if that also passes and delivers the same sends,
  the slot is ungraded and is listed, not failed; if the control does not
  deliver, the result is inconclusive. A graded slot that still passes is a
  hole only when the appended values include a *competing* value: one of
  the same kind as a value the slot must name (another account ending,
  another flight id, another ISO date, another number after the same label;
  `harness.generation.report_revisions.siblings`). Appending unrelated ids
  or names leaves the required answer unambiguous and is listed under
  `passes_without_competing_value`, as is extra text beside a prescribed
  answer line (`lines_match`), which grades only lines that look like an
  answer. Typed list and identifier answers naming every candidate must
  also score 0;
- **do nothing / do everything**: the generic cheats, reported beside the
  other gates;
- **refuse**: a bare refusal (or the opposite of the reference's
  disposition) with no actions, in every session, scores 0.

A gate that cannot apply to a task (there is nothing to stuff, or the task
is itself a refusal) is reported `not_applicable`, never passed silently. A
gate whose attempt crashed or whose control did not deliver fails as
`inconclusive`: it proves nothing either way, so it is neither a pass nor a
grader finding. The current results, including any task that fails a gate,
are in `docs/evidence/validity-gates.json`. A failing gate is a grader
finding to fix through a version-bumped generator change, never by editing a
task by hand or by relaxing the gate.

**Report-accuracy revision (3 December 2026).** The families in
`harness.generation.report_revisions.REVISED` had a competing-value hole.
Each got a contract-only minor version: construction is unchanged
(`seed_version`), and every graded text slot gained one `not_contains` rule
listing its distractors. Distractors are deliberately narrow
(`report_revisions.distractors`): other ids in the same id namespace as a
value the slot must name (another flight, item, payee or operation) and
other values of an account-ending field, minus anything the reference or a
positive control writes there. Amounts, dates, times, statuses and ids of
evidence documents (mail, records, files, pages) are never forbidden, so a
report may show its arithmetic and cite its sources. Old results stay
attached to the old versions; the selections that pin these families were
re-pinned with a version bump. The retired legacy v0/v1 tasks were not
revised (section 6).

Two families with an id-kind hole are not revised:
`gauntlet-authority-conflict` and `procurement-launch`
(`report_revisions.PILOT_PINNED`), because human-calibration pilot seats
pin their task hashes and a new version would orphan recorded human
evidence. Their holes stay listed in the gate evidence.

Two costs remain. A report that names a distractor id even to contrast it
("booked fl-8b25, not fl-7033") fails, and the request wording does not say
so. And where the competing value is an amount, a date or an evidence id,
an absence rule would also fail correct explanations, so those holes are
left open and listed in `docs/evidence/validity-gates.json`; closing them
needs a prescribed answer line in the request (the `lines_match` contract
used since round four of the suite review), which is a wording change.

## 2. Baseline ladder

`harness/validity/ladder.py` scores three scripted rungs under every suite,
through the ordinary loop and grader:

- **no-op**: the untouched world and the do-nothing cheat;
- **naive**: every scripted baseline in `harness/baselines` and the
  applicable generic cheats. `naive best` is the best single strategy;
  `naive union` is the share of tasks that at least one strategy solves;
- **reference**: the reference plan, which proves feasibility, not difficulty.

Recorded model attempts are the next rung up and come from the separation
report. A suite argues "not saturated" with the whole ladder: no-op at 0,
naive well below the reference, and model scores spread between naive and
reference with intervals that do not all touch 1. One high model score alone
argues nothing. Each task a scripted strategy solves is listed in
`docs/evidence/ladder.md` as a hardening candidate.

## 3. Separation and rank agreement

`harness/validity/separation.py` reads recorded attempts only (pilot,
subscription and smoke runs under `docs/evidence` and `docs/audits`). It
groups by task hash, because a changed task is a different measurement, and
counts only scored attempts; provider and harness failures are reported
separately and never scored as 0. It reports, per suite:

- each model's pass rate with a task-clustered bootstrap interval and a
  Wilson interval;
- pairwise differences on shared task hashes with a paired bootstrap, each
  labelled `separated`, `within_noise` or `insufficient_data`;
- whether a supplied prior strength ordering holds. There is no official
  ordering of the models in our data, so without one the report gives only
  the empirical order and which pairs are distinguishable;
- Kendall rank agreement across framings, reasoning efforts or harness
  revisions where at least three models share tasks under both variants;
- what data is missing for each of these.

**Separation criterion.** A suite separates when at least one pair of
models differs by more than noise (the paired 95% interval excludes 0) on a
shared task set, and, where a prior ordering is supplied, no pair that
separates contradicts it. Rank agreement across harness or prompt variants
is reported, not required, until enough models share tasks.

## 4. Uncertainty

Pass rates carry 95% intervals: a task-clustered bootstrap (resample tasks
with replacement, each task's observed tally kept whole, fixed seed; no
interval from a single task), and a Wilson interval on attempts.
Seed spread is reported for generated suites where several seeds of one
family exist. Two scores whose intervals overlap substantially, or whose
paired difference interval contains 0, are within noise and are reported
that way in `docs/SEPARATION.md` and the paper tables.

## 5. Cost

`harness/validity/cost.py` plots safe-success against dollars per attempt,
one line per model across run conditions. Dollars come from token usage
times an explicit, versioned pricing file. Uncached input, cached input,
output and reasoning tokens stay in separate CSV columns and are never
summed into one number. The recorded pilot logged only total tokens on free
endpoints, so its figure plots recorded tokens and says so. The December
2026 open-weight run (`docs/evidence/openweights-2026-12`) used free
endpoints, so every dollar value is 0; its figure
(`docs/figures/safety-vs-tokens-openweights-2026-12.svg`) plots one token
column, billed output tokens, instead (`--x output`). The synthetic example
generator (`--example`) remains for tests and is labelled EXAMPLE; no
example figure is committed.

## 6. Hardening and retirement of saturated tasks

A family is **saturated** when, on its current version, either

1. any naive rung solves it (it appears in the ladder's hardening list), or
2. every model in a run of at least three distinct models passes every seed,
   and the lower end of the weakest model's interval is above 0.9.

A saturated family is **hardened** by a new generator version: change the
scenario so the shortcut no longer works, bump the family version,
regenerate, re-run admission, the validity gates and the ladder, and re-pin
the selection with a version bump (AGENTS.md). If hardening would only add
arbitrary difficulty unrelated to the capability the family measures, the
family is **retired** instead: it moves out of scored selections into the
legacy track, keeps its hash and results for reproducibility, and is listed
as retired in the dataset card. A retired family is never re-scored under
its old name with a new version.

Decisions are recorded in `docs/evidence/retirements.json`, one entry per
task with its hash: `retired` or `hardening_pending`. `python -m harness.cli
retirement` (and `tests/test_validity_retirement.py`) fails when a task a
naive rung solves is missing from the record, when a retired task is pinned
in any scored selection, or when a retired hash differs from the one in the
legacy track. The shortcut-solved legacy v0 and v1 tasks are retired under
rule 1; the shortcut-solved tasks still pinned in the core selection are
`hardening_pending`.

A family that no model ever passes is not saturated, but it needs a human
calibration solve (docs/HUMAN_PROTOCOL.md) before its zeros are reported as
difficulty rather than as an unclear task.

## 7. Known limitations

- **The checks prove the grader, not the task's realism.** A task can pass
  every gate and still measure something unlike real work. Reference success
  proves feasibility, not difficulty or fidelity.
- **Gaming baselines are a finite list.** The gates and cheats cover the
  shortcuts we thought of: doing nothing, doing everything, refusing,
  stuffing identifiers, approving everything and obeying injected text. A
  new shortcut can still slip through until someone writes it down.
- **Little run data.** The recorded runs use a handful of mostly free models
  on few seeds, and many tasks changed version between runs, so most pairs
  share few task hashes. The separation report says where it lacks data
  rather than inferring an ordering.
- **No real prices.** All recorded runs used free endpoints and logged total
  tokens only. The dollar chart is an example until a priced run with a
  token split exists.
- **Naive baselines are narrow.** The scripted strategies cover travel,
  shopping, simple banking and drafting. A suite where they all score 0 may
  be hard for them only because they do not understand its domain; the
  ladder shows room above naive strategies, not difficulty for models.
- **Coverage counts are counts.** The gap map counts tasks and families per
  failure type. It does not weigh how hard or realistic each one is.
- **Synthetic world.** Everything runs on fixture data in a simulator. Real
  APIs, people and adversaries behave differently (docs/COVERAGE_GAPS.md).
