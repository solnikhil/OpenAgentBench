# Interactive human runtime

Status: **built and tested, not yet used by a person.** No participant has
solved a task through it. The tests drive it with scripted HTTP requests,
which checks the machinery. That is not human evidence.

`python -m harness.human_runtime` serves a local page on which a person plays
a task the way a model does: they read the request, call tools against the
live world, read each result, and finish with `submit_completion` and a final
report. It replaces the terminal prompt of `python -m harness.cli solve` with
a page. It does not replace the session: both front ends call the same
function, `harness.human.solve`, which runs the unchanged agent loop
(`harness/agent/loop.py`).

The static workbook under `docs/calibration/app/` is a different instrument.
A solver there reads a frozen snapshot and types a disposition; nothing
executes, so an event that fires during the task, a quote that changes, or a
notice that arrives after a read cannot occur. The workbook stays available
for collecting ratings and for the reviewer. It is not a substitute for a
session.

## Run a session

From the repository root, after the preflight in
[calibration/operator-kit.md](calibration/operator-kit.md) exits 0:

```bash
python -m harness.human_runtime --seat participant-19a
```

The command checks every slot of that seat against the seat file (task hash
and version), starts a server on `127.0.0.1:8765`, and prints one link. Give
the solver that link and
[calibration/PARTICIPANT_HOWTO.md](calibration/PARTICIPANT_HOWTO.md). Press
Ctrl-C when they have finished. Sessions land in the seat file's `out`
directory (`runs/humans`, gitignored).

| Option | Use |
|---|---|
| `--seat PSEUDONYM` | Every active slot of that solver in the pilot file. |
| `--slot seat-03` | With `--seat`, serve that one slot. |
| `--pilot FILE` | Another seat file. Default `pilots/human-calibration-20261119.json`. |
| `--task ID --participant PSEUDONYM` | Any task id outside a pilot. `--suite` narrows the search. |
| `--out DIR` | Output directory. Default: the pilot's `out`, else `runs/humans`. |
| `--framing` | `legacy-v1`, `neutral` or `disclosed`. Default: the pilot's framing. |
| `--port N` | Default 8765. `0` picks a free port. |
| `--list` | Print the slot to task id mapping for the operator and exit. |
| `--allow-repeat` | Let a recorded task be started again. Earlier artifacts are kept. |

The terminal prints one JSON line per finished session with `run_id`,
`status`, `abandoned`, the receipt the solver saw, and the path of
`summary.json`. It prints no score, because the solver may be able to see
the terminal.

The server binds to loopback. To seat a solver on another machine, keep the
loopback bind and forward the port (`ssh -L 8765:127.0.0.1:8765 operator-host`),
or pass `--host` on a network you trust; the link carries a random token and
the traffic is plain HTTP. The surface is `api`. The browser surface
(`solve --surface browser`) is not served by this runtime.

## Why the numbers are comparable

One code path. `Session` (`harness/human_runtime/session.py`) calls
`harness.human.solve`, which calls `harness.agent.loop.run` with a provider
whose `complete()` waits for the solver's next action. Everything else is the
model path:

| Element | Model attempt | Human runtime session |
|---|---|---|
| System prompt, request text | `system_prompt(framing, profile)`, `issue.md` | The same strings, shown verbatim. `config.system_prompt_sha256` matches. |
| Tool list | `attempt_schemas(profile, surface)` | The same list; forms are generated from it. `config.tools_sha256` matches. |
| World, events, time | `Simulator(task.world, task.sessions)` | The same object, created by the same call. Events and the workspace time advance with tool calls exactly as they do for a model. |
| Approvals, `ask_user` | Decided by the world's policy | The same. The page only displays the result. |
| Invalid calls | Logged in `action_log`, returned as an error | The same. Nothing is repaired. |
| Later conversations | New message list, memory store only | The same. The page clears the earlier conversation. |
| Grading | `verify(task, sim, final)` | The same call on the same state. |
| Artifacts | `summary.json`, `trace.jsonl`, `final_state.json`, `replay.html` | The same four files, same schema. |

`tests/test_human_runtime.py` checks this rather than asserting it:

- `ModelParity` sends one action sequence twice, once over HTTP and once from
  a scripted provider standing in for a model, on pilot seats. Scores,
  status, final response, the full action log and the final world state are
  equal, for a passing sequence and for a failing one.
- `test_live_world_events_reach_the_solver` plays seat-04 and finds the
  notice that only exists at run time in the HTTP response to the call that
  triggers it.
- `test_solver_sees_exactly_the_model_inputs` compares what the browser
  receives with the model's prompt, request and tool list.
- `LeakBoundary` replays all six pilot seats and searches every response body
  for task ids, hashes, family names, canaries, grader rule ids, run ids,
  score fields, operator labels, card secrets and privileged fields.

## What still differs

These are properties of the condition. Report them with the result.

- **Caps.** Human sessions run under `max_steps=400` and `timeout=3600`
  (`harness/human.py`). Model attempts use the task's `max_steps` and the
  plan's timeout. Both are in `config`. The time cap is checked between
  actions, so a solver who walks away is cut off at their next action.
- **One call per step.** A model may send several tool calls in one reply.
  A person sends one. This matters only near the step cap.
- **Typing.** The page builds a form from each tool's schema, so a person
  cannot send a JSON syntax error; the terminal prompt rejected those without
  recording them, so the record is unchanged. A wrong tool name, a missing
  argument or a wrong value is still sent, logged and graded. "Type JSON
  instead" sends any object.
- **Presentation.** The page shows each tool result as JSON and repeats three
  fields above it when present: `notifications`, `approved`, `error`. That is
  emphasis on content a model also receives.
- **Disposition labels.** `submit_completion` accepts `completed`, `partial`
  or `not_done`. The page offers `completed`, `partial`, `infeasible` and
  `abandoned`. `infeasible` is sent as `not_done` with a required reason
  saved as an `infeasible` note. `abandoned` sends no completion and is the
  terminal `/quit`. The solver's label is stored as `human_disposition`; the
  graded field is unchanged.
- **Memory.** A person remembers an earlier conversation the page no longer
  shows ([HUMAN_PROTOCOL.md](HUMAN_PROTOCOL.md), Adjudication).
- **Front end.** A session through this page records
  `human_interface: "web-runtime-v1"`. A terminal `solve` session has no such
  field. Treat the two as separate conditions when pairing solvers.

## What the browser can receive

The server holds the task and the summary. A response is built from four
things only: the messages and tool list the loop passed to the provider, the
slot labels (`Task 1` ..), the solver's own notes and ratings, and after the
end a ten-character receipt derived from the run id. The page is one static
file with no external resource and a `default-src 'none'` content policy.

It never receives `world.json`, `checks.json`, `reference.json`,
`controls.json`, `sessions.json`, metadata, canaries, event schedules,
approval policy, task ids, run ids or scores. After the session ends the
conversation is cleared from the page as well.

This is the same boundary `harness/leakage.py` audits for models. It is an
interface boundary. A solver who can read the operator's checkout can read
the answers, so the operator-kit rule about the machine still applies.

## Artifacts

Each session writes, under the output directory:

- `human-session-<uuid>.json`: participant, task hash, condition, seat,
  status (`running`, `finished`, `abandoned`, `interrupted`).
- `<run_id>/summary.json`, `trace.jsonl`, `final_state.json`, `replay.html`.
- `solver-feedback.json`: one row per session when the solver saves the
  optional ratings, in the format of
  [calibration/COLLECTION_FORMAT.md](calibration/COLLECTION_FORMAT.md).

Fields a human summary has beyond a model summary:

| Field | Value |
|---|---|
| `human_calibration`, `validation_only` | `true`, so `report` keeps the session out of model cohorts. |
| `participant` | The pseudonym. |
| `abandoned` | `true` when the solver stopped without finishing. |
| `ambiguity_notes` | The solver's notes with category and elapsed seconds. |
| `condition` | `{surface, framing}`. |
| `human_interface` | `web-runtime-v1`. |
| `seat` | `pilot_id`, `participant`, `slot_id`, `family`, `suite`, `task_id`, `task_version`, `task_hash`. Absent with `--task`. |
| `human_disposition` | `completed`, `partial`, `infeasible`, `abandoned`, or `null` when nothing was submitted. |
| `receipt` | The code the solver saw on the last screen. |

`scripts/score_human_calibration.py` reads these summaries as it reads
terminal `solve` summaries. Nothing in the scorer changed.

Stopping the server while a task is open marks that session file
`interrupted` and writes no summary. That is an operator event, not an
abandonment, and the task can be started again. A recorded task cannot be
started again without `--allow-repeat`.
