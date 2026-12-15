# What works today

As of 14 December 2026, the public checkout contains **99 tasks across nine
suites**. The [dataset card](DATASET_CARD.md) breaks them down by family.
You can [replay a task offline](QUICKSTART.md), [plan a model comparison](TRACKS.md)
or [run the human pilot](calibration/operator-kit.md).

## What the evidence supports

- **Task feasibility.** A reference run shows that one sequence of actions
  works. We don't yet have human solve records for the pilot.
- **Model results.** The [December failure review](audits/2026-12-07-parallel-run-failure-review.md)
  explains individual failures on earlier task versions. It isn't a ranking
  of models on today's collection.
- **Private evaluation.** The published commitment no longer matches the
  generators. Don't report held-out scores against it. Even after a rebuild,
  the generators are public, so new seeds test variations of known problems.

## Why older counts differ

The [paper](../paper/README.md) uses a snapshot of 151 tasks. The collection
later grew to 211. On 6 December, maintainers removed 12 suites, leaving 58
tasks. [Sovereign](SOVEREIGN.md) added 21 and [Pivot](PIVOT.md) added 20.
A new selection such as Trust
groups existing tasks; it doesn't add any.

Check the files in your checkout with `python scripts/build_heldout.py inventory`.
For earlier decisions, see the [December notes](history/STATUS-2026-12-06.md).
For upcoming work, see the [roadmap](../ROADMAP.md).
