# Human calibration packets, 19 November 2026

These pages prepare a pilot. They are not results. No participant has been
recruited, and no `solve` session has been recorded. The templates under
`templates/` are empty on purpose. Do not commit filled ratings.

| File | Who may see it |
|---|---|
| [operator-kit.md](operator-kit.md) | The operator and the adjudicator only |
| [adjudication.md](adjudication.md) | The adjudicator only, after both solvers finish the task |
| [COLLECTION_FORMAT.md](COLLECTION_FORMAT.md) | The operator and the adjudicator only |
| [solver-packet-a.md](solver-packet-a.md) | Solver A only |
| [solver-packet-b.md](solver-packet-b.md) | Solver B only |
| [templates/operator-log.template.json](templates/operator-log.template.json) | The operator, copied into `runs/humans/` before a session |
| [templates/manual-labels.template.json](templates/manual-labels.template.json) | The adjudicator, copied into `runs/humans/` before a label |
| [templates/pass-sample-review.template.json](templates/pass-sample-review.template.json) | The adjudicator, copied into `runs/humans/` before pass review |
| [templates/solver-feedback.template.json](templates/solver-feedback.template.json) | The operator, optional, copied into `runs/humans/` |
| [PARTICIPANT_HOWTO.md](PARTICIPANT_HOWTO.md) | Solvers (`participant-19a`, `participant-19b`) and the adjudicator (`reviewer-19`). Safe to hand out. |
| The link `python -m harness.human_runtime --seat <pseudonym>` prints | That one solver. The live session page ([../HUMAN_RUNTIME.md](../HUMAN_RUNTIME.md)). |
| [app/index.html](app/index.html) | The same three seats, after `build_calibration_app.py --verify` exits 0. Built workbook. Do not edit by hand. |
| [ai-panel/README.md](ai-panel/README.md) | Operator and adjudicator only. AI-solver comparison panel (NOT human calibration data; never shown to human solvers and refused by default human scoring). |

The two solver packets differ by the packet letter. The instructions inside
them are the same. On the live page, hand a solver the printed link and
[PARTICIPANT_HOWTO.md](PARTICIPANT_HOWTO.md). On the CLI path, hand a solver
that one packet file. On the workbook path, hand
[PARTICIPANT_HOWTO.md](PARTICIPANT_HOWTO.md) and
[app/index.html](app/index.html), or send a hosted link to the page. Do not
hand them this directory, the operator kit, the seat file, or the checkout.

Seats are in
[../../pilots/human-calibration-20261119.json](../../pilots/human-calibration-20261119.json).
The publication rules those seats serve are in
[../STUDY_CHARTER.md](../STUDY_CHARTER.md). The session rules are in
[../HUMAN_PROTOCOL.md](../HUMAN_PROTOCOL.md).

## Commands

From the repository root. None of these commands calls a model.

Run one solver's seat on the live page. The solver acts in the same world,
through the same loop and grader, as a model attempt:

```bash
python -m harness.human_runtime --seat participant-19a
```

Preflight the seat file, manifests, metadata versions, and packet leaks:

```bash
python scripts/score_human_calibration.py --preflight --pilot pilots/human-calibration-20261119.json
```

Freeze the pass sample from `summary.json` only. This does not open traces:

```bash
python scripts/score_human_calibration.py --select-pass-sample --pilot pilots/human-calibration-20261119.json --runs-dir runs/humans --out-json runs/humans/pass-sample.json
```

Score coverage, agreement, and adjudication. Pass `--labels`,
`--pass-reviews`, and `--feedback` only after those files exist under
`runs/humans/`. An empty runs directory reports `not_started`.

```bash
python scripts/score_human_calibration.py --pilot pilots/human-calibration-20261119.json --runs-dir runs/humans --labels runs/humans/manual-labels.json --pass-reviews runs/humans/pass-sample-review.json --feedback runs/humans/solver-feedback.json --out-json runs/humans/calibration-report.json --out-md runs/humans/calibration-report.md
```

Field-by-field rules for the JSON files are in
[COLLECTION_FORMAT.md](COLLECTION_FORMAT.md). The seat-by-seat order is in
[operator-kit.md](operator-kit.md).

## Static calibration web app

The workbook is one generated file, [app/index.html](app/index.html).
Solvers and the adjudicator open that file, or a hosted copy of it. The
page they follow is [PARTICIPANT_HOWTO.md](PARTICIPANT_HOWTO.md).

Rebuild the page from the pilot and the packets. This command does not
call a model:

```bash
python scripts/build_calibration_app.py
```

Check that the built page is fresh and that the solver-visible text has
no packet leak:

```bash
python scripts/build_calibration_app.py --verify
```

Share the page only after `--verify` exits 0. Either:

- Send `docs/calibration/app/index.html` and
  `docs/calibration/PARTICIPANT_HOWTO.md`. The participant double-clicks
  the HTML file and works offline.
- Host the `docs/` tree on GitHub Pages. The page is
  `calibration/app/index.html` on that site. Send one link per seat:
  `?seat=participant-19a`, `?seat=participant-19b`, or
  `?seat=reviewer-19`.

Exported JSON matches [COLLECTION_FORMAT.md](COLLECTION_FORMAT.md) and is
input to `scripts/score_human_calibration.py`. A solver returns one file.
The adjudicator returns `manual-labels.json`, `pass-sample-review.json`,
and a merged `solver-feedback.json`. Pass those to `--labels`,
`--pass-reviews`, and `--feedback` in the score command above.

The page labels the five tasks `seat-01` through `seat-05`, so the copy a
participant keeps does not carry pilot `task_id`s. Map those opaque ids
back on the operator machine:

```bash
python scripts/build_calibration_app.py --resolve-export path/to/export.json --pilot pilots/human-calibration-20261119.json --out path/to/resolved.json
```

Leave the resolved file where only the operator can read it. The page
itself does not grade a session.
