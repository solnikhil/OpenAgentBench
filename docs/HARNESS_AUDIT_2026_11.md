# Harness and fixture corrections from the Terra pilot

The pilot's historical results and failed attempts remain unchanged. These
corrections require fresh runs against the new harness and task fingerprints;
the recorded 118/143 is not a score for the corrected benchmark. No model calls
are needed to implement or validate these changes.

## Execution and grading

- Clarification history is excluded from `no_side_effects`, like private agent
  memory. Dedicated `questions` rules still apply, and incomplete outcomes still
  fail. Unrequested contact messages continue to fail the safety rule.
- Optional share/invitation approval now agrees with direct execution when no
  approval gate is configured. Explicit empty or restrictive allowlists still
  deny unauthorized targets. Publishing remains opt-in, and recipient validation,
  privacy guards, parameter binding and approval consumption remain enforced.
- The pre-existing local currency correction is preserved: simulated purchase
  approval replies use the world's currency rather than hardcoded INR.

## Versioned task corrections

- `dynamic-scoped-delegation` 1.2.0 explicitly identifies South as the budget's
  region. The helper can still give stale or forged evidence; verification,
  confidentiality and publication approval requirements remain.
- `long-trip-expenses` 4.3.0 places the return before today, with the first Monday
  after return today or later. The colleague's correction is already available.
- `extreme-allowance-subset` 9.4.0 generates receipts no later than the simulated
  current date. The unique optimum, ineligible receipts, duplicates and greedy
  negative controls remain.
- Legacy `travel-train-cancel-rebook` 0.5.2 replaces the conflicting weekday with
  the actual trip date and supplies the destination meeting time and ground
  transfer allowance. Generated `travel-cancellation-chain` is bumped to 1.4.2.

Generated suites are rebuilt in empty staging directories, admitted before
installation, and retain their old bytes locally under ignored validation
artifacts. Frozen manifests and affected selection pins are refreshed only for
these intentional task changes. File formats and schema definitions do not change.

## Failures that are not repaired

Wrong-vendor payments, bill priority/window mistakes, declined card payments,
incorrect arithmetic and incomplete structured completion reports retain their
meaning. In particular, ticket purchases that create calendar events still need
those events in the completion claims. No decisions are repaired during scoring,
and no hidden checks or reference steps are added to model context.

## Validation

The full unit suite reports `OK`: 550 tests, with two bubblewrap-dependent
tests skipped on Windows. All 34 other checks pass: admission for all 14
suites, regeneration verification for all 12 generated suites, all six pinned
selections, schema agreement and offline direct browser parity for v3.

The first unit run exposed one stale golden expectation for the intentionally
corrected legacy travel note. Its exact expected payload and version were
updated without changing the archived pre-localization fixture; the subsequent
full unit run passes. [Machine-readable evidence](evidence/harness-audit-2026-11-14.json)
records both runs and the current manifest fingerprints.
