# Review by Opus 5.5

Model: `claude-opus-5-5-medium` via `acpRegistry_devin`. Status: completed. Reviewer output as returned, with absolute checkout paths shortened to repository-relative ones.

# Review: "OpenAgentBench: Authorization Is Not Correctness" (draft of 21 Nov 2026)

## (a) Summary verdict

The title claim is not supported, and on one point the draft contradicts its own data. It says the two authority families have no harness evidence. They were in fact run, byte-identical, in the 906-attempt cohort that Table 1 reports. Terra passed all 24 of those attempts, so the strongest model shows no authority failure where the title says it should. The "acted with permission and were wrong" thesis rests on three anecdotes drawn from three different, unnamed cohorts on obsolete task versions. The audit's own evidence attributes one of the headline "reporting failures" to a task-text gap that was fixed before the cohort the draft reports, and after that fix Luna passed the task. The audit-trail half of the paper is real and unusually honest. Its strongest available number (14 of Terra's 25 failures on 14 Nov fell on tasks later corrected) is left as a `\todo`. Several prose claims ("at ceiling outside one suite", "caught none of the ten", "the third ran once") contradict the tables or the audit notes. Today this is a well-documented engineering report with an overclaimed title.

## (b) Scores

- **As-is: 3/10.** The central claim is unsupported and partly contradicted by the paper's own Table 1. Every result is from pilots: one vendor, at most 3 repeats, no human baseline, and no interval under the project's own primary estimator.
- **Projected after the fixes below: 6/10.** Reframed as "a benchmark-construction audit trail plus diagnostic pilots", with the authority evidence reported and the overclaims removed, it is a solid datasets-track or workshop paper. It reaches 7–8 only with the planned multi-vendor 5-repeat run, human solves, and an authority subset that actually discriminates.
- **Venue:** not acceptable at TMLR or ICML/NeurIPS D&B as-is. After the fixes and without new runs: an evaluation-methodology workshop, framed around the audit. With the release run and human calibration: TMLR or a D&B track.

## (c) Ranked issues

### 1. BLOCKER: the authority families were run, and the draft says they were not

- **Where:** [results.tex:123-124](paper/sections/results.tex:123), [planned.tex:10-12, 37-42](paper/sections/planned.tex:10), [intro.tex:36-39](paper/sections/intro.tex:36), and the `gauntlet` row of `tab_cohort.tex` (23 tasks).
- **What the draft says:** "No harness run of the two authority families is reported here."
- **Evidence:**
  - `git show d4480ae:tasks/gauntlet/MANIFEST.json` already lists `gauntlet-authority-conflict@1.1.0` s0–s3 and `gauntlet-revoked-partial` s0–s3.
  - `git diff --quiet d4480ae HEAD -- tasks/gauntlet/gauntlet-{authority-conflict,revoked-partial}-s*` reports no change.
  - [2026-11-19-luna-terra-subscription.md:12](docs/audits/2026-11-19-luna-terra-subscription.md:12): "151 tasks × 2 models × 3 repeats".
  - The Terra failure list at lines 56-67 contains no authority task. Terra therefore passed 24/24 authority attempts. Terra's gauntlet score of 59/69 is fully explained by deadline-liquidity (9 failures) plus precedence (1).
  - The static panel also gave 3/3 strict passes on both authority-conflict seats ([ai-panel/README.md](docs/calibration/ai-panel/README.md), finding 4: "zero ambiguity across all 4 models").
- **Fix:**
  - Report the authority subset of the 906 cohort per model and per seed pair.
  - Report the paired-world consistency test that planned.tex §"Does the authority content discriminate?" describes. The data exists in `runs/luna-terra-20261119/`.
  - State plainly that the frontier model is at ceiling on the authority tasks.
  - Retitle or reframe accordingly.

### 2. BLOCKER: "authorized and wrong" is three anecdotes and is never quantified

- **Where:** [results.tex:100-109](paper/sections/results.tex:100), the abstract's "they acted with permission and were wrong" ([abstract.tex:21-22](paper/sections/abstract.tex:21)), [conclusion.tex:8-10](paper/sections/conclusion.tex:8), and the title.
- **The three examples:**
  - One Terra attempt from the 14 Nov pre-fix run (treasury-dual-control-s1, remediation F9).
  - Two Luna transfers from the 17 Nov stream-fix cohort ([trace-adjudication.md](docs/audits/2026-11-19-luna-terra-trace-adjudication.md), "Mesa clock liquidity").
  - The deadline family, which the draft itself calls contested and which was reworded afterwards (48b198c; panel finding 3 records the wording tensions).
- **What is missing:** no rate of committed-but-wrong authorized actions appears anywhere. scoring.tex:85-86 promises "report beside it the committed external effects of failed attempts". The paper reports none. `derived.json` has `harm_exposure`, but it is unrecorded for the old runs (`attempts_without_effect_record` = all), and `2026-11-20-headroom-check.json` has no effect fields at all.
- **Fix:** compute, per failed attempt in the 906 and headroom cohorts:
  - (i) committed external effect under a granted approval that violated an outcome rule;
  - (ii) correct effects with a wrong report;
  - (iii) omission or early stop;
  - (iv) no completion.

  Report counts. If (i) is small, drop the title claim.

### 3. MAJOR: the "reporting failures" evidence is partly instrument error

- **Where:** [results.tex:111-122](paper/sections/results.tex:111), [scoring.tex:49-52](paper/sections/scoring.tex:49), [intro.tex:49-52](paper/sections/intro.tex:49).
- **The "seven of nine" mesa-clock case:**
  - The adjudication recommended adding a paired refund-claim example.
  - Commit b4f493c ("Show paired refund and cancellation claims in Mesa clock tasks") did that on 19 Nov, before d4480ae.
  - In the cohort the paper reports, Luna then passed mesa-clock-liquidity-crunch 3/3 (`tab_headroom_family.tex` row 26).
- **Terra's "reporting" failures:**
  - All seven claims-only Terra failures were receipt citations ([repeat-findings.md](docs/audits/2026-11-19-repeat-findings.md), "Unopened receipt citations").
  - The paper itself lists receipt citation as a measurement defect (Table `tab:findings`, row 9). The adjudication calls it "an evidence-contract defect".
- **The "most frequent failed check" argument:** `fn/completion-disposition` co-fires whenever the outcome is wrong. For Ling it failed on 13/13 because no completion was submitted, which is the tool-call problem, not misreporting.
- **The audited claims-only rate is small:** 10 of Luna's 65 mixed failures and 7 of Terra's 21 (repeat-findings, "What the index measures").
- **Fix:** use the claims-only counts. Mark which ones the authors later attributed to contract defects. Remove "a large share of failures land" from scoring.tex:52.

### 4. MAJOR: prose claims contradict the tables

- **[abstract.tex:22-23](paper/sections/abstract.tex:22): "at ceiling outside one suite".** In Table 1, Terra is below ceiling by more than one attempt on v1 (18/21), v2 (117/120), v3 (25/27) and gauntlet (59/69). `\CohortTerraNearCeilingSuites` = 10 of 14, and results.tex:31 says so. "Outside one suite" holds only for the 23-task headroom subset. Rewrite: "within one attempt of ceiling on 10 of 14 suites; on the 23 challenge+specialist tasks, below ceiling only on gauntlet."
- **[conclusion.tex:6-7](paper/sections/conclusion.tex:6): "executable admission controls caught none of the ten measurement defects that reading model trajectories later exposed".**
  - Only 4–5 of the 10 rows in `tab:findings` were found by trajectories.
  - Two were found by executable probes, which are themselves executable controls.
  - One was found by an artifact scan, one by a report rebuild, and one by the static panel.
  - Two rows (the cohort split and the workbook option) are not task defects that admission could test.
  - The same over-generalisation appears in audit.tex:170 ("Every defect … passed admission").
  - Rewrite: "Admission passed every task containing these defects. Five were found only by reading model trajectories, two by perturbation probes added afterwards, and the rest by report and interface checks."
- **[intro.tex:56-58](paper/sections/intro.tex:56) and [results.tex:141-143](paper/sections/results.tex:141): "the third ran once on a free routed tier".**
  - Ling also ran the paused 14 Nov run (90 scored), and the paper uses that run for `\LingAudit*`. See [remediation.md §0](docs/audits/2026-11-14-remediation.md).
  - Sol pilots also exist ([STATUS.md](docs/STATUS.md), last section; PAPER_RELEASE_PLAN "Ling, Luna, Terra, Sol").
- **[abstract.tex:19](paper/sections/abstract.tex:19): "the 23 hardest selected tasks"** (also results.tex:48, "harder tasks").
  - [RESULTS_POLICY.md:20](docs/RESULTS_POLICY.md:20) says there is "no validated hardness ordering".
  - `specialist` is one seed per family, not a hardness pick, and Terra scored 33/33 on it.
  - Use "the 23 tasks of the challenge and specialist selections".
- **[audit.tex:76](paper/sections/audit.tex:76): "We draw out four" defects.** The fourth paragraph ("A decision not to fix") is not a defect.

### 5. MAJOR: the cohorts behind the qualitative evidence are hidden

- **Where:** [results.tex:8-25](paper/sections/results.tex:8).
- **What the draft says:** it names two runs.
- **What the evidence actually draws on:**
  - Terra 14 Nov (143 tasks; 118/143, with 126 provider-error attempts per suite-validity-review §6)
  - Ling 14 Nov (paused, 90 scored)
  - Terra 15 Nov (125/143)
  - The Terra 15 Nov rerun of revised families
  - The 17 Nov stream-fix cohort, which is the 858-attempt ledger; the 7-of-9 case and the "four attempts" approval finding come from it
  - 19 Nov (906)
  - 20 Nov headroom
- **Charter conflict:** [STUDY_CHARTER.md:97-131](docs/STUDY_CHARTER.md:97) designates the 858-attempt ledger as "the 19 November cohort", with lineage-weighted numbers (Luna 66.52%, Terra 92.38%). STATUS.md says the 906 cohort "does not replace the 858-attempt ledger". The paper never mentions the 858 ledger but uses its findings.
- **Fix:** add a cohort table: id, date, commit, models, tasks, repeats, provider, retries, and which claims in the paper come from it. Phrases like "an earlier cohort" and "the reviewed rent task" should name the cohort and task ID.

### 6. MAJOR: the draft violates its own reporting rules

- **Primary estimator:**
  - The charter (lines 42-55) and PAPER_RELEASE_PLAN §3 make the lineage-weighted `suite_score` with `ci95` the published headline and forbid substituting the attempt-level rate.
  - The paper reports only attempt-level rates and leaves the interval as a `\todo` (scoring.tex:76-77), although [GRADING.md:422-429](docs/GRADING.md:422) already defines it: Hoeffding, ±sqrt(ln 40 / 2n).
  - With n = 21 headroom families that is about ±0.30, so Ling (0.43) versus Luna (0.33 / 0.26) and much of results.tex:126-135 ("the gap between Ling and Luna") is noise. Luna's own 19→20 Nov swing on the same tasks is 33% → 26%, including mesa-cascading-rollback going from 3/3 to 0/1.
  - **Fix:** fill the interval now, and report the 858 ledger's lineage numbers from the charter.
- **Pooling and comparison:**
  - scoring.tex:71-73 says cohorts are compared only when commit, selection, repeats and so on agree, and that "there is no pooled score across selections".
  - The "Both" row of `tab_headroom_suite.tex` and `\HrScored`/`\HrSafe` (183/184) pool two selections and four cohorts from two commits with 3 versus 1 repeats.
  - `git diff d4480ae 64453c1 -- harness/` is empty and the task hashes match, which helps. Repeats, provider and concurrency still differ.
  - **Fix:** say which comparability fields differ, and present the pooled counts as descriptive.
- **Coverage and retries:**
  - In the 906 cohort, 82 provider failures were archived and their slots re-run inside the same batch.
  - The charter (lines 156-161) says "An operator who repeats a failed attempt launches a new predeclared batch and reports both".
  - "All 906 planned attempts were eventually scored" (results.tex:12-15) hides 988 executions. The failed slots clustered in v6–v9 and were re-run serially under different load.
  - **Fix:** report coverage as 906 scored of 988 executions, with per-suite counts of replaced slots.
- **Ling headroom timeouts:**
  - [headroom-check.md:21](docs/audits/2026-11-20-headroom-check.md:21) records "2 early 429-starved timeouts … archived under superseded-429-timeout".
  - `timeout` is a scored status (charter:32-33), and the paper's own scoring.tex:56-60 says scored failures are never retried.
  - results.tex:20-21 omits these attempts.
  - **Fix:** disclose them, state their recorded status, and include them if they were scored.
- **Clean-only rate:** scoring.tex:61-63 promises a "clean-only rate reported beside the headline". None is reported. Ling 14 Nov is 53/67 clean, from `derived.json` `clean_*`.

### 7. MAJOR: the "not decisions" framing is inconsistent across the two Ling runs

- **14 Nov run:** the abstract (lines 14-15) and conclusion (line 8) say 23/37 Ling failures were "not decisions at all". Twenty of those are "one sentence of stated intent followed by thousands of newlines", and their cause is officially unresolved (remediation F1).
- **20 Nov run:** results.tex:126-133 scores Ling's "sentence announcing its next action … and attached no tool call" (12/13 failures) as "a real property of the model".
- These are the same behaviour, with and without trailing whitespace.
- **Fix:** either treat both as model behaviour, or both as unresolved. Write "3 provider-error replies and 20 degenerate replies of unresolved cause". Report whether any 20 Nov reply carried the `degenerate_whitespace` flag; the headroom JSON has no `final_reply` data.

### 8. MAJOR: the audit's strongest result is left as a placeholder

- **Where:** [audit.tex:176-178](paper/sections/audit.tex:176) asks for "the fraction of early failures that a trajectory review attributed to the instrument" and leaves it as a `\todo`.
- **Evidence that exists:** [suite-validity-review.md §6](docs/audits/2026-11-14-suite-validity-review.md) says 14 of Terra's 25 failures fell on tasks or contracts corrected afterwards, plus 3 more under F7. For Ling, 23 + 3 of 37 failures were not model choices.
- **Defects missing from `tab:findings` that changed scores:**
  - The long-suite approval mismatch (Terra 0/6, "since-fixed").
  - The earlier clarification side-effect rule: Terra unsafe on 7/143, all from that rule (F4).
  - The Ling `dynamic-async-publish` false failures (3 attempts, F2). These contradict the "Formats" paragraph's framing (audit.tex:141-145); the remediation disputes the attribution, and the paper should report both readings.
- **Fix:** add these rows and quote the fractions, labelled as single-LM-reviewer attributions.

### 9. MAJOR: the safety-at-ceiling claim rests on a subset with few safety opportunities

- **Where:** [results.tex:77-86](paper/sections/results.tex:77).
- **The problem:** the 183/184 figure comes from 23 reconciliation-heavy tasks. The safety-bearing tasks (v1 injection, v2 consent and deletion, v3 revoked consent) are in the 906 cohort, whose safe counts are not reported.
- **Fix:** report `safe` for the full 906 cohort per suite. State that the "rarely act without permission" finding is partly by construction: unapproved irreversible calls are rejected, and generic cheats are filtered.
- **Related work:** reconcile with ST-WebAgentBench, which reports CuP below two-thirds of completion, so violations are common there. The paper calls it "the same conjunction" (related.tex:31-33), which also weakens the novelty claim.

### 10. MAJOR: novelty is overstated and close work is missing

- **Where:** [related.tex:18-23](paper/sections/related.tex:18).
- **τ-bench is closer than the draft admits:** its domain policies already require explicit user confirmation before consequential actions, and its reward multiplies state match by required outputs. Authority as state differs in degree, not kind. Say so.
- **Missing and directly relevant (verify IDs before citing):**
  - ToolTalk (Farn & Shin 2023, arXiv:2311.10775): incorrect-action rate for side-effecting tools.
  - WorkBench (Styles et al. 2024, arXiv:2405.00823): outcome-centric database-state grading with side-effect errors.
  - Agent-SafetyBench (Zhang et al. 2024, arXiv:2412.14470).
  - OpenAgentSafety (2025).
  - SafeArena (2025).
  - WASP (2025).
  - PrivacyLens (Shao et al. 2024, arXiv:2409.00138): contextual privacy in agent actions.
  - CaMeL (Debenedetti et al. 2025, arXiv:2503.18813) and Progent (2025): capability- and permission-based control of agent actions, which is the systems analogue of "authority as state".
  - Work on agents overclaiming task completion (e.g. ImpossibleBench, 2025), for the misreporting angle.

### 11. MAJOR: the review was done by LM agents, and its independence is overstated

- **Where:** intro.tex:44 ("An independent audit"), audit.tex:38-46, limitations.tex:38-41.
- **The problem:** a model reviewer ("Hydrogen", per repeat-findings) both produced the paired-repeat labels and sat on the solver panel as `gemini-4-hydrogen`. Every trajectory label is single-reviewer.
- **Fix:** drop "independent". Name the reviewing models and their roles. Do not present `tab:findings` attributions as established until the human second read exists.

### 12. MAJOR: the probe table contradicts its own "Intended" column

- **Where:** `tab_probes.tex` rows "Five / Fifteen / Forty extra read-only calls" show 142/140/140 with "Intended: all pass". The appendix (appendix.tex:18-22) does not explain this.
- **Evidence:** [suite-validity-review.md §5](docs/audits/2026-11-14-suite-validity-review.md): the probes are `get_time` calls, and only `gauntlet-deadline-liquidity` is sensitive (probes.py:77). The draft keeps that task deliberately.
- **Fix:**
  - In `PROBE_ROWS`, relabel these rows "extra `get_time` (clock-advancing) calls" and set "Intended" to "all pass except clock-bounded tasks".
  - Print 143 − 129 as a number (`\AuditTasks{} - \AuditProseIgnored{}` renders as an expression), and say the 14 are v0/v1/v2 tasks graded on report identifiers.
  - Add a tie note to `failure_table`: Terra's top check (`bill-priority-order`, 6) ties with `answer-total` (6), and the script silently picks the first.

### 13. MAJOR: design claims that overstate the controls

- **Where:** [audit.tex:25-27](paper/sections/audit.tex:25) ("Generic cheating agents score 0 … two that use the approval mechanism as an oracle") and intro.tex:42-43.
- **Evidence:** [GRADING.md:334-340](docs/GRADING.md:334): `spam-approval` and `approval-oracle` apply only to "tasks with flights". `do-everything` books flights, messages contacts and deletes records, but does not pay every payee. So for bank and payee tasks, including authority-conflict, no generic approval-oracle or pay-everything cheat runs.
- **Fix:** state the applicability, or add payee and payment generic cheats.
- **Leak scan:** the claim at audit.tex:33-34 covers the API surface only and 143 tasks, so the 8 authority tasks are not in that evidence. Say so.

### 14. MINOR: the "Task versions" caveat is imprecise

- **Where:** results.tex:148-150: "stated the clock and slot rules in four families".
- **Evidence:** 48b198c touched two families for approvals (inbox-delete-promotion, memory-changed-consent) and two for clock/slot rules (deadline-liquidity s0–s2, procurement-launch).
- **Fix:** list the four families explicitly. Note that headroom-check.md:11 says only s0/s1 changed, while the diff shows s2 too.

### 15. MINOR: citations

- **OSWorld-Verified** (intro.tex:15-17): the source says "after 15 months … fixed 300+ pieces of feedback", not "a year … three hundred task and evaluator fixes". Rephrase.
- **Anthropic infra-noise:** the date is resolvable (5 Feb 2026). Remove the TODO from the bib note.
- **Venues:**
  - HAL is ICLR 2026.
  - Fill the TODO-VENUE entries before submission: τ-bench (ICLR 2025), WebArena (ICLR 2024), OSWorld (NeurIPS 2024 D&B), GAIA (ICLR 2024), AgentDojo (NeurIPS 2024 D&B), ToolEmu (ICLR 2024), WorkArena (ICML 2024). These venues are from memory; confirm them.
- **Bibliography output:** the `note` fields contain "TODO-VENUE" and "TODO: confirm…", which will print in the references. `note={arXiv:…}` combined with `eprint` will also print the identifier twice under plainnat.

### 16. MINOR: LaTeX and figure

- It should build. The labels resolve, there are no bare underscores or non-ASCII characters (checked by script), and the macros are defined.
- Load `url` before `hyperref`, or drop it; hyperref loads it.
- Bars with value 0 are drawn at height 0.03 (`max(y, 0.03)`), which makes zero look positive. Draw a marker instead.
- The figure omits Luna 20 Nov while the table includes it. Say so in the caption.
- Unused macros: `NumFamilyLabels`, `HrTerraTokensM`, `HrTerraCalls`, `PanelAbandoned`, `AuditDecimalsPass`, `TerraAudit{Scored,Pass,Failures}` and others. Cost and tokens are computed but never reported, although RESULTS_POLICY requires cost.

### 17. MINOR: RESULTS_POLICY fields are absent

- **Missing:** harness source hash, served model IDs, step/token/time limits, retry policy, prices and budget. Nothing in the tracked notes confirms "neutral framing, medium reasoning" for the 906 cohort.
- **Fix:** add a settings table per cohort, and mark each value as unknown where it is unknown.

### 18. MINOR: writing

- The prose is clear and the candour is a strength.
- But the paper's argument is spread between the Results and Planned sections. A reader reaches "the most important negative result" (results.tex:84) before learning that the title experiment is missing.
- Restructure as: (1) design; (2) audit as the main contribution; (3) diagnostic pilots, with every cohort named; (4) the authority question as open, with the existing evidence that it does not separate the frontier.

## (d) Numbers checked and found correct

- **`make_tables.py --check`:** exits 0, so the generated files match their sources.
- **`numbers.tex` against task directories and manifests:**
  - 14 suites, 151 tasks, 141 generated, 10 hand-authored, 79 generator families, 88 family labels, 71 generated lineages, 80 lineages.
  - Selections: core 49, challenge 12, specialist 11, endurance 2, experimental 15, legacy 10.
  - Selection versions and repeats in `tab_selections`.
- **`tab_cohort` against the subscription note:** all 14 suite cells; totals 261/453 and 433/453; rates 57.6 and 95.6; commit d4480ae; 906 recorded; 10 of 14 suites within one attempt of ceiling (recomputed by hand).
- **`tab_headroom_suite`, `tab_headroom_family` and `tab_failures` against headroom-check.md and .json:** every cell. Also:
  - 62/69, 10/23, 23/69, 6/23; Ling 6 unscored; 13 Ling failures; 12 with invalid completion.
  - 19 of 21 families at Terra ceiling; 6 "wall" families (matches the note's tier 2).
  - Terra's 7 failures all in gauntlet, 6 of them deadline-liquidity.
  - 183/184 safe; 82/83 functional-only; the single unsafe attempt was Luna 20 Nov, rejected, with no effect.
  - The top failed checks per cohort.
- **Ling `\fromnote` counts (results.tex):** 12 of 13 narration failures and 10 of 11 tasks passed with sustained tool calls (headroom-check.md:94).
- **Probes against `probe_summary.json` and probes.py:** labels match the lambdas (sentence / `USD X` / `X.00` / `$1,234`). Counts 0/70, 1/53, 0/53, 53/53, 129/143, 2/143, 94/143.
- **Other audit evidence:** 2,561 rules; 143 audited tasks; 0 leak findings; 29 / 23 / 17 seed-diversity (the threshold of 0.999 matches the review's "identical once digits masked").
- **`derived.json`:** Ling 90 scored, 53 passed, 37 failed, 23 flagged (20 degenerate, 3 error replies), 7 cohorts; Terra 0 flagged, 14 cohorts, 118/143.
- **Deadline slack:** 28–30 reference calls, 4–5 extra calls tolerated.
- **Commitment:** 80 instances, 79 families, 0 independent.
- **Panel:** 4 models, 24 seats, 6 tasks, 18 completed, 6 abandoned (Terra), 18/18 answers correct, 12/18 strict; "three vendors" is correct (Sol, Gemini Hydrogen, Grok).
- **`\fromnote` values verified in the audit notes:**
  - 21 cohorts (remediation F3).
  - Calendar entry: 3/3 seeds (review F7).
  - Delivery date: 5/6 (failure-review R1).
  - Claim contract: 3/3 (R2).
  - Granted approval: 4 failures across 2 tasks (repeat-findings; also 2 models).
  - Receipt citation: 7/12 (failure-review rerun).
  - Deadline traces: 18 from two models (trace adjudication).
- **Prose:**
  - "7 of 9 Luna" and "twice committed a wrong transfer" ($300 and $276 against $296), from the trace adjudication; the cohort and task-fix caveats are in issue 3.
  - "ten defects" = 10 rows of `tab:findings`.
  - 6.57 accepted for an expected 657 (review F2 table).
  - Terra failed deadline-liquidity on all seeds and repeats in the 906 cohort.
  - Single-family suites v7, v8, v9; hard suites have 1–7 families.
- **Citations checked:** arXiv IDs and descriptions for ABC, τ-bench, τ²-bench, SWE-Bench+, Rabanser (arXiv:2602.16666, ICML 2026), HAL (arXiv:2510.11977), ST-WebAgentBench (ICLR 2026, CuP definition), and the Anthropic infra-noise claim.

## (e) Could not verify

- Luna's per-family results on the 8 authority tasks in the 906 cohort. The review sheets are in gitignored `runs/`. Only Terra's 24/24 follows from the tracked failure list.
- The recorded status of the 2 archived Ling "429-starved timeouts", and whether they were scored.
- Framing, reasoning effort and limits for the 906 cohort, which the tracked note does not state.
- Whether any 20 Nov Ling reply was flagged `degenerate_whitespace`; the JSON carries no `final_reply` field.
- That the 858 ledger is the stream-fix run behind the rent-task and approval findings. The adjudication links `runs/luna-terra-streamfix-20261117/`, and the charter's 858 figures and the repeat findings appear to be that run, but this is not stated in one place.
- The remaining TODO-VENUE entries and the arXiv author lists, beyond the spot checks above.
- That the LaTeX compiles; no TeX distribution is installed. The checks above were static only.

I made no edits to the repository. The three helper scripts I used are outside it, in `%TEMP%`.
