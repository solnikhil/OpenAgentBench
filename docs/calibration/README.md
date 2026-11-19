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

The two solver packets differ by the packet letter. The instructions inside
them are the same. Hand a solver that one file. Do not hand them this
directory, the operator kit, the seat file, or the checkout.

Seats are in
[../../pilots/human-calibration-20261119.json](../../pilots/human-calibration-20261119.json).
The publication rules those seats serve are in
[../STUDY_CHARTER.md](../STUDY_CHARTER.md). The session rules are in
[../HUMAN_PROTOCOL.md](../HUMAN_PROTOCOL.md).

## Commands

From the repository root. None of these commands calls a model.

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
