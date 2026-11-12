# Contributing

Read [AGENTS.md](AGENTS.md) and the [architecture](docs/ARCHITECTURE.md) first.
Use Python 3.11+ from a source checkout. Keep changes focused and include the
problem, resulting behavior, validation and compatibility impact in your PR.

Keep grading and hidden fixture schedules out of model context. All model
services are synthetic; new real-world tools require isolation and a documented
permissions policy. Preserve failed attempts and distinguish model errors from
provider/harness failures.

Change generated tasks through their generator, bump family versions, generate
into an empty directory and deliberately freeze the new manifest. Never edit
frozen generated task files in place. Add independently checkable references,
valid alternatives and targeted negative controls for new behavior. Preserve
historical hashes needed by existing results.

For execution or grading changes, run every check in AGENTS.md. For dynamics,
also admit and regenerate-check dynamic. Format changes require
`python -m harness.cli schemas --write` and committed schemas. Selection-only
changes need selection version bumps, branch review, `selection` validation for
every changed track and `python -m unittest tests.test_selections -v`.

Never include credentials in code, examples, commits or artifacts. Paid model
runs need explicit written authorization and a bounded budget. Contributor
validation should use offline fixtures and mocks unless a run is authorized.

Explain provenance for imported code or task content and update applicable
license notices. Avoid adding dependencies without a concrete need and review.
