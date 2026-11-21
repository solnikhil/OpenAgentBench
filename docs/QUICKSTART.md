# Quickstart

Use a source checkout, Python 3.11+, and the repository root as working directory.
Task fixtures are source assets; the installed Python package alone is not a
standalone distribution of the benchmark tasks.

```bash
python -m pip install -e .
python -m harness.cli suites
python -m harness.cli selection
python -m harness.cli validate-tasks --suite dynamic-workspaces
python -m harness.cli verify-generated --suite dynamic-workspaces
```

Current fixtures use USD and US home locations and time zones. Older pilot
scores belong to their original manifests; see [US localization](US_LOCALIZATION.md).

To verify schemas, generated suites, reference execution, and offline deterministic replay in one command:

```bash
python -m harness.cli reproduce --selection selections/challenge.json --output-dir runs/reproduce-demo
```

To inspect a single recovery trace without a provider:

```bash
python -m harness.cli run --suite dynamic-workspaces --task dynamic-restart-recovery-s1 --model mock:reference --record runs/dynamic-demo
python -m harness.cli rerun --recording runs/dynamic-demo/dynamic-restart-recovery-s1-r0.recording.json
```

Use a fresh output directory for a new experiment. Scripted references establish
feasibility; they are not model results.

For a model pilot, resolve a [track](TRACKS.md), create separate pilot specs for
the returned suite/profile groups, and fill in model, endpoint, limits, prices
and spending cap. Follow [RUNBOOK.md](RUNBOOK.md) for `plan-eval`, authorization
and `run-plan`. Put credentials only in environment variables. Keep the plan,
authorization, failed attempts, traces and final report together in ignored
`runs/`. Review [RESULTS_POLICY.md](RESULTS_POLICY.md) before publishing.
