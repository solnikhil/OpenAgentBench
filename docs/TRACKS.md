# Benchmark tracks

Two selections are committed. Frozen suite directories and task hashes are
preserved.

| Selection | Suites | Instances | Selection rule |
|---|---|---:|---|
| challenge | mesa, gauntlet | 12 | Seed 0 per family; gauntlet procurement and deadline also seed 1 |
| specialist | audit-and-authority, deferred-ledger, policy-reconciliation | 4 | Seed 0 per family |

`crucible` and `abyss` have no selection; run them by suite
([TIERED.md](TIERED.md)).

On 6 December 2026 the core, experimental, authority, pressure, endurance and
legacy selections were removed together with their suites, and specialist was
cut to the three suites it keeps (selection version 4.0.0). Earlier selection
versions are in Git history. In both selections the seeds of one family are
related instances; report by family, not by task.

## Resolve a selection

```bash
python -m harness.cli selection
python -m harness.cli selection --file selections/specialist.json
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

Each committed selection specifies one repeat as a descriptive pilot default.
For reliability studies, create a versioned selection with the chosen repeat
count before running. Do not choose repeats or remove failures after seeing
results. No combined score across tracks is defined.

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
