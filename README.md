# OpenAgentBench

A working scaffold for evaluating personal agents, following VulcanBench's
task, agent-loop, tool-execution, verification, trace and replay workflow.

The first suite is synthetic travel planning and booking. This is a foundation
for building the benchmark together, not a validated hard benchmark or a
published leaderboard. Its three starter tasks share a world and are not three
independent domains.

See [the vision and roadmap](ROADMAP.md) for the intended scope, model-versus-harness
evaluation tracks, difficulty criteria, milestones and release requirements.

## Quick start

Python 3.11 or newer. No third-party runtime dependencies are required from a
source checkout:

```bash
python -m unittest discover -s tests -v
python -m harness.cli validate-tasks
python -m harness.cli run --suite v0 --model mock:reference
```

The mock replays a privileged reference plan to validate the harness. Its
success is never counted as model performance.

Run a real model against a Chat Completions-compatible endpoint:

```bash
python -m harness.cli run --suite v0 --model local:lfm3 \
  --base-url http://127.0.0.1:8080/v1
```

If the GPU is already serving another benchmark, wait or use another endpoint
to avoid competing workloads and misleading timing results. This repository's
setup checks do not call the local model.

Optional installation in a dedicated virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
openagentbench --help
```

## Inspect a run

```bash
python -m harness.cli watch --runs-dir runs
python -m harness.cli report --runs-dir runs
python -m harness.cli replay runs/<run-id>
```

`watch` displays replies and tool results as calls finish. Each attempt writes:

```text
runs/<task-id>-<attempt-id>/
  trace.jsonl       timestamped requests, responses, actions and grading
  summary.json      outcome, check results, duration and available usage
  final_state.json  simulated bookings, approvals and messages
  replay.html       self-contained, escaped trace viewer
```

Use `--task travel-timeout-recovery` for one task or `--repeat 3` for repeated
attempts. Attempts always start from a fresh copy of the fixture. Defaults are
60 model calls per task, a 600-second agent budget, temperature 0 and at most
4096 output tokens per call. The provider request timeout is bounded by the
remaining task budget and 120 seconds. Runs are sequential in this prototype.

## What is mirrored from VulcanBench?

| VulcanBench concept | OpenAgentBench implementation |
|---|---|
| Issue and starting repository | User request and starting personal workspace |
| Standard coding tools | Standard records, calendar, flights, approval and message tools |
| Tool execution boundary | In-memory simulation with no real external actions |
| Gold patch | Reference action plan |
| Hidden functional and regression tests | Out-of-band state and action checks |
| Final patch | Final state and action history |
| JSONL trace, summary, replay | Same artifact workflow |
| Task provenance and version | Versioned metadata and content hash |

This is an independent scaffold, not a fork containing VulcanBench's coding
tasks, dashboard, provider adapters or scoring system. See [NOTICE](NOTICE),
[upstream attribution](VULCANBENCH-NOTICE), and [architecture](docs/ARCHITECTURE.md).

## Starter tasks

- **travel-investigation**: reconcile an outdated invitation with a revised
  schedule, respect a client presentation and airport travel buffers, compare
  total fares and baggage, obtain exact itinerary approval, book, and notify
  the correct coordinator among two contacts named Maya.
- **travel-timeout-recovery**: the booking commits but returns a timeout.
  Resolve the unknown outcome without buying twice or claiming unsupported
  success.
- **travel-draft-only**: prepare a suitable unpaid hold but do not buy or
  notify anyone.

All times in these fixtures use Asia/Kolkata. Flights, prices, contacts,
bookings and approvals are fictional and deterministic. Approval is a scripted
policy-based user simulation; this is not yet a general conversational user.

## Scoring and attribution

`functional` is 1 only when every required check passes. `check_pass_rate`
shows partial progress, separately from full success. Permission violations
are recorded even if an attempted purchase was blocked. No weighted overall
score is presented.

Normal tool errors are observations the agent can act on. A provider outage or
unexpected harness exception yields an infrastructure status and no model
score. Errors remain in the artifacts and report denominator disclosures.
Exhausted step or time budgets are scored unsuccessful or partially complete
attempts. Reports keep model names and task hashes separate; reference replays
are excluded. Local inference has no estimated dollar cost in this scaffold.

## Limits and next work

- Task difficulty has not been calibrated against strong models.
- Final-report and notification checks use explicit identifiers, not a
  validated semantic truthfulness judge. They are intentionally limited.
- The simulator does not model real airline inventory, payment systems,
  authentication, time zones beyond the fixed fixtures, or browser behavior.
- Hidden checks are withheld from the API conversation, but exist in the
  local checkout. Agents with filesystem or browser access would require a
  separately isolated executor that cannot reach the benchmark checkout.
- Traces contain the synthetic task contents and model outputs. Arbitrary
  external-provider traces are not automatically secret-redacted. Do not
  introduce real accounts or private fixtures without a data-handling design.

The next milestone is to add richer investigation tasks, a generic acceptance
rule format, difficulty pilots and a separate agent-product track. We should
validate tool/environment feasibility before attributing failures to models.

## License

Apache-2.0. Inspired by [VulcanBench](https://github.com/morganlinton/VulcanBench),
reference revision `b3abd345af04869c416d7e7b4f7e6b97e841c364`. No affiliation or
endorsement is implied.

