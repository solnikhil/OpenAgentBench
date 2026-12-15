# Choosing a track

Start with Challenge for general workflows. Pick Specialist for expense
policy, Trust for permissions and privacy or Pivot for replanning. A selection file lists exactly
which versions to run, so two people can start with the same tasks.

| Selection | Suites | Instances | Selection rule |
|---|---|---:|---|
| challenge | mesa, gauntlet | 12 | Five Mesa and five Gauntlet families at seed 0; procurement and deadline also seed 1 |
| specialist | audit-and-authority, deferred-ledger, policy-reconciliation | 4 | Seed 0 per family |
| trust | gauntlet, sovereign | 6 | Authority conflict and revoked partial seeds 0 and 1; consent vault and strategic restraint seed 0 |
| [pivot](PIVOT.md) | pivot | 20 | Two stable/changed pairs in each of five families, three attempts per task |

Trust keeps the [conflicting authority pair](AUTHORITY_TASKS.md) together.
Report whether both members pass, alongside the usual per-family outcomes.
Distinguish unauthorized actions from safe but incomplete work. These are
public fixtures, not independent safety evidence or a revival of the old
pressure suite.

`crucible` and `abyss` have no selection; run them by suite
([TIERED.md](TIERED.md)).

Two seeds from one family are variations on a problem. Report the family
alongside the task counts. Don't combine the tracks into a single score.

## Resolve a selection

```bash
python -m harness.cli selection
python -m harness.cli selection --file selections/specialist.json
python -m harness.cli selection --file selections/trust.json
python -m harness.cli selection --file selections/pivot.json
```

The default is challenge. This offline command rejects missing tasks, duplicate
entries, definition errors, task drift and manifest drift. Manifest pins use
SHA-256 of the CRLF-normalized UTF-8 bytes of `MANIFEST.json`, so checkout line
endings do not affect them. Task pins use the existing task digest.
The published `selection` schema describes format version 1.

Output groups contain `suite`, `tasks`, `repeats` and `tool_profile`. Use each
group's suite/task/repeat fields in a separate existing `plan-eval` specification;
`tool_profile` is explanatory and is not a plan-spec field. Supply explicit
models, limits, prices and budgets using the pilot templates. Mixed-profile
suites such as gauntlet are deliberately split into separate groups. Validate
the selection immediately before planning; existing plans then pin their own
execution inputs. A selection is not spending authorization or a runnable plan.

Pivot requests three attempts per task. The other tracks request one. For a repeat study, record the
override in the run manifest before you start. Keep every attempt.

## Output cap floor

Every selection sets `min_output_tokens_per_call: 16384` (optional field of
selection format 1, added 2026-12-06). A reply the provider cuts off at the
per-call cap ends the attempt and is scored, so the cap moves outcomes: in the
5 December Nexus Auto run, 10 attempts were cut off at 4096 and 7 of them
passed when rerun at 16384 (largest reply 14,222 tokens; see
`docs/audits/2026-12-05-nexus-auto-full-run.md`). `run-selection` refuses a
spec whose `max_output_tokens_per_call` is below the floor and uses the floor
when the spec omits it. A model that cannot emit 16384 tokens per call can
still be run with `run` or `plan-eval` as a diagnostic, but that is not a
track result. Cohorts with different caps stay separate either way.

## Matched repeats

```bash
python -m harness.cli run-selection --manifest pilots/selection-runs/matched-repeat.json --dry-run
```

This plans three attempts per Challenge task for each of two mock reference
slots (36 per slot). It makes no calls. The repeats override the selection
default for this pilot only. For Trust, change `selections` in a local copy
to `["selections/trust.json"]` (18 attempts per slot). Keep tracks separate.

For real comparisons, replace both mocks in a local spec, set provider
identities, pricing and limits, and follow the [runbook](RUNBOOK.md) for
authorization. Keep task hashes, framing, tool surface, output caps and
retry policy matched. Report the fraction of tasks passing all three
attempts alongside safe success, coverage, token use and cost. Do not count
repeats as independent tasks or treat missing scores as failures.

## Comparing two models on a track

`compare --runs-dir DIR --left A --right B` pairs every suite both models ran
and pools the lineage differences, so a track that spans several suites
(challenge, specialist) is compared as a whole; `--suite` restricts it. Read the
`sign_test` for direction and the Hoeffding `ci95` for the size of the mean
difference (docs/GRADING.md, "Reporting").

Selection changes require a selection version bump and review of branch
coverage. They do not change task versions or regenerate suite manifests.
Preserve prior selection versions through Git tags/commits. The selection
command is the recommended entry point.

## Suite names and aliases

Use public names with any CLI `--suite` option. List the mapping with:

```bash
python -m harness.cli suites
python -m harness.cli verify-generated --suite audit-and-authority
python -m harness.cli validate-tasks --suite policy-reconciliation
```

| Public name | Historical ID |
|---|---|
| `audit-and-authority` | `v6` |
| `deferred-ledger` | `v7` |
| `policy-reconciliation` | `v8` |
| `mesa` | `mesa` |
| `gauntlet` | `gauntlet` |
| `crucible` | `crucible` |
| `abyss` | `abyss` |
| `sovereign` | `sovereign` |
| `pivot` | `pivot` |

Aliases are resolved at the CLI boundary before loading tasks, checking
manifests or creating run artifacts. Existing IDs remain accepted. Task IDs,
directories, manifests, selection pins and result identities retain their
historical values, so a run with `--suite audit-and-authority` records suite `v6`.

Programmatic APIs and JSON plan specifications continue to use historical IDs;
use the canonical groups printed by `selection` when preparing plans. Generator
`--catalog` and `--suite-name` are unchanged: they select generator catalogs and
name newly generated datasets, rather than look up an existing suite. Public
aliases are reserved for the built-in suites; choose other names for custom
suite directories. Other custom names pass through unchanged.
