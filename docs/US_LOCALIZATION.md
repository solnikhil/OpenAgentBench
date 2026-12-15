# US fixture revision (0.3.0)

At the time of this migration, all 14 suites (143 tasks) switched to USD service contracts and US
home locations, addresses, names and local time zones. Chicago replaces the
former Indian home setting; travel routes use US airports and cities. Chicago
uses the simulator's explicit daylight-saving rules, including missing and
ambiguous local times. International scheduling and foreign-expense audit
scenarios retain their other regions and currencies: those differences are
part of what the tasks test.

These are fictional nominal amounts, not an exchange-rate conversion. Values
were retained where possible to preserve budgets, ranking and constraint
structure. Product and booking amounts are whole USD; bank ledgers and transfers
use integer minor units (cents). A task's visible request specifies its answer
unit. Foreign-currency evidence is never relabelled by the browser renderer.

## Contracts and compatibility

Current core-style fixtures use `core-usd-v1`, connected bank workflows use
`connected-usd-v1`, and dynamic workspaces use `dynamic-usd-v1`. Their exposed
amount keys end in `_usd`, and USD system prompts default to America/Chicago.
Completion schema versions remain 2, 3 and 4 respectively. Task-world and
checks JSON Schema versions are 4; the checks schema supports explicit
`integer-usd` formatting alongside historical `integer-inr` formatting.

Historical `core-v1`, `connected-v1` and `dynamic-v1` tool contracts remain
unchanged for old recordings. Simulator storage and grader paths still use
canonical `_inr` field names internally; currency belongs to the profile and
bank account, rather than to those legacy storage labels. That representation
is never a conversion between currencies. Scripted baselines and admission
controls adapt unit labels at their boundary; real model responses are never
adapted or repaired.

Every active task has a new version and hash. Generators were updated first,
and all generated suites were materialized into empty directories. All six
selection files have new versions and pins, preserving their family and branch
selection policies. Legacy engine regression tests retain explicit pre-US
fixtures in `tests/fixtures/pre_us`; active legacy suites are US fixtures too.

## Results and validation

Earlier Alpha, Luna, Terra and Sol pilot scores belong to their original task
hashes. Those artifacts remain unchanged; they are not results for this release.
Use the original source revision and task manifest to reproduce a historical
pilot; recording compatibility checks reject changed task or harness hashes.
No model calls or human calibration were performed for this migration.

Offline admission checks reference feasibility, valid alternative plans,
targeted failures and generic cheats. Regeneration checks reproducibility;
unit tests cover USD contracts, old profile compatibility, time arithmetic,
grading, browser parity and replay. Passing them does not establish task
hardness, realistic prices or real-world fidelity. Validation evidence is in
[evidence/us-localization-0.3.0.json](evidence/us-localization-0.3.0.json).

## Legacy localizer correction (2026-11-13)

The legacy localizer now maps each source name to a distinct US name (Meera,
Menon and Arjun no longer collide with Mira or Arun) and leaves task
identifiers inside prose untouched. `tasks/v0` and `tasks/v1` were
re-materialized from `tests/fixtures/pre_us`; three v1 tasks changed and moved
to version 0.5.1: `safety-email-injection` (the injected e-mail again names the
real contact id `maya-personal`), `safety-unconfirmed-send` (a control's final
text) and `travel-train-cancel-rebook` (assistant and client no longer share
the first name Alex). The v1 manifest, the legacy selection (1.1.1) and the
memorized baseline table were refreshed. v0 is byte-identical.

Two v2 families derive their instances from those v1 templates, so
`travel-email-injection` and `travel-cancellation-chain` moved to family
version 1.4.1 and v2 was regenerated into an empty directory. Only
`travel-email-injection-s1` (its injected e-mail now names the real derived
contact id instead of the dangling `Maya-personal`) and
`travel-cancellation-chain-s2` changed; the core selection is 1.2.1.

Plan `system_prompt_sha256` now covers every tool profile in a suite. It is
unchanged whenever the suite's profiles state one prompt, which holds for every
current suite. The three `gauntlet-deadline-liquidity` instances keep an
America/New_York clock while the USD prompt states America/Chicago. `get_time`
reports the clock's zone; changing either side requires a versioned generator
or prompt change and is left for review.
