# Architecture

```text
CLI -> load task -> reset simulator -> agent/tool loop
                                       |
                                       v
                                  append-only trace
                                       |
                                       v
                 verifier <- final state + action history + report
                     |
                     v
              summary + state + HTML replay -> report
```

## Layout

```text
harness/
  cli.py                run, validate-tasks, watch, report, replay
  tasks.py              fixture loader and content hashes
  agent/
    loop.py             shared tool-calling loop
    protocol.py         public tool schemas and argument validation
    providers.py        local API and validation-only reference adapters
  sandbox/
    simulator.py        synthetic state, permissions and fault execution
  evaluator/
    verify.py           out-of-band acceptance checks
  tracer/
    collector.py        trace, summary and replay artifacts
tasks/v0/<task>/
  metadata.json         identity, version, source and budgets
  issue.md              only task text sent to the model
  world.json            simulator fixture and private user policy
  checks.json           hidden acceptance conditions
  reference.json        validation-only successful action plan
tests/                   boundary, grading and execution tests
```

## Boundaries

The model provider receives the user issue, shared system prompt, public tool
schemas, its own replies and tool observations. It receives no fixture paths,
grading conditions, expected flight IDs or reference actions. Simulator methods
expose only the public fields needed by each tool.

The simulated executor does not run model-written code and exposes no shell,
filesystem or real network tools. It therefore does not need Docker for this
version. That is a deliberate adaptation from VulcanBench's execution model,
not a claim that an in-memory simulator can sandbox arbitrary agent code.

## Feasibility gate

For each task, `validate-tasks` runs the reference plan through the same tool
executor the model uses. The initial state must fail, and the reference state
must pass. Reference plans are privileged validation data. This establishes
that the environment and grader support the task, not that a model can solve
it, that the task is difficult, or that the grader is exhaustive.

Fixtures are reset per attempt and serialized into the task hash. A future
published suite should freeze a manifest of hashes and record provider,
runtime, sampling, tool schema, concurrency and hardware configuration with
each result. The initial scaffold records task hashes and Git revision, but
does not yet enforce a frozen suite manifest or capture a full runtime lock.

