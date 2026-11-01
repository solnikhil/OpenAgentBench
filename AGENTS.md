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
`python -m harness.cli validate-tasks --suite v0` and `--suite v1` after
changing execution or grading. Regenerate a suite manifest with
`--write-manifest` only after an intentional, version-bumped task change.

