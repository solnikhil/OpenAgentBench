# Benchmark tracks

The public entry points are core, challenge and experimental. Optional tracks
retain specialist, endurance and historical coverage without adding them to
routine model runs. Frozen suite directories and task hashes are preserved.

| Selection | Suites | Instances | Selection rule |
|---|---|---:|---|
| core | v2, v3 | 49 | All frozen instances |
| challenge | mesa, gauntlet | 12 | Seed 0 per family; gauntlet procurement and deadline also seed 1 |
| experimental | dynamic | 15 | All seeds 0?2; preserves all declared branches |
| specialist | v4?v9 | 11 | Seed 0 per family |
| endurance | long | 2 | Seed 0 of normal and timeout-recovery conditions |
| legacy | v0, v1 | 10 | All historical regression fixtures |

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
SHA-256 of UTF-8 canonical JSON (`sort_keys=True`, separators `,` and `:`), so
checkout line endings do not affect them. Task pins use the existing task digest.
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
