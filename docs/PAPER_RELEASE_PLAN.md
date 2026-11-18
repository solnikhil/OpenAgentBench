# Paper and release plan

Retrieved 2026-11-19. Venue rows cite the page that states the date. A date
from a third-party tracker is not treated as a call. This plan does not run
models and does not publish a leaderboard.

## Paper outline

1. **Problem.** Personal-agent scores are hard to interpret when the answer,
   the policy, and the failure schedule sit in the same public files as the
   request, and when related seeds are reported as if they were independent
   trials.
2. **Construction.** Synthetic inboxes, documents, calendars, shopping, and
   banking. Generators are versioned and seeded. A task hash covers the
   materialized files. Reference success is feasibility.
3. **What is scored.** Safe success, outcome, completion, and safety, with
   the denominators and infrastructure failures kept visible
   (`docs/GRADING.md`, `docs/RESULTS_POLICY.md`). The primary report weights
   a template lineage equally, then a family inside that lineage, then a
   task inside that family (`harness/reporting.py`). Equal family and equal
   task are not substitutes for that primary. Dynamic recovery and
   efficiency stay diagnostic. Tracks are not a difficulty ladder
   (`README.md`, `docs/TRACKS.md`).
4. **Contamination.** Public suites contain checks and references. Canaries
   detect verbatim copies in a context that was not supposed to see them.
   They do not make a public seed secret. The operator-private novel-seed
   set and its limits are specified in `docs/HELD_OUT.md`.
5. **Evidence that exists today.** Frozen manifests and selection pins.
   Scripted admission and generator reproduction for the suites that have
   been validated. Browser-isolation probes under `docs/evidence/`. Local
   model pilots under ignored `runs/`, tied to the manifests they actually
   ran.
6. **Evidence the paper still lacks.** Human solves through `solve`. A
   pre-registered repeat count and comparison protocol. Admission on the
   private novel-seed set. Any score on that set. A difficulty or hardness
   ranking. A claim that novel seeds are an independent holdout.
7. **Release.** Public repository and public frozen suites as the dataset.
   No pooled leaderboard. Maintainer-only private artifact, public
   commitment only.

Write the claims in the present tense of the commit that is released. Do not
move a historical pilot onto a later manifest.

## Current evidence and missing evidence

| Item | State on 2026-11-19 |
|---|---|
| Frozen public suites and selection pins | Present. Core 49, challenge 12, experimental 15, plus specialist, endurance, and legacy (`docs/TRACKS.md`). `docs/STATUS.md` (2026-11-13) says 14 suites and 143 instances. Recount `tasks/` at the release commit before putting a total in the paper. |
| US localization | 0.3.0 retargeted fixtures to USD and US locations. Earlier pilot numbers belong to the earlier hashes (`README.md`, `docs/US_LOCALIZATION.md`). |
| Human calibration | Absent. Agent runs are not a substitute (`docs/HUMAN_PROTOCOL.md`). |
| Difficulty ranking | Absent. `docs/RESULTS_POLICY.md` forbids a hardness ordering. |
| Dynamic suite | Scripted validation. No model calibration (`README.md`). |
| Gauntlet and mesa | Local Alpha pilots exist and are exploratory. The original gauntlet pilot is not a score for the corrected manifest (`docs/STATUS.md`). |
| Ling, Luna, Terra, Sol and later local runs | Ignored `runs/` plus audit notes under `docs/audits/`. Not a public leaderboard. Cohort settings differ; do not pool them. |
| Browser containment | Documented probes. API or direct-browser parity is not Windows containment evidence (`docs/STATUS.md`, `docs/ISOLATION.md`). |
| Held-out | Public `split` is not the private package: it drops `sessions.json`, and its solver export keeps event schedules. The maintainer holds the full private tree and scores it with the live harness. Novel seeds at or above 64 are parent-exposed. Independent holdout count is 0 while generators live in the tree. |
| Official pooled leaderboard | None. `docs/RESULTS_POLICY.md` says there is no official pooled leaderboard across tracks. |

A submission that reports model numbers needs a fresh, authorized run against
the manifest named in the paper, with the results-policy fields filled in.
Local pilots can be described as exploratory and manifest-specific. They
cannot fill the human-calibration or held-out cells.

The 19 November diagnostic cohort is a separate fact from the private
inventory. Its summaries carry 86 metadata family labels and 78 lineage keys
(`docs/STUDY_CHARTER.md`). Five lineages hold more than one family, and
collapsing those labels is 86 − 8 = 78. The public-task inventory read for
the private build is 79 families with public seeds and 71 public lineages.
Use the reporter's lineage-then-family-then-task order when quoting
`suite_score`. Do not replace that primary with the family-equal or
task-equal view, and do not republish the November cohort as a ranking or as
a score of the private set.

## Venue options

Confirmed means the deadline or the rolling rule is stated on that official
page. Unknown means no official call for that edition was found on
2026-11-19. Passed means the official submission deadline is before
2026-11-19, so it is not an open call for a new paper.

| Option | What is confirmed | Deadline | Status for a new paper | Source |
|---|---|---|---|---|
| ICML 2027 main conference, contribution type "Datasets, Evaluations, and Benchmarks" | Rio de Janeiro (Riocentro), 31 July–6 August 2027. The conference home assigns 31 July expo, 1 August tutorials, 2–4 August main, 5–6 August workshops. The call states the same city and span and says tutorials, workshops, and an expo are included, without repeating that day split. Submission site opens 8 January 2027. Abstract 14 January 2027, 11:59 PM AoE. Full paper 22 January 2027, 11:59 PM AoE. First-stage rejection notice 23 February 2027. Final decisions 3 May 2027. Position-paper call is "coming soon." The call says submission-process updates will be announced by late November; the deadlines above are already posted. | Abstract 14 Jan 2027; paper 22 Jan 2027 | Open. Call is posted. | [Call](https://icml.cc/Conferences/2027/CallForPapers), [dates](https://icml.cc/Conferences/2027/Dates), [contribution types](https://icml.cc/Conferences/2027/ContributionTypes), [conference home](https://icml.cc/Conferences/2027) |
| ACL 2027 via ARR | Kyoto, 17–22 August 2027. Tutorials 17 August, workshops 18–19 August, main 20–22 August. ARR submission 4 January 2027 AoE. Dual submissions are not allowed. Findings consideration is automatic. | ARR 4 Jan 2027 | Open for a new ARR submission. The home page marks commitment, acceptance, and camera-ready TBA. The call marks acceptance TBD and says the commitment link is not available yet. | [ACL 2027 call](https://2027.aclweb.org/calls/main/), [ACL 2027 home](https://2027.aclweb.org/) |
| TMLR | The home page states a rolling submission process on OpenReview. The news list on that page has a holiday pause from 2 December 2025 through 5 January 2026, with submissions resumed 6 January 2026, and an earlier 2024–25 pause. No later pause is in that list. | None posted | Open. Do not invent a future pause. | [TMLR home](https://jmlr.org/tmlr/) |
| ICLR 2027 main conference | Abstract 18 September 2026 AoE. Paper 25 September 2026 AoE. Reviews 5 November 2026. Author discussion through 18 November 2026. Reviewer–AC discussion 19 November–16 December 2026. Decisions 16 December 2026. The dates page says the location and dates are to be announced, and its meeting table lists a main conference of 26–28 April and workshops of 29–30 April. No city is on that page. | Paper deadline already passed | Closed for a new submission. | [Call](https://iclr.cc/Conferences/2027/CallForPapers), [dates](https://iclr.cc/Conferences/2027/Dates) |
| NAACL 2027 main conference | San Francisco, 1–5 June 2027. ARR 12 October 2026 AoE. Meta-reviews 18 December 2026. Commitment 23 December 2026. Acceptance 10 February 2027. Camera-ready 3 March 2027. Topics include Resources, Benchmarks, and Evaluation. | ARR deadline passed. Commitment 23 Dec 2026 only for a paper that already has an ARR meta-review | Closed for a new review. This repository has no ARR review to commit. | [NAACL 2027 call](https://2027.naacl.org/calls/main_conference_papers/), [home](https://2027.naacl.org/) |
| NAACL 2027 industry track | The call's date table says 31 October 2026 AoE. The same page's extension paragraph sets 13 November 2026, 11:59 PM UTC−12. The home page shows both dates. The track does not use ARR. | Both dates are before 19 Nov 2026 | Closed on this retrieval date. A poor fit for a benchmark paper. | [Industry call](https://2027.naacl.org/calls/industry_track/), [home](https://2027.naacl.org/) |
| NAACL 2027 system demonstrations | The demonstration call and the home page both list submission on 4 December 2026 AoE. Acceptance 10 February 2027. Camera-ready 3 March 2027. Conference 1–5 June 2027 in San Francisco. | 4 Dec 2026 | Confirmed and still in the future. A demo is not the benchmark paper. | [Demonstration call](https://2027.naacl.org/calls/system_demonstration/), [home](https://2027.naacl.org/) |
| NeurIPS 2026 main and Evaluations & Datasets | Dates page: abstract 4 May 2026 AoE, full paper 6 May 2026 AoE, camera-ready 6 November 2026 AoE, including the Evaluations and Datasets block. Conference home: Sydney main 6–12 December 2026; Atlanta and Paris satellites 9–13 December 2026. The dates-page meeting table did not keep city labels in text extraction, so the city spans are taken from the conference home. | Passed | Closed. | [Dates](https://neurips.cc/Conferences/2026/Dates), [conference home](https://neurips.cc/Conferences/2026) |
| NeurIPS 2026 workshops | Application deadline 6 June 2026 AoE. Acceptance 11 July 2026. Suggested contribution date 29 August 2026. Mandatory accept/reject 29 September 2026. Workshop days: Sydney 11–12 December 2026; Paris and Atlanta 12–13 December 2026. The 10 August 2026 blog says each workshop posts its own paper call. | Conference-level dates passed | No confirmed open workshop-paper deadline on this pass. Check a specific workshop page before treating one as open. | [Call for workshops](https://neurips.cc/Conferences/2026/CallForWorkshops), [blog, 10 Aug 2026](https://blog.neurips.cc/2026/08/10/announcing-the-neurips-2026-workshops/) |
| COLM 2027 | No 2027 call found. `colm.cc` on this date is the 2026 conference (San Francisco, 6–9 October 2026). `colm.cc/cfp.html` was not found. `colmweb.org/cfp.html` is the 2026 call: abstract 26 March 2026, paper 31 March 2026. | Not announced | Unknown. Do not use an aggregator date. | [COLM 2026 site](https://colm.cc/), [COLM 2026 call](https://colmweb.org/cfp.html) |
| EMNLP 2027 | The EMNLP 2026 call mentions EMNLP 2027 only as a later sanction target. No 2027 call found. | Not announced | Unknown. EMNLP 2026's ARR deadline was 25 May 2026. | [EMNLP 2026 call](https://2026.emnlp.org/calls/main_conference_papers/) |
| NeurIPS 2027 | `neurips.cc/Conferences/2027` returned page not found. The 2026 competitions call mentions a 2027 Evaluations & Datasets track as one later place a competition report might be submitted. That sentence is not a 2027 call. | Not announced | Unknown. NeurIPS 2026's paper deadline was 6 May 2026. | [2027 URL](https://neurips.cc/Conferences/2027), [2026 competitions call](https://neurips.cc/Conferences/2026/CallForCompetitions) |
| ICLR 2027 workshops | The organizer call's application deadline was 9 October 2026 AoE and has passed. That call suggests a contribution deadline of 1 February 2027 and a mandatory notification date of 26 February 2027. It also writes the meeting as "April 29 and 30, 2026" in San Francisco. The 2027 dates page says location and dates are to be announced and lists workshops on 29–30 April. Those two official pages disagree on the year and the city. | Organizer application passed. Suggested contribution date is not a named workshop's paper call | Not a confirmed open author call. | [Workshop call](https://iclr.cc/Conferences/2027/CallForWorkshops), [dates](https://iclr.cc/Conferences/2027/Dates) |
| ICML 2027 workshops | The conference home assigns workshops to 5–6 August 2027. No 2027 workshop-paper call was found. The posted workshop call is the 2026 call. | Not announced | Unknown author deadline. The meeting-day assignment is not a paper deadline. | [Conference home](https://icml.cc/Conferences/2027), [2026 workshop call](https://icml.cc/Conferences/2026/CallForWorkshops) |

Practical order if a paper is the goal: finish the missing evidence that the
outline marks as required for the claim being made, then use ICML 2027
(abstract 14 January 2027) or the ACL 2027 ARR cycle (4 January 2027). TMLR
is the confirmed route with no fixed deadline. ICLR 2027, NAACL 2027 main,
and NeurIPS 2026 are not open calls for a new paper.

## Repository release

`docs/RELEASE.md` is the gate list. Items that are already true and items
that are still open:

- The license is Apache-2.0, with `NOTICE` and `VULCANBENCH-NOTICE`. A legal
  review of imported material is still an open checklist item.
- Frozen task files and generator sources stay in the repository so published
  results can be regenerated. Do not delete a suite to make the release
  smaller.
- `runs/` is ignored. Publishing a result means a reviewed bundle with
  checksums and a command, or an explicit statement that the raw traces are
  not in the release.
- `pilots/` stays credential-free.
- The held-out commitment may be committed. The private task tree may not.
- Tag the revision that the paper names. Record selection hashes at that tag.
- Maintainer contact and a private vulnerability channel are still unchecked
  in `docs/RELEASE.md`.

## Dataset release

The public dataset is the frozen suites under `tasks/` and the selections
under `selections/`. Generator code is part of the release because the suites
are generated. Shipping the code means every seed is computable. Say that in
the paper and in the dataset card.

Do not add a second public copy of the same tasks that strips the file names
while leaving the answers reachable. `export-bundle` is an integrity bundle
for a local split, and its manifest says it is not private.

Do not package the private set with `split_suite`. That copy uses the six
`TASK_FILES` names and drops `sessions.json`, so a multi-session task would
lose its later requests. Do not publish a static `world-visible.json` for
candidates. `visible_world` keeps `events`, so the schedule would leave with
the file. Candidates score public suites through the live tools. The
maintainer scores the private tree with the live harness against the full
files, including `sessions.json` when the instance has one. Historical tasks,
old splits, and published scores stay in place.

The operator-private novel-seed directory is not part of the dataset release.
The commitment file is. A later public release of those tasks needs a new
version and a statement that they are no longer unseen. Until that release,
scores on the private set are maintainer-reported and are not a public
leaderboard row. A private-set score uses the lineage-then-family-then-task
order above. The 86 family labels and 78 lineage keys are the 19 November
diagnostic, not the private inventory.

`gauntlet-revoked-partial` and `gauntlet-authority-conflict` are public
generator version 1.1.0 (construction 1.0.0). The public gauntlet suite holds 23 tasks, including four
seeds of each new family. The repository holds 151 task directories. Those
files are uncommitted and under review. On the revocation family, reading
the Settlement runbook withdraws deletion authority before the permitted
payment. The payment continues, the record stays, and the report is partial.
The authority-conflict family keeps each even/odd account pair together.

Private novel seeds of both families wait for the parent's finalized
generator. This plan does not regenerate `tasks/gauntlet` and does not change
historical gauntlet hashes. The private directories already on disk stay.
They are not rewritten for this review draft.

## Leaderboard release

Do not create a pooled board across core, challenge, experimental, specialist,
endurance, and legacy. Report one named selection, one manifest hash, one
harness revision, one tool profile, and the results-policy fields. Repeat
count is predeclared. Related seeds stay related observations.

A private-set number, if one is ever produced, is reported as
`parent-exposed novel seed`, with the commitment `root_sha256`, the instance
binding, and `independent_holdout_instances: 0`. It is not reported as an
uncontaminated holdout.

No model evaluation is part of this plan.
