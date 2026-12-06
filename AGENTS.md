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
`python -m harness.cli validate-tasks --suite <suite>` and
`python -m harness.cli verify-generated --suite <suite>` for each of `v6`, `v7`,
`v8`, `mesa`, `gauntlet`, `crucible` and `abyss`, `python -m harness.cli schemas`
and `validate-browser --suite v6 --direct` after changing execution or grading.
After changing a file format, run `schemas --write` and commit the regenerated
schemas. Regenerate a suite manifest with `--write-manifest` only after an
intentional, version-bumped task change.
Every suite is generated: change a generator (and bump its family version), then
regenerate into an empty directory, for example `generate --catalog mesa --seeds
0..2 --suite-name mesa --out tasks/mesa`; never hand-edit generated files. After
a task change, re-pin `selections/challenge.json` or `selections/specialist.json`
with a selection version bump.
The opt-in `crucible` and `abyss` suites (docs/TIERED.md) are generated with
`generate --catalog crucible --seeds 0..3 --suite-name crucible --out
tasks/crucible` (and likewise `abyss`); after changing
`harness/generation/families_tiered.py`, run `validate-tasks` and
`verify-generated` for both and `python -m unittest tests.test_tiered -v`.

The suites `v0` to `v5`, `v9`, `v11`, `long`, `dynamic`, `authority` and
`pressure` were removed on 6 December 2026 and are in Git history only. The
hand-authored pre-US travel and safety tasks under `tests/fixtures/pre_us` are
engine test fixtures, not a suite. The `dynamic-usd-v1` tool profile
(docs/DYNAMICS.md) stays in the harness with no committed suite.

The connected world and its websites are fixture-only. Browser runs need
bubblewrap and an unprivileged runner account; never weaken the sandbox or
fall back to an unisolated browser for a scored run.

The paper draft under `paper/` takes every table, figure and number macro from
tracked files via `python paper/scripts/make_tables.py`. Its task inventory and
selections come from `paper/snapshot/` (the collection before the 6 December
2026 cut), so task and selection changes no longer move it. After changing the
held-out commitment or an audit evidence file it reads, rerun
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

