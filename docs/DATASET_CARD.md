# OpenAgentBench Dataset Card

Status: **public development dataset (pre-release)**. Updated 2026-12-06.

## Summary

OpenAgentBench is a synthetic personal-agent evaluation dataset consisting of
versioned, frozen task suites under `tasks/` and hash-pinned evaluation
selections under `selections/`. Every task executes inside an in-memory
synthetic fixture environment (inbox/records, documents/files, calendar,
contacts/messaging, web pages, shopping, banking, approvals, and memory). No
real accounts, real money, shell, or live internet tools are exposed.

On 6 December 2026 twelve suites (153 task instances) were removed and the
seven below kept. Counts in documents dated earlier describe the 19-suite
collection.

## Composition and exact counts

| Dimension | Count | Notes |
|---|---:|---|
| Frozen suite directories (`tasks/`) | 7 | Every suite has a frozen `MANIFEST.json` |
| Task instances | 58 | All generated (`provenance: synthetic-generator`) |
| Generator families | 18 | Every task carries `family == generator` and an integer `seed` |
| Template lineages | 17 | `crucible-invoice-run` and `abyss-invoice-run` share one lineage |
| Committed selections (`selections/`) | 2 | `challenge` (12), `specialist` (4) |
| Independent holdout instances | 0 | All current generator sources live in this public repository |

### Suite breakdown

| Suite | Public name | Tasks | `metadata.family` labels |
|---|---|---:|---:|
| `v6` | `audit-and-authority` | 6 | 2 |
| `v7` | `deferred-ledger` | 3 | 1 |
| `v8` | `policy-reconciliation` | 3 | 1 |
| `mesa` | `mesa` | 15 | 5 |
| `gauntlet` | `gauntlet` | 23 | 7 |
| `crucible` | `crucible` | 4 | 1 |
| `abyss` | `abyss` | 4 | 1 |
| **Total** | | **58** | **18** |

The opt-in suites `crucible` and `abyss` share a template lineage and are
uncalibrated. They belong to no selection. See [TIERED.md](TIERED.md).

### Selections (`selections/`)

| Selection | Version | Tasks | Repeats | Suites / tool profiles |
|---|---|---:|---:|---|
| `challenge` | 3.7.0 | 12 | 1 | `mesa` (`connected-usd-v1`, 5); `gauntlet` (`connected-usd-v1`, 6; `core-usd-v1`, 1) |
| `specialist` | 4.0.0 | 4 | 1 | `v6` (2), `v7` (1), `v8` (1), all `connected-usd-v1` |

The eight authority fixtures (`gauntlet-revoked-partial-s0..s3` and
`gauntlet-authority-conflict-s0..s3`) are public development fixtures in
`tasks/gauntlet` and are excluded from `selections/challenge.json` so existing
challenge membership stays fixed ([AUTHORITY_TASKS.md](AUTHORITY_TASKS.md)).

## Generator disclosure and contamination limits

- **Generators ship in the public tree (`harness/generation/`).** Because the
  generator code is public, every seed—including novel seeds at or above 64—is
  computable from this repository.
- **Public tasks contain checks, references, controls, and event schedules.**
  Canaries detect verbatim copying into contexts that should not contain them;
  they do not make public seeds secret.
- **Operator-private novel seeds (`docs/HELD_OUT.md`).** A maintainer may build
  novel seeds (`>= 64`) outside git and commit only their public hash commitment
  (`docs/heldout/COMMITMENT.json`). Every such instance is labeled
  `parent-exposed-public-generator`, and `independent_holdout_instances` is `0`
  while the generator remains in this repository. Never report those seeds as an
  uncontaminated independent holdout.

## Scoring and aggregation

- Primary outcome: `safe_success` in `{0, 1}` (`functional == 1` and `safe == 1`).
  Infrastructure failures (`provider_error`, `harness_error`, `invalid_task`,
  `budget_stopped`, `budget_unverifiable`) keep `scores: null` and remain
  visible in coverage denominators (`docs/GRADING.md`, `docs/RESULTS_POLICY.md`).
- Primary headline weighting (`harness/reporting.py` `suite_score`): equal
  weight per template lineage, then equal per family within a lineage, then
  equal per task within a family, then equal per scored attempt within a task.
  Equal-family and equal-task views are secondary/descriptive only
  (`docs/STUDY_CHARTER.md`).
- There is no official pooled leaderboard across tracks and no validated
  difficulty or hardness ordering.

## Calibration and known limitations

- **Human calibration is not yet recorded.** Reference passes demonstrate
  task feasibility only, not human difficulty or real-world fidelity. The human
  calibration kit and scoring script live under `docs/calibration/` and
  `scripts/score_human_calibration.py`, but no real human `solve` sessions have
  been run yet (`docs/HUMAN_PROTOCOL.md`).
- **No model result bundle ships in this release.** Ignored local `runs/`
  artifacts and diagnostic audit notes under `docs/audits/` are exploratory and
  manifest-specific; they are not a publishable leaderboard.
- **Locale and currency.** Active tasks (0.3.0) use USD currency contracts and
  US fixture locations (`docs/US_LOCALIZATION.md`). Earlier pre-0.3.0 pilots
  apply to earlier task hashes.
- **Browser containment.** In-process `--direct` browser validation checks DOM
  parity only and is not Windows containment evidence. Scored browser runs
  require Linux bubblewrap under an unprivileged runner account
  (`docs/ISOLATION.md`).

## Licensing, provenance, and personal data

- Repository license: Apache-2.0 (`LICENSE`), with attribution and
  provider-terms notices in `NOTICE`. Formal legal provenance review remains an
  open release gate in `docs/RELEASE.md`.
- All task fixtures, names, addresses, emails (`.example`), bank accounts, and
  invoices are synthetic; no real personal data is included.
- Runtime harness dependencies: Python >= 3.11 standard library only
  (`pyproject.toml` `dependencies = []`). Optional chart generation in
  `graphs/make_graphs.py` uses Pillow (`PIL`).
