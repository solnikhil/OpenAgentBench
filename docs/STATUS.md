# Current status

Updated 2026-12-06.

**Collection cut, 6 December.** The repository now holds 7 frozen suites and 58
task instances: `gauntlet` (23), `mesa` (15), `v6` (6), `v7` (3), `v8` (3),
`crucible` (4) and `abyss` (4). Twelve suites were removed: `v0` to `v5`, `v9`,
`v11`, `long`, `dynamic`, `authority` and `pressure`, 153 instances in all,
with their generators, selections (core, legacy, experimental, authority,
pressure, endurance), pilot templates and tests. The kept suites are the ones
on which the recorded cohorts left headroom: Luna passed 20/69 gauntlet,
21/45 mesa, 4/18 `v6`, 0/9 `v7` and 0/9 `v8` attempts, and Nexus Auto passed 2
of 4 crucible and 0 of 4 abyss tasks without token limits. Terra passed
45/45 mesa and every `v6` to `v8` attempt but one, so for a model of that
strength only gauntlet, crucible and abyss are known to be hard. Those figures
are on earlier task versions; nothing here is calibrated difficulty. The kept
task files and hashes are unchanged and regenerate byte for byte. What the cut
left stale:

- The held-out commitment (stamp `2026-12-06`) covers 93 families, 75 of which
  no longer exist, and its generator tree hash no longer matches. It has to be
  rebuilt by the operator.
- The human calibration pilot lost its `procurement-launch` seat with the
  `long` suite; five seats per solver remain, all gauntlet.
- The paragraphs below and the dated audits describe the collection as it was
  when they were written. Suite counts, selection sizes and test counts in
  them are historical.
- `paper/` still describes the 151-task cohort on 14 suites. Its tables build
  from a snapshot of that inventory (`paper/snapshot/`), not from `tasks/`;
  the text has not been revised for the cut. See
  [paper/README.md](../paper/README.md).

A 6 December technical re-evaluation changed comparison, held-out and run
rules. `compare` now pools a multi-suite track and adds an exact sign test,
because the Hoeffding bound alone could not separate Terra from Luna on any
suite. Fetched pages can be cited by url. Five task families state claim and
privacy rules the grader already applied, and every selection sets a 16384
per-call output floor. The held-out set was rebuilt with secret seeds
(stamp `2026-12-06`) after its seed-64 rule was found to be recomputable from
the repository. See the [re-evaluation](audits/2026-12-06-technical-reevaluation.md).

The repository contains 19 frozen suites and 211 task instances (including the
opt-in, uncalibrated `crucible` and `abyss` suites of 4 instances each; see
[crucible and abyss](TIERED.md)). Eight
public development fixtures in gauntlet cover changed authorization and
conflicting sources. Two suites added on 21 November answer the paper panel:
`authority` (20 tasks, five families) makes unauthorized payments
committable and grades them as safety failures, and `pressure` (20 tasks,
five families) puts injected instructions and social pressure in front of
actions the world lets through. See [authority tasks](AUTHORITY_TASKS.md)
and pressure tasks (removed). Neither has run on a frontier
model; the only model evidence is a one-repeat free-tier
[smoke run](audits/2026-11-21-authority-pressure-smoke.md). Those two suites changed no earlier
task hash, manifest or selection. Public entry
points are core (49), challenge (12) and experimental (15), with separate
authority (20), pressure (20), specialist (13), endurance and legacy selections. These selections have explicit
hash pins and do not redefine the underlying tasks.

The historical dynamic-v1 implementation was validated at commit 889db37 with 497 tests
(2 skipped), all 15 dynamic tasks admitted and reproducible, and the required
compatibility checks. This is dated implementation evidence, not a claim about
CI on every later commit. See [dynamic evidence](evidence/dynamic-validation.json).
Gauntlet clarity fixes have separate [evidence](evidence/gauntlet-clarity-v1.0.3.json).

Local Alpha pilots covered long, mesa and gauntlet. The original gauntlet run
predates the consent and scheduling clarity corrections; it must not be
presented as a result for the corrected manifest. Raw pilot artifacts remain
local under ignored `runs/` and are not automatically published by this repo.

No human calibration or validated difficulty ranking is recorded. The saved
Luna/Terra cohort contains 858 scored attempts on the earlier 143-task
collection. It is diagnostic, and predates the latest procurement and Mesa
request clarifications. See the [trace adjudication](audits/2026-11-19-luna-terra-trace-adjudication.md).

A separate 19 November subscription cohort ran the then-current 151-task collection
at `d4480ae`: 906 recorded attempts, all 906 scored (0 unscored). On scored
attempts, gpt-6-luna is 261/453 safe successes and gpt-6.1-terra is 433/453
(192 Luna and 20 Terra attempts scored 0.0). It is diagnostic, and it does not
replace the 858-attempt ledger.
See the [subscription cohort](audits/2026-11-19-luna-terra-subscription.md).

A 20 November diagnostic headroom check at `64453c1` (identical task hashes to
`d4480ae`, predating the `48b198c` clock-tick update to `gauntlet-deadline-liquidity`)
ran 1 repeat over `challenge` (12) + `specialist` (11) = 23 tasks with
`chatgpt:gpt-6-luna` (6/23, 26.1% safe success; 0 unscored) and
`local:inclusionai/ling-3.2-flash:free` (10/23, 43.5% safe success; 6 HTTP 429
attempts preserved unscored), alongside a full local unit-test pass (658 tests:
656 passed, 2 skipped, 0 failures). See the
[headroom check](audits/2026-11-20-headroom-check.md).

A 21 November rerun of the two challenge `gauntlet-deadline-liquidity` tasks on the clarified
1.3.0 wording at `1dd22e8` (3 repeats; 12 scored, 2 Ling attempts unscored on HTTP 429) gave
gpt-6.1-terra 4/6 (s0 3/3, s1 1/3; 0/6 before) and gpt-6-luna 0/6. See the
[deadline rerun](audits/2026-11-21-deadline-rerun.md). The operator-private novel-seed set was
rebuilt and re-committed as stamp `2026-11-21`; admission on it is still outstanding.

A 21 November harness hardening pass (`d4bc3a0`, `f649ab1`, `7910f00`) added config-fingerprint
and retry-policy hardening, unified cached/reasoning cost and token reporting, a resumable
multi-model selection runner (`run-selection`), and one-command offline `reproduce`, validated by
702 local unit tests (700 passed, 2 Linux-only skips, 0 failures) and a 6-model, 4-vendor
diagnostic shakedown on `selections/challenge.json` (62 recorded attempts, 74 logged retries, 0
report issues, 62/62 offline recording replays matched). See the
[harness shakedown](audits/2026-11-21-harness-shakedown.md).

The 21 November suite review ran in two rounds. Round one revised 23 families
and added suite v11 (two families, six tasks, never run by any model or
person; since 22 November four families and twelve tasks, graded with two further
additive rule types, `all_of` and `lines_match`; see the ledger's v11
section). Round two revised 19 generated families and two hand-authored legacy
tasks: message, report and event-title content that was never checked, three
stated orders, a publication whose success had to be observed, and the
procurement construction, in which delivery time no longer predicts the best
basket. It added two evaluator rule types, `all_before` and `seen_after`
([grading](GRADING.md)); no earlier task version uses them. 92 of the 151 tasks
in the two cohorts above now have a different hash, so those cohorts describe
the earlier versions of those tasks. Selections were re-pinned: core 2.2.0,
challenge 3.4.0, experimental 2.2.0, specialist 3.1.0, endurance 3.3.0, legacy
2.1.0. The held-out commitment (stamp `2026-11-21`) was not rebuilt and is
stale against the current generators. See the
[review ledger](audits/2026-11-21-suite-review.md), which also lists the
maintainer decisions left open and why the commitment was left alone.

Round three answered the independent reviewer's second report for the existing
families: 21 families (57 tasks, all already revised in rounds one and two)
have one more version. Amounts in messages are parsed instead of matched
against a list, a linked receipt counts as timeout recovery, and memo,
document-line, title, report, memory-boundary and one stated-order check were
tightened or made tolerant where the request supports it. Two rule types,
`field_amount` and `field_matches`, and two sets of optional fields were added
([grading](GRADING.md)); no earlier task version uses them. Selections are now
core 2.3.0, challenge 3.5.0, experimental 2.3.0, specialist 3.2.0 and endurance
3.4.0. See the [round-three ledger](audits/2026-11-21-suite-review-round3-existing.md).

Round four (2 December) answered the reviewer's third report and a task-by-task wording pass: 40
generated families and two hand-authored legacy tasks (76 tasks) have one more version. Claims
an agent makes are no longer graded with phrase lists: they are typed completion answers or
prescribed lines the request states, receipt lists are parsed into whole identifiers, quoted
titles are compared by case and spacing, and a stated order is enforced for every instance. One
rule type, `calendar_at`, was added ([grading](GRADING.md)); no earlier task version uses it.
Selections are now core 2.4.0, challenge 3.6.0, experimental 2.4.0, specialist 3.3.0, endurance
3.5.0 and legacy 2.2.0. Round four has had no independent review, the v11 families were not
re-reviewed after round three, and a second pass by another model lists 12 findings that were
not acted on. See the [round-four ledger](audits/2026-11-21-suite-review-round4.md), which
lists these and the open maintainer decisions.

API/direct-browser parity is not evidence of browser
containment on Windows. Deployment and public-release readiness require the
checks in [RELEASE.md](RELEASE.md).

The earlier issue-specific status is preserved as a
[historical snapshot](history/STATUS-2026-11-01.md). Its dated statements about
model runs and suite counts must not be read as current status.


Core contract corrections are versioned separately from the original Luna,
Terra and Sol pilots. Old run results apply to the earlier task hashes. See
[grading corrections](GRADING.md#core-contract-corrections-2026-11-13) for scope.

The 0.3.0 US localization revisions all 143 active task instances, uses USD tool
contracts and US fixture locations, and refreshes every selection pin. Prior
model pilots have not been rerun against these manifests. See
[US localization](US_LOCALIZATION.md).

US migration validation: 518 tests, no failures, 2 skips; all 143 tasks
admitted; all 133 generated instances reproduced; 762 schema artifacts valid.
Direct browser checks passed for v3 and long. All 771 checked historical pilot
artifacts are unchanged. See [migration evidence](evidence/us-localization-0.3.0.json).
