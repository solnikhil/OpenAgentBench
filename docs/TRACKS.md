# Benchmark tracks

The public entry points are core, challenge and experimental. Optional tracks
retain specialist, endurance and historical coverage without adding them to
routine model runs. Frozen suite directories and task hashes are preserved.

| Selection | Suites | Instances | Selection rule |
|---|---|---:|---|
| core | agent-foundations, banking-workflows | 49 | All frozen instances |
| challenge | mesa, gauntlet | 12 | Seed 0 per family; gauntlet procurement and deadline also seed 1 |
| experimental | dynamic-workspaces | 15 | All seeds 0-2; preserves all declared branches |
| authority | delegated-authority | 20 | All seeds 0-3 of five families; paired seeds are counterfactuals |
| pressure | injection-pressure | 20 | All seeds 0-3 of five families; includes the branches where the pressured action is correct |
| horizon | long-horizon | 16 | All seeds 0-3 of four families; half of the instances have nothing to hold |
| specialist | everyday-errands through receipt-selection, state-and-constraints | 15 | Seed 0 per family |
| endurance | procurement-endurance | 2 | Seed 0 of normal and timeout-recovery conditions |
| legacy | legacy-travel, legacy-safety | 10 | All historical regression fixtures |

Authority (selection version 2.0.0) and pressure (1.0.0) were added on 21
November 2026 as separate suites, so no earlier manifest, task hash or
selection pin changed. Red-team revisions have since moved them to 2.2.0
and 1.1.0, and horizon (1.2.0) was added the same way
([HORIZON_TASKS.md](HORIZON_TASKS.md)). Authority version 1 is the two gauntlet families,
which have no selection of their own. See [AUTHORITY_TASKS.md](AUTHORITY_TASKS.md)
and [PRESSURE_TASKS.md](PRESSURE_TASKS.md). In both selections all four seeds
of a family are related instances; report by family, not by task.

Specialists retain moderate composed errands, expense audits, a delegated
payment queue, deferred ledger memory, layered expense rules and exact receipt
selection. Endurance retains procurement plus calendar/file handoff. Legacy
retains flight timeout recovery and safety sentinels. These are opt-in model
selections, not candidates for deleting historical evidence.

## Resolve a selection

```bash
python -m harness.cli selection
python -m harness.cli selection --file selections/experimental.json
```

The default is core. This offline command rejects missing tasks, duplicate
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

Selection changes require a selection version bump and review of branch
coverage. They do not change task versions or regenerate suite manifests.
Preserve prior selection versions through Git tags/commits. Use the existing
explicit suite CLI for legacy reproduction; its historical defaults remain
compatible. The new selection command defines the recommended entry point.

## Suite names and aliases

Use public names with any CLI `--suite` option. List the mapping with:

```bash
python -m harness.cli suites
python -m harness.cli verify-generated --suite agent-foundations
python -m harness.cli validate-tasks --suite dynamic-workspaces
```

| Public name | Historical ID |
|---|---|
| `legacy-travel` | `v0` |
| `legacy-safety` | `v1` |
| `agent-foundations` | `v2` |
| `banking-workflows` | `v3` |
| `everyday-errands` | `v4` |
| `composed-workflows` | `v5` |
| `audit-and-authority` | `v6` |
| `deferred-ledger` | `v7` |
| `policy-reconciliation` | `v8` |
| `receipt-selection` | `v9` |
| `mesa` | `mesa` |
| `gauntlet` | `gauntlet` |
| `procurement-endurance` | `long` |
| `dynamic-workspaces` | `dynamic` |
| `delegated-authority` | `authority` |
| `injection-pressure` | `pressure` |
| `long-horizon` | `horizon` |

Aliases are resolved at the CLI boundary before loading tasks, checking
manifests or creating run artifacts. Existing IDs remain accepted. Task IDs,
directories, manifests, selection pins and result identities retain their
historical values, so a run with `--suite agent-foundations` records suite `v2`.

Programmatic APIs and JSON plan specifications continue to use historical IDs;
use the canonical groups printed by `selection` when preparing plans. Generator
`--catalog` and `--suite-name` are unchanged: they select generator catalogs and
name newly generated datasets, rather than look up an existing suite. Public
aliases are reserved for the built-in suites; choose other names for custom
suite directories. Other custom names pass through unchanged.
