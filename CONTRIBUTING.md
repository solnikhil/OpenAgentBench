# Contributing

Start with the [offline example](docs/QUICKSTART.md). In your pull request,
explain what went wrong, what changed, how you checked it and whether old
results are still comparable.

## Adding or changing a task

Start with a decision the agent has to make. What can it read before it acts?
How could someone take a different route and still get the right answer?

1. Change the generator under `harness/generation/`, not the files in `tasks/`.
   Bump the family version. Include a reference solution, a valid alternative
   and a wrong action that fails for the reason you expect.
2. Generate into an empty directory. Review the new task hashes and freeze
   the manifest only after confirming the changes. Preserve the old versions
   for anyone reproducing an earlier run.
3. Check every selection that uses the suite. Update its manifest pin, task
   hashes and version. A change to one task can affect a whole suite's pin.

See [how grading works](docs/GRADING.md#admission-controls) for the checks
and [project conventions](AGENTS.md) for the commands.

## Changing the harness

Keep grading and hidden fixture schedules out of model context. All model
services are synthetic; new real-world tools require isolation and a documented
permissions policy. Preserve failed attempts and distinguish model errors from
provider/harness failures.

For execution or grading changes, run the checks in [AGENTS.md](AGENTS.md).
Include [Sovereign](docs/SOVEREIGN.md) when checking the shipped suites.
For file format changes, run `python -m harness.cli schemas --write` and
commit the updated schemas.

For selection-only changes, bump the selection version and review which
branches it covers. Run these checks for each changed track:

```bash
python -m harness.cli selection --file selections/trust.json
python -m unittest tests.test_selections -v
```

## Before you submit

Never include credentials in code, examples, commits or artifacts. Paid model
runs need explicit written authorization and a bounded budget. Contributor
validation should use offline fixtures and mocks unless a run is authorized.

Explain provenance for imported code or task content and update applicable
license notices. Avoid adding dependencies without a concrete need and review.
