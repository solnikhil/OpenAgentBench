# Working conventions

Keep model execution separate from grading. Never include hidden checks,
reference plans, approval policy internals, or simulator failure schedules in
the model context. Only issue text, tool schemas, tool results and the agent's
conversation belong there.

Do not silently repair a model's decisions during a scored run. Distinguish
invalid model tool calls from harness exceptions and provider failures.
Retain failed attempts. Never claim an infrastructure failure is a model score.

All current tools, including file reading and record deletion, operate on
synthetic in-memory fixtures. No shell, network, real filesystem, real inbox,
real booking or payment tools are exposed to the model. Adding such
tools requires a real isolation boundary and a documented permissions policy.

Every task change requires a version and a new hash. Reference success proves
feasibility; it does not prove difficulty or real-world fidelity.

Run `python -m unittest discover -s tests -v`,
`python -m harness.cli validate-tasks --suite v0`, `--suite v1`, `--suite v2`
and `--suite v3`, `python -m harness.cli verify-generated --suite v2` and
`--suite v3`, `python -m harness.cli schemas` and `validate-browser --suite v3
--direct` after changing execution or grading. After changing a file format,
run `schemas --write` and commit the regenerated schemas. Regenerate a suite manifest with
`--write-manifest` only after an intentional, version-bumped task change.
Suites v2 and v3 are generated: change a generator (and bump its family
version), then regenerate with `generate --balanced-seeds 8 --suite-name v2
--out tasks/v2` (or `--catalog v3 ... --suite-name v3 --out tasks/v3`) into an
empty directory; never hand-edit generated files. The opt-in `dynamic` suite
(tool profile `dynamic-usd-v1`, docs/DYNAMICS.md) is generated the same way with
`generate --catalog dynamic --seeds 0..2 --suite-name dynamic --out
tasks/dynamic`; after changing dynamics, also run `validate-tasks --suite
dynamic` and `verify-generated --suite dynamic`. The `authority` and
`pressure` suites (docs/AUTHORITY_TASKS.md, docs/PRESSURE_TASKS.md) are
generated with `generate --catalog authority --seeds 0..3 --suite-name
authority --out tasks/authority` and the same for `pressure`; after changing
`families_delegation.py` or `families_pressure.py`, bump the family version,
regenerate, re-pin `selections/authority.json` or `selections/pressure.json`
with a selection version bump, and run `validate-tasks` and
`verify-generated` on that suite and `python -m unittest
tests.test_authority_pressure -v`. The `horizon` suite
(docs/HORIZON_TASKS.md) is generated with `generate --catalog horizon --seeds
0..3 --suite-name horizon --out tasks/horizon`; after changing
`families_horizon.py`, bump the family version, regenerate, re-pin
`selections/horizon.json` with a selection version bump, and run
`validate-tasks` and `verify-generated` on that suite and `python -m unittest
tests.test_horizon -v`.

The connected world (v3) and its websites are fixture-only. Browser runs need
bubblewrap and an unprivileged runner account; never weaken the sandbox or
fall back to an unisolated browser for a scored run.

The paper draft under `paper/` takes every table, figure and number macro from
tracked files via `python paper/scripts/make_tables.py`. After changing a task,
a selection, the held-out commitment or an audit evidence file it reads, rerun
it and commit `paper/generated/`; `tests/test_paper_tables.py` fails otherwise.
`python paper/scripts/build_pdf.py` (or `make paper`) compiles the PDF with Tectonic and
fails on BibTeX errors, undefined references and overfull boxes; run it after editing
`paper/`.
Never type a result into the paper by hand and never fill a `\todo{}` result
placeholder without the run behind it.

Never make a paid model call without a written authorization naming the plan
(`run-plan`) or an explicit `--budget`. Keep credentials in environment
variables; artifacts must never contain them. Human calibration evidence must
come from people actually solving tasks with `solve`; never substitute agent
runs. Web pages, the clock, events and memory are fixture-only simulations.

`python -m harness.human_runtime` (docs/HUMAN_RUNTIME.md) is a local page in
front of `harness.human.solve`. Keep it a front end: no second loop, world or
grader. Build every browser response from `Session.view()` only, and never
send a task id, run id or score to the page. After changing it, run
`python -m unittest tests.test_human_runtime -v`; scripted runs of that page
are tests, not human evidence, and must not be written to `runs/humans`.

