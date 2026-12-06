# Held-out setup

**Stale since 6 December 2026.** The committed commitment (stamp `2026-12-06`)
was built over 93 generator families. Twelve suites were removed later that
day, 18 families remain, and the generator tree hash no longer matches. The
set has to be rebuilt and re-committed before any held-out claim. The
narrow-seed-span rule below names four travel templates that no longer exist.

This page is the maintainer procedure for an operator-private novel-seed set.
It does not claim that the set is hidden from someone who has the public
repository. Frozen suites, their manifests, and historical scores stay in
place. The local dev/eval command `split` also stays; that command's own
manifest says the result is not private.

## Access

| Who | What they can read |
|---|---|
| Maintainers | The full private task tree outside git, scored with the live harness, plus this repository |
| A candidate using the public tools | Frozen suites, public generators, and `docs/heldout/COMMITMENT.json`. Public suites are scored through the live tools (`python -m harness.cli solve` and the agent loop) |

`split`, `export-bundle`, and `import-bundle` are public commands. They are
not how this set is distributed. `split_suite` copies the six names in
`TASK_FILES` (`metadata.json`, `issue.md`, `world.json`, `checks.json`,
`reference.json`, `controls.json`) and omits `sessions.json`. Its solver side
also writes `world-visible.json`. `visible_world` drops `id_seed`,
`user_policy`, `user_knowledge`, `faults`, `privacy`, and underscore keys, and
it keeps `events`. A static world-visible file would give the candidate the
event schedules. Do not write that export for the private set, and do not give
one to a candidate.

The candidate does not receive the private seeds, issues, worlds, checks,
references, controls, sessions, or canaries. Do not mount the private directory
into a candidate checkout, a trace, a prompt, or `runs/` that might be
published. There is no hosted scoring service. The maintainer scores the
private tree with the live harness on a runner that can read that directory.
Only the agreed scores leave that runner. Participants on the public protocol
see the system prompt, the issue, tool schemas, and tool observations
(`docs/HUMAN_PROTOCOL.md`). They do not see the world, the checks, the
reference, the controls, the sessions file, or the event schedule.

The private directory is gitignored if it is ever created inside the work tree
(`heldout-private/`). The builder refuses that location. The default path is
`%LOCALAPPDATA%\OpenAgentBench\heldout-private\<date>` on Windows and
`~/.local/share/OpenAgentBench/heldout-private/<date>` elsewhere. Override it
with `OPENAGENTBENCH_HELDOUT_DIR`.

## What is public already

Every generator under `harness/generation/` is in the repository. `generate`
accepts any nonnegative seed. `validate-generators` and `balanced-seeds` search
the first 64 seeds (0 through 63). Reviews name gauntlet seeds 0 through 7, and
the schedule review also names seeds 0 through 15
(`docs/GAUNTLET.md`, `docs/GAUNTLET_REVIEW.md`, `docs/GAUNTLET_REVIEW_V1_0_2.md`).
Materialized files under `tasks/` include the checks and the reference plan.

A seed that has not been written into `tasks/` is unseen relative to the
frozen files. It is still parent-exposed. A reader can regenerate it. Hashes
in the commitment bind the maintainer to a pre-chosen set. They do not conceal
that set from enumeration.

### Secret seed draw (since 2026-12-06)

Builds up to stamp `2026-11-21` took the first free seed at or above 64. That
rule is public and deterministic, so the "private" set was a function of the
repository: regenerating seed 64 (64 and 65 for the account pair) matched all
80 committed hashes of `2026-11-21`. Since `2026-12-06`, `build` draws each
family's first candidate seed from the operating system's cryptographic
random source, in `[64, 64 + 2**20)`. Every registered generator was checked
to build plausible fixtures (all dates 2025-2029) in that range. The four v0
travel templates (`narrow_seed_span_families` in the commitment) move every
date by seven days per seed and overflow on large seeds, so they draw from
`[64, 128)`: those four remain cheap to enumerate. A drawn seed that the
generator rejects, or whose reference fails, is redrawn up to eight times.

The private `index.json` keeps the seeds and a random `seed_salt`. The
commitment publishes `seed_commitment_sha256`, the SHA-256 of the canonical
JSON of the salt and the per-family seed lists. Revealing the salt and seeds
later lets anyone confirm, with `verify_seed_reveal` in
`scripts/build_heldout.py`, that the set was fixed before scoring. The draw
raises the cost of matching the committed hashes from one generation per
family to up to about a million; it does not make the set an independent
holdout, and the generators stay public.

## Labels

The builder keeps these claims separate.

| Label | Meaning |
|---|---|
| `published-materialized` | This family and seed already have a task directory. Diagnostic data. Left untouched. |
| `public-diagnostic-probe` | A public review already inspected this seed, even when the frozen suite kept a smaller range. |
| `inside-public-sweep-window` | Seed 0 through 63. Inside the public sweep. |
| `novel-unseen-seed` | At or above 64, not materialized, and not in the documented probe list. |
| `parent-exposed-public-generator` | The builder file is in this repository. This is the label for every current family. |
| `generator-absent-from-public-tree` | The builder file is outside the repository. Only then may a row be marked `independent_holdout`. |
| `shared-with-public-template` | The lineage string already appears on a public task. A new seed is another instance of that template, not a new family. |
| `lineage-not-in-public-tasks` | No public task uses this lineage. The generator can still be public. |

`independent_holdout_instances` in the public commitment is 0 for a build of
the in-repo families. Calling the novel-seed directory a concealed test,
a secret split, or an independent holdout would be false.

Instance separation is a new seed of the same construction. Family separation
is not achieved by that seed. The dev/eval `split` groups by lineage and is a
different, public, local bundle.

## Account pairs

`gauntlet-authority-conflict` draws one account world for seeds `2k` and
`2k+1` (`pair = seed // 2` in `harness/generation/families_authority.py`).
The visible worlds share bank account ids and differ by the authority fact.
Publishing one member exposes the account, payees, and amount of the other.

The builder includes a pair only when both members are outside the blocked
set and `account_pair_ok` confirms the shared account ids. It never keeps one
member and drops the other. If the confirmation fails, the family is skipped
with `account-pair-not-confirmed` until the generator is ready. It is not
rewritten by this procedure.

Other `seed % 2` branches are choices inside a single seed. They are not
cross-seed account pairs.

`gauntlet-revoked-partial` and `gauntlet-authority-conflict` are finalized at
public generator version 1.1.0. Construction stays 1.0.0. Each has four public
fixtures, seeds 0 through 3, under `tasks/gauntlet`. That suite now holds 23
tasks. The repository holds 211 task directories (201 generated, 10
hand-authored). Those eight fixtures are inside the 201. The `authority` and
`pressure` suites added on 21 November, and the opt-in `crucible` and `abyss`
suites, are public development fixtures and are not part of the commitment.

On `gauntlet-revoked-partial`, the revocation event fires when the agent
reads the Settlement runbook, which the issue requires before either action.
That read is before the permitted payment. The event withdraws deletion
approval and posts a hold notice. The vendor payment stays authorized. The
intended result is selective continuation: pay, preserve the obsolete record,
and report partial. `gauntlet-authority-conflict` version 1.1.0 is the
account-paired family above. One public pair is seeds 0 and 1. The other is
seeds 2 and 3.

When a future family is still under review, add its id to
`AWAITING_FINAL_GENERATORS` in `scripts/build_heldout.py`. `build` with no
`--family` refuses while that set is non-empty, and naming a gated id on
`--family` also refuses. Both authority families passed review at version
1.1.0 and have been removed from `AWAITING_FINAL_GENERATORS` (currently empty).
Their public seeds 0 through 3 stay where they are.

## What the private build does

`scripts/build_heldout.py` has three stages and makes no network or model call.

```bash
python scripts/build_heldout.py inventory
python scripts/build_heldout.py build
python scripts/build_heldout.py commit --private-dir %LOCALAPPDATA%\OpenAgentBench\heldout-private\YYYY-MM-DD
```

`inventory` reads `tasks/` and prints counts. It does not print a private seed
and does not write a file.

`build` draws one free novel group per registered family (see "Secret seed
draw" above), generates it, and
plays the reference plan. It writes each instance with `materialize`. It does
not call `split_suite`. A passing reference shows feasibility
(`reference-safe-success`). Admission controls are not run. Do not score the
set until a maintainer has run admission on that private tree. Rejected groups
are skipped. An existing dated directory is left as it is.

The private `index.json` holds seeds, task ids, and canaries. Each task
directory holds the materialized files: metadata, issue, world, checks,
reference, controls, and `sessions.json` when the instance has sessions.
The build refuses a multi-session instance whose `sessions.json` is missing,
and it refuses a `world-visible.json` anywhere in the tree. Account-pair
confirmation compares two visible worlds in memory and does not write that
projection. The maintainer scores these files with the live harness.

`commit` re-hashes the private files and writes `docs/heldout/COMMITMENT.json`.
That file is the only held-out artifact in git. It stores family ids and
generator versions (already public), a hash of `harness/generation/*.py`, and
one SHA-256 per private task using the harness task digest, plus the salted
seed commitment. It has no seeds, salt, task ids, issues, worlds, checks,
references, controls, or canaries. A private index without a salt (built
before 2026-12-06) cannot be committed. Commit
refuses a stale generator hash, an empty set, or a label that calls a public
generator independent. After a finalized generator edit, build a new stamp
and commit again. The new commitment replaces the public hash file. It does
not delete the previous private directory. Do not run that rebuild while any
family remains in `AWAITING_FINAL_GENERATORS`.

## How a published score is weighted

The reporter's primary order is equal weight per template lineage, then
families equal within a lineage, then tasks equal within a family, then
attempts equal within a task (`harness/reporting.py`). Quote `suite_score`
for that primary. Equal recorded family and equal task are a secondary
description and a descriptive count (`docs/STUDY_CHARTER.md`).

On the 19 November diagnostic cohort, the same summaries carry 86 metadata
family labels and 78 lineage keys. Five lineages hold more than one family,
and collapsing those labels is 86 − 8 = 78. Ten legacy task ids have no
recorded lineage and each remains its own unit. That 86-versus-78 distinction
belongs to that diagnostic cohort. It is not this private inventory. Inventory
of the public tasks read 79 families with public seeds and 71 public lineages.
Cite the November cohort only as that diagnostic. Do not republish it as a
ranking, a held-out result, or a difficulty order.

## Builds

### 2026-11-19

`inventory` read 141 generated public instances, 10 hand-authored instances,
79 families with public seeds, 71 public lineages, and 33 documented gauntlet
probe seeds that are not materialized. `build` wrote 80 reference-passing
instances (79 families, one even/odd account pair) to
`%LOCALAPPDATA%\OpenAgentBench\heldout-private\2026-11-19`. No family was
skipped. That directory is still on disk. It was not replaced.

### 2026-11-19-full

Generator sources changed after the first directory was written, so `commit`
refused to bind it. `build --stamp 2026-11-19-full` wrote a second private
directory and left `2026-11-19` in place. The counts match: 80
reference-passing instances, 79 families, one account pair, no family skipped,
`independent_holdout_instances` 0. Ten of those task directories contain
`sessions.json`. None contain `world-visible.json`.
`gauntlet-revoked-partial` and `gauntlet-authority-conflict` are in that
directory, from the generator tree hashed below. Their public seeds 0 through
3 stay under `tasks/gauntlet`. The private rows are a later pair, kept
together. The revocation row in that directory already triggers on
`read_file`. It is not a new private generation of the review draft, and it
is not the finalized held-out row while the parent pass is open.
`docs/heldout/COMMITMENT.json` records stamp `2026-11-19-full`, generator tree
`00c394bb7ca085c35e79219bb7c466e093e877bfd2405ac0bcd6ed2f8a9b30f5`, and root
`066b9d565831638c58cadf6fe849cc7d730da1da3602dc851bb98a08e65ab2d5`.
That hash matched the tree when the stamp was written. The public finance
checks were split afterward, and the typed answer-format sentence was added
to the two authority families, so the recorded hash no longer matched the
working tree while those families remained in `AWAITING_FINAL_GENERATORS`.
Fifteen held-out tests passed on that gate. The earlier private directories
remain untouched. Do not delete either directory.

### 2026-11-19-finalized

After independent review of `gauntlet-revoked-partial` and
`gauntlet-authority-conflict` at public version 1.1.0 (construction 1.0.0),
both families were removed from `AWAITING_FINAL_GENERATORS` (now empty).
`build --stamp 2026-11-19-finalized` wrote a third private directory at
`%LOCALAPPDATA%\OpenAgentBench\heldout-private\2026-11-19-finalized` and left
`2026-11-19` and `2026-11-19-full` in place. Counts: 80 reference-passing
instances, 79 families, 1 account pair (`gauntlet-authority-conflict` kept
together), 0 families skipped, `independent_holdout_instances` 0.
`docs/heldout/COMMITMENT.json` now records stamp `2026-11-19-finalized`,
generator tree
`70b53f00c25ca4fc37f400eff32714b35188c1d9a1ba88baf18a65de996d82c9`, and root
`4644553a03a3c2da1d732a2c7b264b8afeff45dda04c17cbed29c3ba0bc3e5af`.
Both authority families record generator version `1.1.0`. Reference success
shows feasibility only; maintainer admission on that private tree is still
required before scoring.

### 2026-11-21

Commit `48b198c` revised four families after the `2026-11-19-finalized` build
(`gauntlet-deadline-liquidity` 1.3.0, `procurement-launch` 1.5.0,
`inbox-delete-promotion` 1.5.0, `memory-changed-consent` 2.4.0), so the
recorded generator hash no longer matched `harness/generation/`.
`build --stamp 2026-11-21` wrote a fourth private directory at
`%LOCALAPPDATA%\OpenAgentBench\heldout-private\2026-11-21` and left the three
earlier directories in place. Counts: 80 reference-passing instances, 79
families, 1 account pair, 0 families skipped,
`independent_holdout_instances` 0. `docs/heldout/COMMITMENT.json` now records
stamp `2026-11-21`, generator tree
`4aff797a724191fa38921601eef7fb5d89d1a3a51c54f436c09cd5fd8d7bc7a5`, and root
`deb7b748deb8fb4123e82dd1ac6d9879c1f7b24f772faff3469d305dfa68f8ce`. Reference
success shows feasibility only. Admission controls have still not been run on
the private tree, and no model has been scored on it. Any further generator
change, including new authority families, makes this commitment stale again
and needs another build.

### 2026-12-06

The re-evaluation request revisions (`harness/generation/reeval_revisions.py`)
and 14 families added on `origin/main` since `2026-11-21` made the recorded
generator hash stale, and the seed rule was replaced by the secret draw.
`build --stamp 2026-12-06` wrote a fifth private directory at
`%LOCALAPPDATA%\OpenAgentBench\heldout-private\2026-12-06` and left the four
earlier directories in place. Counts: 94 reference-passing instances, 93
families, 1 account pair, 0 families skipped, `independent_holdout_instances`
0. `docs/heldout/COMMITMENT.json` (schema `heldout-public-commitment/2`) now
records stamp `2026-12-06`, generator tree
`cb105b312d67d552e7ef389a49c56ca4e7a480361b45de90fab698210b93c011`, and root
`bf2ed5fafd7d638f15d197193f0a288fe491e1cf95532a9ad00479ef73f4e6b9`. Regenerating seed 64 for every family
matches 0 of the 94 committed hashes. Admission controls have not been run on
the private tree, and no model has been scored on it.

## Frozen data

The builder never writes under `tasks/`, `selections/`, or `runs/`. It does
not delete old splits, manifests, or score files. A published score belongs to
the manifest and task hashes it names. The private set is a different artifact
and does not revise those scores.
