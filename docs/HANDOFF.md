# Handing a run to another operator

Give the next operator enough information to resume without guessing which
attempts ran or how much money is left.

| Send | Include |
|---|---|
| Checkout | Commit, harness source hash, local changes and Python version |
| Workload | Selection and task hashes, plan or manifest, repeats, API or browser |
| Provider | Requested and served model IDs, limits, prices and credential **variable names only** |
| Authorization | Approved plan, budget, spent and unverified amounts, who can approve a new run |
| Progress | Last checkpoint, run and recording directories, interruptions and missing attempts |

Keep credentials out of the handoff. Share private records only with the
operator authorized to read them.

## Taking over

1. Check the revision and run `python -m harness.cli readiness`. For browser
   work use `--surface browser` as the unprivileged Linux runner. An API
   check doesn't test the [browser sandbox](ISOLATION.md).
2. Match the plan and output directory to the checkpoint. Follow the
   [runbook](RUNBOOK.md) for the original command with `--resume`. Don't
   recreate the ledger or start a fresh run to fill gaps.
3. If the source, budget or plan changed, stop and resolve the mismatch.
   Treat a newly approved run as a separate experiment.
4. Review [what to report](RESULTS_POLICY.md) before sending results.

For a new host, see [deployment](DEPLOYMENT.md). The [issue 4 handoff](history/HANDOFF-issue-4.md)
describes an older checkout.
