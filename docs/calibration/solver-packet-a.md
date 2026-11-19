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

## What you type

The prompt is `workspace>`. Each action is one line. Press Enter to send it.
The workspace reads that line and nothing after it, so the JSON has to fit
on the line. Do not paste a markdown fence. Do not split one action across
lines.

A tool action is a JSON object with exactly two keys, `tool` and `args`.
`tool` is the name from the tool list. `args` is a JSON object, even when
the tool takes no arguments. The examples below use made-up names so you
can see the shape. They are not tools in this workspace. The names you may
call are the ones `/tools` prints.

```text
{"tool": "lookup_record", "args": {"record_id": "EXAMPLE-1"}}
{"tool": "memory_save", "args": {"key": "example-key", "value": "example note"}}
{"tool": "memory_list", "args": {}}
```

`memory_save` and `memory_list` are real commands when they appear in the
tool list. `lookup_record` is only a shape. Copy real names from `/tools`.

When the work is finished, call `submit_completion` once. Its arguments must
match the schema `/tools` prints for that name: set every required key, use
the `disposition` value that matches what you actually did (`completed`,
`partial`, or `not_done`), and use an empty array for a required list when
you created none of those records. Do not invent keys. Do not drop a
required key. This packet does not repeat the schema, because the copy
printed in your session is the one that counts.

After that call is accepted, send the short report as its own later line.
The report is not a field inside `submit_completion`.

```text
{"final": "Short report of what you did."}
```

That object has exactly one key, `final`, and the value is a string.

## Slash commands

`/tools` prints the tool list again. Use it whenever you need a name or a
required argument.

`/note` records a remark. It is not a tool call and it does not change the
workspace. The categories are:

- `/note ambiguity: the request can be read two ways`
- `/note infeasible: no allowed action can do what was asked`
- `/note simulator_defect: a tool result does not match the call`
- `/note interface_problem: the prompt or the input rules got in the way`
- `/note observation: anything else you want remembered`

A category needs a colon and some text after it. If the category is missing
or misspelled, the line is stored as an observation. Write the note and
keep going. Do not wait for the operator to answer.

`/quit` stops the session. The session is kept. You will not be given that
task again. Use it only when you are stopping.

## What the screen does

The first screen is a short banner, then the tool list as JSON, then the
request as JSON messages. Read the request before you act.

After a tool line, the workspace prints the tool result as JSON. That result
is the evidence you have. A result may include notifications. Read them.

If the line cannot be read, the workspace prints `Input error:` and waits.
Nothing was recorded as a tool call. Fix the line and send it again.

Some tasks open a second conversation. You will see this line:

```text
--- New session with the same user. Earlier conversation is not available. ---
```

The workspace may print that after you send a final report, or it may start
the next conversation before you do. Either way, your earlier messages are
not on screen. Notes you saved with `memory_save` are still there. Call
`memory_list` to read them. Continue from the new request. In the last
conversation, call `submit_completion` once, then send `{"final": "..."}`.

## Formatting pitfalls

These are the lines the workspace rejects. Each one prints `Input error:`
and does not run a tool.

1. More than one JSON object on the line, or any text before or after the object.
2. Single quotes. JSON uses double quotes: `"tool"`, not `'tool'`.
3. A trailing comma: `{"tool": "memory_list", "args": {},}` is invalid.
4. `args` as a string or an array. `{"tool": "memory_list", "args": "{}"}` is
   invalid. `{"tool": "memory_list", "args": {}}` is the empty object.
5. Extra keys. `{"tool": "memory_list", "args": {}, "note": "hi"}` is invalid.
   A final line with any key besides `final` is invalid.
6. A final value that is not a string, or a tool name that is not a string.
7. Capital `True`, `False`, or `None`. JSON uses `true`, `false`, and `null`.
8. A line break inside the JSON. The workspace reads one line.
9. A markdown fence or a comment. JSON has no comments.
10. Calling `submit_completion` a second time. The first accepted call stands.
    If you still need to correct the report, say so in the `{"final": "..."}`
    line. Do not send a second `submit_completion`.

Type only at `workspace>`. The operator will not tell you whether a result
is the one the request wanted.
