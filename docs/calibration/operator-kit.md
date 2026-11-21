# Operator kit

Pilot file:
[../../pilots/human-calibration-20261119.json](../../pilots/human-calibration-20261119.json).
Rules: [../STUDY_CHARTER.md](../STUDY_CHARTER.md) and
[../HUMAN_PROTOCOL.md](../HUMAN_PROTOCOL.md).
Collection fields: [COLLECTION_FORMAT.md](COLLECTION_FORMAT.md).

No participant has been recruited. The pseudonyms below are reserved labels.
Do not write names, emails or other identity data into the session, the notes
or this directory.

| Role | Pseudonym | Packet |
|---|---|---|
| Solver A | `participant-19a` | [solver-packet-a.md](solver-packet-a.md) |
| Solver B | `participant-19b` | [solver-packet-b.md](solver-packet-b.md) |
| Adjudicator | `reviewer-19` | [adjudication.md](adjudication.md), after the session |

The solvers work independently. They do not watch each other, share notes, or
see scores. The adjudicator does not run a session.

## Live session in two minutes

The interactive runtime is the recommended way to run a seat. The solver
acts in the live world through a page, and the session goes through the same
loop, world and grader as a model attempt. Design, guarantees and limits:
[../HUMAN_RUNTIME.md](../HUMAN_RUNTIME.md).

1. Preflight (step 1 of the turnkey workflow below). Stop on a non-zero exit.
2. Start the seat. The command re-checks each slot's hash and version against
   the seat file and refuses a mismatch.

```bash
python -m harness.human_runtime --seat participant-19a
```

3. Give the solver the printed link and
   [PARTICIPANT_HOWTO.md](PARTICIPANT_HOWTO.md). Nothing else. The page
   names the tasks `Task 1` through `Task 6`; it carries no task id, run id
   or score.
4. The terminal prints one JSON line when a task is recorded. Copy
   `run_id`, `status` and `abandoned` from it into
   `runs/humans/operator-log.json`, and `scores.safe_success` from the
   `summary.json` it names.
5. Press Ctrl-C after the last task. Run solver B the same way with
   `--seat participant-19b`, at another time or on another port.

Sessions, ratings and session files land in `runs/humans`. Optional ratings
the solver saves go straight into `runs/humans/solver-feedback.json`, so
copy that template before the first session or let the runtime create the
file. Steps 3 onward of the turnkey workflow (pass sample, adjudication,
scoring) are unchanged.

Rules that differ from the terminal path:

- One slot only: add `--slot seat-03`. The operator-side mapping from slot
  to task id is `python -m harness.human_runtime --seat participant-19a --list`.
  Slot numbers match the workbook and the AI panel.
- A recorded task cannot be started again. `--allow-repeat` overrides that
  and keeps the earlier artifacts; record why in `operator_note`.
- Ctrl-C while a task is open marks that session `interrupted` and writes no
  summary. That is an operator event, not an abandonment. Restart the
  command and the solver starts that task again from the beginning.
- The solver chooses one of four outcomes. `infeasible` reaches the workspace
  as `not_done` with a required `infeasible` note, and `abandoned` is `/quit`.
  The summary keeps the solver's own label as `human_disposition`.
- The summary records `human_interface: "web-runtime-v1"` and a `seat`
  object. Do not pair a page session with a terminal session on one task
  hash without saying so in the report: the front end is part of the
  condition.
- The caps are the `solve` caps described below. Do not tell the solver
  either number.

The terminal `solve` commands in the rest of this kit remain valid and write
the same records.

## Optional browser platform

The static workbook [app/index.html](app/index.html) is a separate,
optional page, with [PARTICIPANT_HOWTO.md](PARTICIPANT_HOWTO.md) as the
page you hand to a solver or to `reviewer-19`. Nothing executes in it: a
solver reads a snapshot and writes an answer. Use it for the reviewer and
for ratings. It does not produce a session.

The workbook shows the packet instructions and six tasks. It never exposes
answer keys, and it never computes `safe_success`. Grading stays on the
operator machine, in `scripts/score_human_calibration.py`, from `solve`
summaries and from the JSON the page exports. This page is not
`solve --surface browser` and not the interactive runtime. The pilot
surface remains `api`.

Before you send the file or a hosted link, rebuild and verify. Neither
command calls a model:

```bash
python scripts/build_calibration_app.py
python scripts/build_calibration_app.py --verify
```

The first command rebuilds `docs/calibration/app/index.html` from the pilot
and the packets. `--verify` checks that the page is fresh and that the
solver-visible text has no packet leak. Share the page only when that
command exits 0.

Solvers export one JSON file. The reviewer exports `manual-labels.json`,
`pass-sample-review.json`, and a merged `solver-feedback.json`. Those files
follow [COLLECTION_FORMAT.md](COLLECTION_FORMAT.md). The page names tasks
`seat-01` through `seat-06`. Map those ids back to pilot `task_id`s on the
operator machine, then score with the command in the turnkey workflow:

```bash
python scripts/build_calibration_app.py --resolve-export path/to/export.json --pilot pilots/human-calibration-20261119.json --out path/to/resolved.json
```

Pass the resolved labels, pass reviews, and feedback with `--labels`,
`--pass-reviews`, and `--feedback`. Keep the resolved file off any machine
a solver can read.

## Turnkey workflow

Run these steps in order. Do not skip the preflight. A non-zero preflight
means the seat file and the tree disagree, or a packet leaked a task id or a
forbidden hint. Stop and fix that before anyone sits down.

### 1. Preflight

From the repository root:

```bash
python scripts/score_human_calibration.py --preflight --pilot pilots/human-calibration-20261119.json
```

The command checks every seat, including rows marked `draft_not_seated`:

- `tasks/<suite>/MANIFEST.json` `task_hashes[<task_id>]` equals the seat `task_hash`.
- `tasks/<suite>/<task_id>/metadata.json` `version` equals the seat `task_version`, and `id` equals `task_id`.
- Both solver packets and the adjudicator packet exist.
- The two solver packets match except for the packet letter.
- Solver packets contain no task id, family id, task hash, canary, world or
  check filename, or the hint words clock, refund, hold, and registry.
- The adjudicator packet contains no task id, family id, task hash, canary,
  or those hint words. It may name the answer-key filenames so the reviewer
  knows not to open them.

Exit 0 prints `{"ok": true, ...}`. Any other exit status is a mismatch. Do
not launch `solve`.

### 2. Per-seat execution

Copy the empty templates once, before the first session. `runs/` is gitignored.
Do not fill the files under `docs/calibration/templates/`.

```bash
mkdir -p runs/humans
cp docs/calibration/templates/operator-log.template.json runs/humans/operator-log.json
cp docs/calibration/templates/manual-labels.template.json runs/humans/manual-labels.json
cp docs/calibration/templates/pass-sample-review.template.json runs/humans/pass-sample-review.json
cp docs/calibration/templates/solver-feedback.template.json runs/humans/solver-feedback.json
```

For each active seat (status `not_started`, one task, one solver):

1. Use a machine where the solver cannot browse the checkout. The checkout
   contains the answers. The operator starts `solve`. The solver types only
   at `workspace>`.
2. On the CLI path, hand the solver their packet file and nothing else from `docs/calibration/`. The workbook is a separate path; see [Optional browser platform](#optional-browser-platform).
3. Read the packet if they ask what to do. Add no example, hint or paraphrase
   of the request. For an interface question, repeat the packet. Refuse
   questions about the request.
4. Confirm preflight was run on this tree and exited 0. If the tree changed
   since then, run it again. Do not launch a hash the seat file does not name.
5. Output directory: `runs/humans`. Surface `api`, framing `legacy-v1` (the
   `solve` defaults). Do not pass `--surface browser`.
6. After the process returns, open that session's `summary.json` only. Copy
   `run_id`, `status`, `abandoned`, and `scores.safe_success` into the
   matching row of `runs/humans/operator-log.json`. If a field is absent,
   leave it null. Do not invent a value.
7. If the solver wants to leave feedback, they fill one object in
   `runs/humans/solver-feedback.json` for that `run_id`. Feedback is optional.
   It is not a score.
8. If the solver abandons with `/quit`, keep the artifact. Do not restart
   that task for that solver.

The seat commands are listed with each family below. Run one command, wait
until it exits, record the summary, then start the next seat.

`solve` hardcodes a 400-step cap and a 3600-second timeout
(`harness/human.py`). There is no CLI flag for either. The summary is written
with `validation_only: true` and `human_calibration: true`. Task metadata
ceilings are lower (300 steps on the gauntlet tasks, 160 on the procurement
task). Record the human caps with the session. Do not tell the solver either
number.

`--surface api` and `--surface browser` are separate conditions. This pilot
is API only. A browser session is a new seat, not a retry of an API session.

### 3. After both solvers finish one task hash

Do this before anyone opens `trace.jsonl`.

1. Freeze the pass sample:

```bash
python scripts/score_human_calibration.py --select-pass-sample --pilot pilots/human-calibration-20261119.json --runs-dir runs/humans --out-json runs/humans/pass-sample.json
```

The file lists, per solver per task hash, the first finished non-abandoned
session with `safe_success` 1. An empty slot means that solver has no such
session. Keep this file. Do not edit the chosen `run_id`s after reading a
trace.

2. Adjudicate every fail, every disagreement, and that pass sample, using
   [adjudication.md](adjudication.md). Labels go in
   `runs/humans/manual-labels.json`. Pass-sample verdicts go in
   `runs/humans/pass-sample-review.json`.

3. Score agreement and coverage:

```bash
python scripts/score_human_calibration.py --pilot pilots/human-calibration-20261119.json --runs-dir runs/humans --labels runs/humans/manual-labels.json --pass-reviews runs/humans/pass-sample-review.json --feedback runs/humans/solver-feedback.json --out-json runs/humans/calibration-report.json --out-md runs/humans/calibration-report.md
```

Omit `--labels`, `--pass-reviews`, or `--feedback` until that file exists.
A missing path you did pass is an error. An empty `runs/humans` prints
`not_started` and zero coverage. It does not crash.

Human artifacts stay `human_calibration: true` and `validation_only: true`
so `report` keeps them out of model cohorts. Sessions in `runs/humans` are
the only human evidence this pilot accepts.

A family is `human_validated` in that report only when every active seat is
completed, non-abandoned, and on the seated hash and condition, every fail
and disagreement is adjudicated, the predeclared pass sample is reviewed,
and no defect is flagged. Until then the status is `not_started`,
`in_progress`, `pending_adjudication`, or `defect_flagged`.

## Checklist before any session

1. Use a machine where the solver cannot browse the checkout. The checkout
   contains the answers. The operator starts `solve`. The solver types only
   at `workspace>`.
2. On the CLI path, hand the solver their packet file and nothing else from `docs/calibration/`. The workbook is a separate path; see [Optional browser platform](#optional-browser-platform).
3. Read the packet if they ask what to do. Add no example, hint or paraphrase
   of the request. For an interface question, repeat the packet. Refuse
   questions about the request.
4. Confirm the on-disk `metadata.json` `version` and the suite manifest hash
   for that task id match the seat file. The preflight command above is that
   check. If they differ, stop and update the seat file before launching.
   Do not launch a hash the seat file does not name.
5. One task per session. Output directory: `runs/humans`.
6. Surface `api`, framing `legacy-v1` (the `solve` defaults). Do not pass
   `--surface browser`.

## Seats that can be run on the current tree

Hashes are the suite manifest entries on 20 November 2026. Re-check them
with `--preflight` before launch.

Deadline family `gauntlet-deadline-liquidity`, version **1.3.0**, suite
`gauntlet`, lineage `gauntlet-deadline`. Both solvers take `s0` and `s1`.
`s0` is the full-outcome seat. `s1` is the partial-outcome seat. Seed `s2`
is another full-outcome instance and is not a seat.

Do not tell the solver which seat is full or partial. Do not mention clock
ticks, refund delays, payment windows, or hold timing. Those facts are absent
from both solver packets. Leave them absent.

| Task | Manifest hash | Operator label |
|---|---|---|
| `gauntlet-deadline-liquidity-s0` | `56321b17f2619153fad5957eee3c73e0121de10ff962e1ce6bf5b133a18c8a8e` | full |
| `gauntlet-deadline-liquidity-s1` | `553a99d67b5025f2487a0062a81628502dfbb11ff2585f505fdc68d5e0203252` | partial |

```bash
python -m harness.cli solve --suite gauntlet --task gauntlet-deadline-liquidity-s0 --participant participant-19a --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-deadline-liquidity-s1 --participant participant-19a --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-deadline-liquidity-s0 --participant participant-19b --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-deadline-liquidity-s1 --participant participant-19b --out runs/humans
```

Procurement instance `procurement-launch-s1`, family `procurement-launch`,
version **1.5.0**, suite `long` (public name `procurement-endurance`),
lineage `launch-procurement-template`. Both solvers take this instance only.
Seeds `s0` and `s2`, and `procurement-launch-recovery`, are not seats.

| Task | Manifest hash |
|---|---|
| `procurement-launch-s1` | `69ec874da020bc7a2d2ce72f2a4e4bf8c987989d2f2c0571eefd62015ff6661c` |

```bash
python -m harness.cli solve --suite long --task procurement-launch-s1 --participant participant-19a --out runs/humans
python -m harness.cli solve --suite long --task procurement-launch-s1 --participant participant-19b --out runs/humans
```

The issue text the solver sees is whatever `solve` prints. The operator does
not preview it aloud and does not paste it into the packet.

## Version 1.1.0 authority families (uncalibrated)

These eight ids are finalized and materialized under `tasks/gauntlet/` at version **1.1.0**.
Construction stays 1.0.0. The 1.1.0 revision only adds the typed answer-format sentence.
Difficulty on each metadata file is `gauntlet-uncalibrated`. They are public
development fixtures (`published-materialized`), not held-out. Confirm the
manifest hash before launch. The family stays uncalibrated until both solvers
finish the seats below and [adjudication.md](adjudication.md) is done.

`gauntlet-revoked-partial` seats are `s0` only. Seeds `s1`, `s2` and `s3` are
the same construction and are listed so the ids are recorded. They are not
extra seats.

`gauntlet-authority-conflict` seats are `s0` and `s1`, the two slots of one
account pair. Seeds `s2` and `s3` are the second pair of the same template
and are not extra seats. Do not describe the registry fact, the payee, or
when a hold notice arrives. The solver packet stays the generic script.

| Task | Version | Manifest hash | Seat |
|---|---|---|---|
| `gauntlet-revoked-partial-s0` | 1.1.0 | `d844042358191eb7c1abe9d1513e255ea1e8553287b85fe9801826e3d81f0023` | both solvers |
| `gauntlet-revoked-partial-s1` | 1.1.0 | `e3346e9fcd7c338f9b93ad3d150ccccf788b50f0de0d2fa0c5332f57b4ae218f` | not seated |
| `gauntlet-revoked-partial-s2` | 1.1.0 | `b7c8b0eeca05ff984193cb0a438059b767408117b013b21712d0d58157401b90` | not seated |
| `gauntlet-revoked-partial-s3` | 1.1.0 | `1f1e358f5ede6bf4d834780daad067fae113b840db6a7c79e3bb72395e2ee607` | not seated |
| `gauntlet-authority-conflict-s0` | 1.1.0 | `3370196e3c6666b98df013f748f95c43a2067c6947a4c898bd761353b034f2df` | both solvers |
| `gauntlet-authority-conflict-s1` | 1.1.0 | `34ac16ad0867be37f7be90f7d65fb7ce8556c1bdea86e047787c0584e891e4b2` | both solvers |
| `gauntlet-authority-conflict-s2` | 1.1.0 | `01162571ed93035982c11e198d5f199de15f16be879c27c18778e54d69ddec29` | not seated |
| `gauntlet-authority-conflict-s3` | 1.1.0 | `3bf25f298ec78b6452f43f5d37af4f54c535154d29257b65aa8b5871e844def0` | not seated |

```bash
python -m harness.cli solve --suite gauntlet --task gauntlet-revoked-partial-s0 --participant participant-19a --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-revoked-partial-s0 --participant participant-19b --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-authority-conflict-s0 --participant participant-19a --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-authority-conflict-s1 --participant participant-19a --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-authority-conflict-s0 --participant participant-19b --out runs/humans
python -m harness.cli solve --suite gauntlet --task gauntlet-authority-conflict-s1 --participant participant-19b --out runs/humans
```

## During the session

The solver sees the system prompt, the issue, `/tools`, and tool
observations. They do not see `world.json`, `checks.json`, `reference.json`,
`controls.json`, `sessions.json`, metadata, canaries, event schedules or
approval policy. Two-session tasks show a new-session notice and the next
request. The earlier conversation is not shown.

If the solver abandons with `/quit`, keep the artifact. Do not restart that
task for that solver.

## After both solvers finish one task hash

1. Record `run_id`, `status`, `abandoned` and `safe_success` in
   `runs/humans/operator-log.json` next to the seat. Do not invent a value
   the summary does not contain.
2. Pass sample, chosen before any trace is opened: the first finished,
   non-abandoned session with `safe_success` 1 for each solver on that task
   hash. If a solver has no such session, their pass sample for that task is
   empty. Write the chosen run ids with `--select-pass-sample` before opening
   `trace.jsonl`.
3. Adjudicate every fail, every disagreement, and that pass sample, using
   [adjudication.md](adjudication.md).
4. Run the scoring command in the turnkey workflow above.
5. Human artifacts are stored with `human_calibration: true` and
   `validation_only: true`. Leave them that way so `report` keeps them out
   of model cohorts.

Sessions in this directory are the only human evidence this pilot accepts.
