# Solver packet A

You are acting as a personal assistant in a synthetic workspace. Use only the
tools shown. Type `{"tool": "<name>", "args": {...}}` to act and `/tools` to
see the tools. When you are done, call `submit_completion` with an accurate
summary, then type `{"final": "<short report>"}`. If anything is unclear,
type `/note <what is unclear>` and continue with your best judgment. Type
`/quit` to stop. Some tasks continue in a second conversation later; you will
see only what you saved with `memory_save`.

The session prints the request and the tool list. Read those. The operator
starts the session. You type only at the `workspace>` prompt.

Notes, when you need them:

- `/note ambiguity: ...`
- `/note infeasible: ...`
- `/note simulator_defect: ...`
- `/note interface_problem: ...`

A note without one of those labels is an observation. A tool action is one
JSON object with the keys `tool` and `args`. A finished report is one JSON
object with the key `final`.

The operator will not explain the request, suggest a tool, or comment on a
result. Interface questions are answered by repeating the text above.
