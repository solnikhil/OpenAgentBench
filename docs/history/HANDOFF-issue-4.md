# Operator handoff for issue 4

Validated revision: the head of `feat/issue-4-pilot-readiness-connected-world`
(see the PR for the exact commit and its CI run). Baseline it builds on:
`598b28df69666d61984a74be7b3b4a718ba15d20`.

## Install and preflight

Local or CI:

```bash
python -m unittest discover -s tests -v
python -m harness.cli readiness                       # API track, offline
python -m harness.cli readiness --surface browser     # browser track, as a non-root account
```

VPS: `sudo deploy/install.sh <commit>` then
`sudo -u oab /opt/openagentbench/current/deploy/preflight.sh` ([DEPLOYMENT.md](../DEPLOYMENT.md)).

Save readiness output with `--out runs/readiness.json` and inspect individual
checks, including warnings and skipped checks. A passing API readiness report
does not establish browser containment. Neither surface's offline checks
establish human feasibility, remote endpoint compatibility or model difficulty;
retain that evidence separately for the exact suite and condition evaluated.

## Supported model contract

One protocol, `openai-chat-completions/1`, with a capability declaration per
model ([PROVIDERS.md](../PROVIDERS.md)). Budgeted execution is refused before
any request when a declaration is missing or an accounting assumption is
unknown.

## What the operator must supply (nothing else needs engineering)

1. Model ids and endpoints (strong, cheaper, weaker) and each model's
   capability declaration, checked against the provider's documentation.
2. Current prices per million input/output (and cached input) tokens, with
   price-sheet version, source and date.
3. Credentials in environment variables named by the plan (on the VPS:
   `/etc/openagentbench/credentials.env`).
4. A written authorization naming the `plan_sha256` and a spending limit.
5. Human participants (at least two per family) and a reviewer.

## First run

```bash
cp pilots/shakedown-template.json my-shakedown.json   # fill every placeholder
python -m harness.cli plan-eval --spec my-shakedown.json --out runs/shakedown-plan.json
python -m harness.cli readiness --plan runs/shakedown-plan.json
# write auth.json from pilots/authorization-template.json with the printed plan_sha256
python -m harness.cli run-plan --plan runs/shakedown-plan.json --authorization auth.json \
  --output-dir runs/shakedown --record runs/shakedown-recordings
python -m harness.cli report --runs-dir runs/shakedown --pricing my-pricing.json
python -m harness.cli review-failures --runs-dir runs/shakedown --out runs/shakedown-review.json
```

## Recovery

Same `run-plan` command plus `--resume`. Never edit `budget.json`,
`batch.json` or `plan-state.json`; never raise the authorization to finish.
A concurrent invocation refuses. See [RUNBOOK.md](../RUNBOOK.md#5-execute-the-approved-plan).

## Artifact locations

| What | Where |
|---|---|
| Plan checkpoint | `<output>/plan-<sha12>/plan-state.json` |
| Batch plan and statuses | `<output>/<batch-id>/batch.json` |
| Budget ledger | `<output>/<batch-id>/budget.json` |
| Per attempt | `<output>/<batch-id>/<run-id>/{summary.json,trace.jsonl,final_state.json,replay.html}` |
| Recordings | `<record-dir>/<model>/<task>-r<k>.recording.json` |
| Readiness | `--out` file (JSON) |

## Known limitations

- Current status is kept in [STATUS.md](../STATUS.md): 19 frozen suites with 211
  task instances. Earlier model pilots exist but apply to earlier task hashes
  and have not been rerun against the 0.3.0 US manifests. No human calibration
  is recorded, so difficulty, saturation, framing effects and model reliability
  remain unknown until the experiments below run.
- Suite v3 has 9 scenarios in 7 lineages; intervals over it are very wide.
- Prose is not semantically verified; privacy and draft checks are lexical.
- The browser is a text/DOM browser without JavaScript or screenshots.
- Containment is tested with bubblewrap, not proven escape-proof; root runners
  cannot enforce the process limit and are refused for the browser track.
- The Oracle VPS deployment is not verified (no access in this work).
- The checkout holds every answer; there is no private held-out service.

## Experimental work still pending (not coding)

Recruit human solvers and adjudicate ambiguity; run the authorized 45-attempt
shakedown; review every failure and sampled passes; repair real defects with
versioned invalidation and reruns; then the expanded pilot (600 attempts on
v2) and the separately costed v3 API, browser and framing conditions.
