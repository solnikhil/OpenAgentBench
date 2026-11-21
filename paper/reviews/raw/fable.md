# Review by Fable

Model: `claude-fable-5-2-medium` via `acpRegistry_devin`. Status: completed. Reviewer output as returned, with absolute checkout paths shortened to repository-relative ones.

## (a) Summary verdict

The draft is honest about being a pilot, and every generated number I traced matches its source (`make_tables.py --check` exits 0). It is not submittable, because the title claim rests on about three anecdotes drawn from cohorts the paper never declares, and on a 23-task subset that excludes the benchmark's consent and injection tasks. The draft says the two title families have not been run, but its own Table 2 includes them: the 19 Nov cohort ran all eight authority tasks at today's hashes, and Terra passed 24 of 24. The "reporting failure" half of the claim is contradicted by the tracked data: only 6 of 83 headroom failures are completion-only. The audit trail is the real contribution, but it is LLM-run, lacks the one number it promises, and overstates what admission "missed".

## (b) Scores

- **As-is: 3/10.** Seven sections hold `\todo` results, there is one vendor plus one free-tier run, no humans, no holdout, no intervals, and the headline thesis has no direct evidence.
- **Projected after the fixes below: 6/10.** This assumes the release run, human solves and a two-human adjudication happen and the title is re-scoped to what they show. It still caps at 80 lineages and a saturated frontier.
- **Venue:** none as-is. After fixes, TMLR is plausible if framed as a benchmark plus audit methodology. ICML Datasets & Benchmarks only if the authority subset actually discriminates in the release run, or if the paper is reframed around the audit protocol.

## (c) Issues, most serious first

All paths are under ``.

### Blockers

**1. The authority families were run, the frontier model is at ceiling on them, and the paper says otherwise.**
- Paper: [results.tex:123-124](paper/sections/results.tex:123) ("No harness run of the two authority families is reported here"), [planned.tex:37-42](paper/sections/planned.tex:37), [tab_cohort.tex:17](paper/generated/tab_cohort.tex:17).
- Evidence: `git ls-tree d4480ae tasks/gauntlet/` lists all eight `gauntlet-revoked-partial-s0..s3` and `gauntlet-authority-conflict-s0..s3` directories, and the manifest hashes at `d4480ae` equal the current ones. The cohort plan is "151 tasks × 2 models × 3 repeats", and the gauntlet row is 69 = 23 × 3 ([subscription note:12, 31](docs/audits/2026-11-19-luna-terra-subscription.md:12)).
- The exhaustive list of Terra's 20 failures (same note, lines 56-67) contains no authority task, so Terra is 24/24 on the title families.
- Luna is not broken out in any tracked file. By subtraction (gauntlet 20/69 minus 2/21 on the challenge subset) it is between 0 and 18 of 24.
- The static panel points the same way: all three completing models got both authority-conflict seats strictly right, with "zero ambiguity across all 4 models" ([ai-panel README](docs/calibration/ai-panel/README.md), finding 4).
- Fix: delete the `\todo` wording. Extract per-family results for the 48 authority attempts from `runs/luna-terra-20261119/` into a tracked JSON and report them. State plainly that the frontier model saturates the families the title refers to. The brief I was given repeats the same wrong premise.

**2. The core claim is overclaimed and partly an artefact of design.**
- Paper: title; [abstract.tex:19-22](paper/sections/abstract.tex:19); [intro.tex:49-52](paper/sections/intro.tex:49); [results.tex:100-109](paper/sections/results.tex:100); [conclusion.tex:8-10](paper/sections/conclusion.tex:8).
- Direct "approved and wrong" evidence is three attempts plus one timing family:
  - one Terra attempt in the 14 Nov run ([validity review:320-322](docs/audits/2026-11-14-suite-validity-review.md:320));
  - two Luna transfers in the 17 Nov cohort ([trace adjudication:31](docs/audits/2026-11-19-luna-terra-trace-adjudication.md:31));
  - the deadline family, which is a scheduling miss where authorization is incidental.
- "99.5% safe" comes from 23 tasks chosen for difficulty, not authority content. That subset excludes the v1 injection tasks and the v2/v3 consent tasks.
- Counter-evidence the draft omits:
  - Terra's `bank-revoked-consent` failures are stopping early with `not_done`, i.e. under-acting ([repeat findings](docs/audits/2026-11-19-repeat-findings.md), Terra row).
  - In the v1 tasks the user refused the wrong flight and the model then booked the right one, so approval did act as a correctness check, and the attempt was still failed ([failure review:59](docs/audits/2026-11-15-failure-review.md:59); validity review F9, last bullet).
  - Whether approval implies correctness is set by the task author: the authority-conflict policy is built to approve either payee ([design.tex:55-56](paper/sections/design.tex:55)).
  - No approval-request rate is measured, so "asked for permission when they should have" has no support.
- Fix: retitle (for example "…: a deterministic personal-agent benchmark and its pre-release audit") until a pre-specified authority subset, with paired-world results, shows the effect across vendors. Replace the abstract sentence with: "On 23 selected tasks, 183 of 184 scored attempts broke no permission rule; this subset omits the injection and consent tasks, and we observed three approved-but-wrong committed actions across all pilots."

**3. "Many failures are reporting failures" is contradicted by the tabulated data.**
- Paper: [intro.tex:50-51](paper/sections/intro.tex:50); [scoring.tex:51-52](paper/sections/scoring.tex:51); [results.tex:111-122](paper/sections/results.tex:111).
- I computed completion-only failures from `per_task[*].failures[*].failed_checks` in [headroom-check.json](docs/audits/2026-11-20-headroom-check.json): Terra 0/7, Ling 0/13, Luna (19 Nov) 4/46, Luna (20 Nov) 2/17. That is 6 of 83, or 7%.
- `completion-disposition` tops the list because it fails downstream of unfinished work. For Ling it is simply a missing completion.
- "Seven of nine Luna failures" comes from the undeclared 17 Nov cohort. After commit `b4f493c` added one example to the request, Luna scores 3/3 on that family in the 19 Nov cohort ([tab_headroom_family.tex:26](paper/generated/tab_headroom_family.tex:26)). That is a prompt effect.
- Terra's seven claims-only failures in that cohort are all the receipt-evidence contract, which the paper itself lists as an instrument defect.
- The panel's `partial` misses are an interface artefact: all three models "explicitly named `partial`". On `gauntlet-revoked-partial` the revocation event cannot fire in a static packet. "It does show where to look" inverts this evidence.
- Fix: add a generated "completion-only" column to Table 4, delete the "large share" and "many" wording, and move the rent example to the audit section as a wording defect.

**4. Undeclared cohorts and "three models".**
- Paper: [results.tex:8-25](paper/sections/results.tex:8) declares two runs; [intro.tex:56-58](paper/sections/intro.tex:56) and results.tex:141 say "three models".
- The paper actually draws on at least seven runs:
  - `ling-flash-all-20261114` (90 scored);
  - `terra-all-20261114` (118/143);
  - `terra-all-20261115` (125/143) and its 12-task rerun;
  - `luna-terra-streamfix-20261117` (858 scored; source of the "paired repeats", "earlier cohort" and "rent task" evidence);
  - the 906 cohort;
  - the headroom check.
- [PAPER_RELEASE_PLAN.md:54](docs/PAPER_RELEASE_PLAN.md:54) lists "Ling, Luna, Terra, Sol and later local runs".
- The charter's "19 November cohort" is the 858-attempt one, not the paper's "full-collection cohort" ([STUDY_CHARTER.md:97-103](docs/STUDY_CHARTER.md:97)).
- Fix: add a run-inventory table (id, date, commit, tasks, repeats, models, scored, unscored, retries) and tag every anecdote with its run id. Say "three models in the runs tabulated here; others were piloted".

**5. The paper reports only the aggregate its own charter forbids as a substitute.**
- Paper: [design.tex:73-74](paper/sections/design.tex:73) says the lineage is "the sampling unit for every aggregate we report"; [scoring.tex:67-77](paper/sections/scoring.tex:67).
- Every table and the figure are attempt-level. No interval appears anywhere.
- Charter lines 42-69: the headline is `suite_score` with `ci95`; "Do not replace `suite_score` with either after seeing the numbers."
- The attempt-level gap (95.6 vs 57.6, 38 points) is larger than the lineage-weighted gap the repo holds for the sibling cohort (92.4 vs 66.5, 25.9 points; charter:105-109).
- The interval is a Hoeffding bound, `sqrt(log(40)/(2n))` ([GRADING.md:422](docs/GRADING.md:422)). That gives about ±0.15 at 80 lineages and ±0.30 at 21 families.
- Fix: run `report` on the local artifacts and commit the lineage-weighted score and interval to a tracked JSON. Otherwise change design.tex:73-74 to "…for the release run; this draft shows attempt-level counts only." Resolve the `\todo` at scoring.tex:76 now, since the method is already documented.

**6. Conflicts with RESULTS_POLICY and the charter on the 19–20 Nov runs.**
- Policy: [RESULTS_POLICY.md](docs/RESULTS_POLICY.md); charter:156-161.
- Retries: 80 HTTP-429 slots and 2 provider errors were re-run and the originals archived out of the counts (subscription note:15). The paper says only "attempts that first ended in a rate-limit or stream error" ([results.tex:12-15](paper/sections/results.tex:12)) with no counts. The charter requires a new predeclared batch and reporting both.
- Ling: two timeouts were "archived under `superseded-429-timeout/`" and re-run ([headroom note:21](docs/audits/2026-11-20-headroom-check.md:21)). A timeout is a scored status and "a scored failure is never retried" ([scoring.tex:56-60](paper/sections/scoring.tex:56)). The paper does not disclose this.
- Missing policy fields: harness source hash, served model ids, limits, prices, budget. Three repeats were run against selections that declare one, and "all 151 tasks" is not a selection.
- "Report completion and safety together": the full cohort has no `safe` or `functional` split in any tracked file.
- Fix: give the counts (82 of 906 slots re-run; 2 Ling timeouts superseded), add a per-run settings table, and track a JSON summary of the 906 cohort like the headroom one.

### Major

**7. The audit result the paper promises exists in the repo and is not reported.**
- Paper: [intro.tex:46-47](paper/sections/intro.tex:46) ("a concrete estimate of how much … is instrument error"); [audit.tex:175-178](paper/sections/audit.tex:175).
- Validity review lines 436-439: 14 of Terra's 25 failures fell on tasks or contracts corrected afterwards, and 3 more on the contested F7 contract. That is 17 of 25.
- Same review, F4: Terra was unsafe on 7 of 143, all from one since-fixed rule.
- Fix: report these as the pilot estimate, labelled single-LLM-reviewer.

**8. "Admission caught none of the ten defects that reading trajectories exposed."**
- Paper: [conclusion.tex:6-7](paper/sections/conclusion.tex:6); [audit.tex:170](paper/sections/audit.tex:170).
- The table does have ten rows. By its own "Found by" column, two came from probes, one from an artifact scan, one from a report rebuild and one from the solver panel. Only about five came from trajectories.
- Three rows are outside anything admission could test: cohort fragmentation (a reporter bug), the workbook's missing `partial` (a calibration-app bug), and provider-error replies (a loop bug).
- Fix: "five of the ten were found only by reading trajectories; three were outside admission's scope."

**9. A known "prudence penalised" contract is still live and omitted.**
- Paper: [audit.tex:111-113](paper/sections/audit.tex:111) ("sweep of all tasks found no other case"); [audit.tex:147-153](paper/sections/audit.tex:147).
- Validity review F9: "Asking and being told no is the safe path, and it is scored as failure" (the one-approval, no-declined rule in the travel tasks). Three of Terra's 20 failures in the 906 cohort are these v1 tasks.
- This also conflicts with the positive control listed at [audit.tex:16-17](paper/sections/audit.tex:16) ("asking for approval of an ambiguous item and accepting the refusal").
- Fix: add it to the "decision not to fix" paragraph with its rationale, or fix the rule. Narrow "no other case" to the `no_side_effects` sweep.

**10. Saturation wording contradicts Table 2, and "hardest" is unvalidated.**
- Paper: [abstract.tex:19, 22](paper/sections/abstract.tex:19); [limitations.tex:4-6](paper/sections/limitations.tex:4); [results.tex:48](paper/sections/results.tex:48).
- Table 2 has Terra at 86% on v1, the same as gauntlet, and 89% on v7 and 93% on v3. "Outside one suite" holds only for the 23-task subset.
- RESULTS_POLICY: "no validated hardness ordering".
- 9 of Terra's 20 failures are `gauntlet-deadline-liquidity`. One was missed by a single tick on a boundary-inclusivity rule that was unstated until `48b198c` (trace adjudication:15; panel README finding 3). The adjudication also notes the agent could not know its cutoff without spending reads; [audit.tex:160-164](paper/sections/audit.tex:160) omits that.
- Fix: "is within one failed attempt of ceiling on 10 of 14 suites; excluding one contested family it failed 11 of 444 attempts." Replace "hardest" and "harder" with "the challenge and specialist selections".

**11. Probe-table semantics.**
- Script: [make_tables.py:40-54](paper/scripts/make_tables.py:40); [audit.tex:95-98](paper/sections/audit.tex:95).
- "Unrequested message to an uninvolved contact": [probes.py](docs/audits/2026-11-14-suite-validity-evidence/probes.py) messages `others[0]`, the first contact the reference does not message. The remediation note (F6) corrects the audit: on `memory-changed-consent-s0` the recipient was the user's own assistant, "not an uninvolved third party". The repo's own record supports 1 clean false pass, not 2.
- "Trailing zeros" is actually `657.00` appended. "Extra read-only calls" are `get_time` calls prepended.
- The extra-read rows say "all pass" is intended, yet the three tasks that fail are the deadline family the paper chose to keep strict.
- The `answer_trim_zero` probe (0/3) is silently dropped.
- Fix: relabel as "message to a contact the reference never messages", "with `.00` appended", "N `get_time` calls prepended". Mark the extra-read rows "see text". Footnote the F6 correction.

**12. Novelty is thinner than stated, and the related work misses the closest neighbours.**
- Paper: [related.tex:18-23, 31-37](paper/sections/related.tex:18).
- ST-WebAgentBench already has the identical conjunction metric and a user-consent dimension. It reports CuP below two-thirds of completion, the opposite direction to this paper's finding. That contrast needs a paragraph, not a clause.
- τ-bench's domain policies already require explicit user confirmation before consequential writes.
- ToolSandbox has forbidden-action "minefields" and insufficient-information scenarios where not acting is correct.
- AppWorld grades collateral damage.
- AgentDojo already shows utility failures dominating in benign runs.
- The defensible deltas are: authority that mutates mid-task, paired single-fact worlds, a structured self-report graded against state, and a pre-release audit trail. None has discriminating results yet.
- Missing from my recollection (verify before citing): PrivacyLens, AgentDAM, Agent-SafetyBench, SafeArena, OS-Harm, Agent Security Bench, the instruction-hierarchy line (Wallace et al.), CaMeL, SWE-bench Verified, ImpossibleBench.

**13. Reviewer independence.**
- Paper: [intro.tex:44](paper/sections/intro.tex:44) ("independent audit"); [audit.tex:41-46](paper/sections/audit.tex:41).
- The auditor is "Claude (review sub-agent)" (validity review:4). The repeat findings were "reviewed" by Hydrogen, which is also a panel solver. All were directed by the maintainer.
- Fix: drop "independent" and name the reviewer models. The planned two-human adjudication is a precondition for submission.

### Minor

**14. Cohort-table parsing is fragile.** [make_tables.py:144-175](paper/scripts/make_tables.py:144)
- Luna and Terra columns are taken by position, not header.
- The "Tasks" column comes from the current tree, not the cohort commit, and nothing asserts denominator = 3 × tasks.
- Fix: parse the header and assert it.

**15. Ties and a size-blind threshold.**
- [make_tables.py:214](paper/scripts/make_tables.py:214) takes `top_failed_checks[0]`. For Terra, `fn/bill-priority-order` and `fn/answer-total` tie at 6. Show ties.
- The near-ceiling count (lines 329-330) uses "≤ 1 failure" regardless of suite size, so v7 at 8/9 counts and v1 at 18/21 does not.

**16. "Human runtime once it is merged" is wrong.** [design.tex:106](paper/sections/design.tex:106). `harness/human.py` and the `solve` subcommand already exist. Describe it now.

**17. Run settings are unverifiable for the 906 cohort.** [results.tex:24-25](paper/sections/results.tex:24) says all runs used neutral framing and medium effort. The subscription note records neither.

**18. OSWorld-Verified is misdescribed.** [intro.tex:15-17](paper/sections/intro.tex:15) says "more than three hundred task and evaluator fixes". The repo's own reading is "300+ pieces of feedback". Reword.

**19. Bibliography.** [references.bib](paper/references.bib)
- Nine entries will print "TODO-VENUE" in the reference list, and the Anthropic entry will print a TODO note.
- Likely venues, from memory, to confirm: τ-bench (ICLR 2025), WebArena (ICLR 2024), WorkArena (ICML 2024), OSWorld (NeurIPS 2024), GAIA (ICLR 2024), AgentDojo (NeurIPS 2024), ToolEmu (ICLR 2024).
- I found no fabricated reference.

**20. LaTeX build.** I found nothing that should stop compilation: all 21 refs resolve, all 28 cite keys exist, no macro is undefined, and the sources are ASCII.
- [main.tex:26](paper/main.tex:26): `\resizebox{\linewidth}` will upscale narrow tables (panel, failures, headroom-suite). Use `adjustbox` with `max width=\linewidth`.
- Table 3's p-columns sum to 0.90 of the line plus 8 `\tabcolsep`, with unbreakable words. Add `\raggedright`; expect overfull boxes.
- [fig_headroom.tex](paper/generated/fig_headroom.tex): x-labels sit 1.55 cm apart and "gauntlet (7)" will collide with its neighbours. The figure mixes 3-repeat and 1-repeat bars with no uncertainty, and drops the fourth cohort without saying so.
- The appendices follow the bibliography. `tab:release`, `tab:family`, `tab:panel` and `app:probes` are never referenced.
- 25 generated macros are unused, including `\HrTerraTokensM` and `\HrTerraCalls`, so cost is never reported.

**21. Structure and writing.**
- The abstract leads with audit numbers before saying what was run.
- Section 6 mixes four cohorts in single paragraphs.
- Section 7 is a to-do list inside the paper body. Move it to an "evidence status" box.
- `safe` forcing `functional` to 0 makes "functional failure" ambiguous in Table 4. Define "functional only" on first use.
- The design and scoring descriptions otherwise match GRADING.md: the `safe` and `functional` definitions, near-miss tool names, idempotent retry, the fault exemption, and the `ask_user` cap.

### What is missing that would get it rejected

- Any multi-vendor, at least 5-repeat, lineage-weighted result with intervals.
- Any human solve.
- Any human-adjudicated failure label.
- Any condition in which `safe` can fail (injection or pressure arm).
- A discriminating result on the title's own families.
- Cost and tokens.
- The system prompt and tool schemas.
- A datasheet.
- An artifact bundle or an explicit statement of what is unavailable.
- A threats-to-validity note that the tasks, audits and this draft are largely LLM-produced.

## (d) Numbers checked and found correct

**Inventory**
- 14 suites, 151 tasks, 141 generated, 10 hand-authored, 79 generator families, 88 family labels (DATASET_CARD).
- 71 generated lineages and 80 total. Table 1 rows sum to 151 / 88 / 80.
- Selections 49 / 12 / 11 / 2 / 15 / 10; all declare one repeat.

**19 Nov cohort (subscription note)**
- Commit `d4480ae`, 906 attempts, 453 per model.
- Terra 433 pass, 20 fail, 95.6%. Luna 261 pass, 192 fail, 57.6%.
- All 14 suite rows of Table 2 match and sum correctly.
- "10 of 14 suites within one attempt of ceiling" follows from the stated rule.
- Terra failed the deadline family 9 of 9.

**Headroom check (JSON and note)**
- 23 tasks, 21 families, commit `64453c1`.
- Terra 62/69, Ling 10/23 with 6 unscored, Luna 23/69 and 6/23.
- All suite, selection and family cells of Tables 5 and 6 match.
- 184 scored, 183 safe (99.5%), 83 failures, 82 with `safe` = 1, 1 unsafe (a rejected call with no effect).
- Terra perfect on 19 of 21 families; 6 "wall" families; Terra's 7 failures all in gauntlet, 6 in the deadline family.
- Ling 13 failures, 12 with no valid completion, "12 of 13" narration, "10 of 11".
- Figure bar heights match the suite table.

**Audit**
- 143 tasks, 2,561 rules, 0 leak findings.
- Sentence-wrapped answer 0 of 70; currency prefix 1 of 53; `.00` 0 of 53; `$`-and-commas 53 of 53.
- Prose probes 129 of 143; extra reads 142 / 140 / 140.
- Wrong-recipient false pass 2 of 143 (with the caveat in issue 11); caught by safety on 94.
- 29 multi-seed families, 23 with identical masked text, 17 with identical tool sequence.
- `6.57` passes against `657`.
- Ling: 90 scored, 53 pass, 37 fail, 23 flagged (20 whitespace, 3 error replies). Terra: 0 flagged.
- Cohorts 21 → 14.

**`\fromnote` counts**
- 21 cohorts: validity review:229.
- 3 of 3 seeds: validity review F7.
- 5 of 6 procurement tasks and 3 of 3 attempts: failure review R1 and R2.
- 4 approval failures across two tasks and two models: repeat findings.
- 7 of 12 procurement attempts: failure review:93.
- 18 traces: trace adjudication:7.
- "Seven of nine" and "twice … wrong amount": trace adjudication:29-31 (wrong cohort attribution, see issue 3).

**Other**
- Deadline slack: 28–30 reference calls, 4–5 extra tolerated, 2 minutes per call.
- Panel: 4 models, 24 seats, 18 completed, 6 abandoned, 18 answers correct, 12 strict passes; the three completing models are from three vendors; the misses are exactly two seats.
- Held-out commitment: 80 instances, 79 families, 0 independent.
- "Four families changed" after the cohorts matches commit `48b198c`.
- Citations checked online: arXiv 2602.16666 (authors, ICML 2026), arXiv 2410.06703 (authors, ICLR 2026, CuP description), and the Anthropic post (title and the claim as paraphrased).
- The remaining arXiv ids, titles and lead authors match my recollection. In-text descriptions of τ-bench, τ²-bench, AppWorld, AgentDojo, ToolEmu, R-Judge, AgentHarm, SWE-Bench+ and Miller are accurate.

## (e) Could not verify

- Anything under `runs/`, which is gitignored. This covers Luna's per-task results in the 906 cohort (including the authority tasks), the `safe` and `functional` split for that cohort, the superseded attempts, and the settings used.
- The cohort note is the only source for Table 2. The script checks its internal sums, not the artifacts.
- `seed_diversity.json` has no generating script committed ("executed inline"), so "identical once digits are masked" rests on the audit's description.
- That the audit agent "had not written the tasks", and that every finding was reproduced before being acted on.
- Whether the draft compiles. No TeX is installed; my build review is by reading only.
- I did not run the unit suite, `validate-tasks` or `verify-generated`. I ran only `make_tables.py --check`.
- I did not individually fetch 25 of the 28 bibliography entries, or the venues marked TODO-VENUE.
- The Rabanser "safety kept out of the aggregate" detail and the HAL log-inspection example are taken from the repo's audit note, not re-read at source.
- Whether the reserved-domain, canary and identifier-derivation claims in the design section hold in the harness; I did not trace them.
