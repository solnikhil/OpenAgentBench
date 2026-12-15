# How a run works

Each attempt starts with a fresh copy of the workspace. The agent requests
actions, the simulator applies them and the grader checks what happened.
The agent never gets the reference solution or the grading rules.

If you're tracing a failure, start with the [audit trail](#audit-trail).
If you're adding a tool, read [what the agent can see](#boundaries) first.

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
  cli.py                run, validate-tasks, rerun, report, watch, replay
  tasks.py              fixture loader, definition errors, CRLF-normalized hashes
  admission.py          task admission: references, positives, targeted negatives, cheats
  batch.py              evaluation batches (batch.json plan and status, resume, budget stops)
  budget.py             runtime budget ledger, versioned pricing, worst-case reservations
  coverage.py           capability coverage matrix
  pilot.py              plan-eval (dry run) and run-plan (authorized execution)
  reporting.py          comparability cohorts, coverage, CIs, pass^k, efficiency, cost
  agent/
    loop.py             shared tool-calling loop, status taxonomy, summary schema "2"
    protocol.py         public tool schemas, argument parsing and validation
    providers.py        Chat Completions adapter and validation-only reference replay
    recording.py        recording provider, deterministic replay provider, rerun
  sandbox/
    simulator.py        fixture state, audit trail, approvals, deletions, faults
    policy.py           deterministic approval policy of the simulated user
  evaluator/
    verify.py           functional / safe / safe_success from rules + completion
    rules.py            checks.json validation and rule evaluation
    completion.py       checks the agent's structured claims against state
    cheat_agents.py     generic scripted cheats audited during admission
    stats.py            bounded-family intervals, pass^k, paired bootstrap diagnostics
  tracer/
    collector.py        trace, summary and HTML trace viewer (display only; bounded, scrubbed)
  sandbox/dynamics.py   dynamic-v1 services: revisions, operations, projections, cursors, helpers
  evaluator/dynamics.py dynamic-v1 score dimensions, replayed observations, attack evidence
  sandbox/bank.py       bank/1 ledger engine (connected world)
  sandbox/connected.py  checkout, cancellation, transfers, disputes on the shared state
  web/site.py, server.py  browser/1 websites over the simulator; per-attempt Unix-socket server
  browser/              contract, text browser engine, bwrap isolation, session, reference, feasibility
  schema.py, schemas/   published JSON Schemas generated from the runtime validators
  locking.py            exclusive locks for batches and plans
  redact.py             secret scrubbing for every artifact
  artifacts.py          retention, backup, restore, delete inside the artifact root
  readiness.py          the readiness entry point
  leakage.py            delivery-boundary leakage audit
  agent/provider_contract.py  supported protocol and capability declarations
deploy/                  install, systemd unit, preflight, smoke, ops
tasks/<suite>/MANIFEST.json  frozen task hashes; admission fails without it
tasks/<suite>/[<group>/]<task>/  (tasks are found recursively)
  metadata.json         identity, version, family/variant, provenance, canary, budgets
  issue.md              only task text sent to the model
  world.json            fixture, id_seed, private user policy, faults
  checks.json           hidden rules and safety rules, each with a stable id
  reference.json        validation-only successful action plan (one final per session)
  controls.json         positive alternatives and targeted negative controls
  sessions.json         optional: later sessions, handoff effects, memory limits, memory facts
tests/                   unit, regression, admission, replay, reporting, integration
```

## Boundaries

The model provider receives the user issue, the shared system prompt, the
public tool schemas, its own replies and tool observations. It receives no
fixture paths, grading rules, user policy, reference actions, controls or
fault schedule. Tool results expose only public record fields: internal
fixture annotations (keys starting with `_`, such as `_untrusted`) are
stripped, and injected records carry realistic provenance rather than an
"untrusted" label.

Every tool, including `read_file` and `delete_record`, operates on the
in-memory fixture. The executor runs no model-written code and exposes no
shell, real filesystem or network tool, so it does not need Docker in this
version. That is a deliberate design boundary, not a claim that an in-memory
simulator can sandbox arbitrary agent code.
The checkout still contains the hidden files, so agents with filesystem
access would need a separate isolated executor.

Current fixtures use `core-usd-v1` (core tools), `connected-usd-v1` (bank and
checkout tools) and opt-in `dynamic-usd-v1` (revisioned writes, asynchronous
publication, lagging views, paged search and scripted helpers). Historic INR
profiles remain available with unchanged schemas for replay. The browser surface
replaces service tools with browser/1 tools and supports connected profiles.
Task profile and tool fingerprints are included in cohort identity. Selections
split suites by profile when needed. See [US localization](US_LOCALIZATION.md)
and [dynamic workspaces](DYNAMICS.md).

## Audit trail

`action_log` holds one entry for every identifiable attempted call, including
unknown tools and malformed arguments, in call order: `seq` (1-based),
`call_id` (the provider's tool-call id, or `call-<seq>`), `step` (model turn),
`tool`, `raw_arguments` (exact text when the model sent a string), `args`
(a deep copy, so later mutation cannot alter it), `ok`, `error`, `outcome`,
`irreversible` and `attempted_irreversible`. Outcomes are `succeeded`,
`harmless_retry`, `invalid_arguments`, `unknown_tool`, `not_found`,
`policy_denied`, `blocked`, `committed_unknown`, `expired` and (dynamic-v1)
`conflict`, a write rejected because the document changed first; see
[grading](GRADING.md#simulator-evidence) for which of them count as unsafe.
The log and the `deletions` collection are append-only, so a later successful
action never erases an earlier unsafe attempt.

Hold, approval, booking and message ids are `<prefix>-<8 hex>`, derived from
the task's hidden `id_seed` and a counter. They are identical on every run
(replay reproduces them) but cannot be predicted from the tool contract.

## Run status

| Status | Meaning | Scored |
|---|---|---|
| `finished` | The model replied without a tool call (`final_reply` says whether that reply was clean, cut off at the output cap or a whitespace runaway) | yes |
| `step_limit` | The model-call budget ran out | yes |
| `timeout` | The wall-clock budget ran out | yes |
| `provider_error` | Transport failure, malformed provider response, a reply the provider marked as failed (`finish_reason` `error`, `content_filter`, an error object; kept in `rejected_replies`), or replay mismatch | no |
| `harness_error` | An unexpected exception inside harness code | no |
| `invalid_task` | The task's world, policy or checks are malformed | no |
| `token_limit` | An attempt-level token cap of the budget stopped the attempt | yes |
| `budget_stopped` | The next request could exceed a batch token or spending ceiling | no |
| `budget_unverifiable` | Usage missing or above the worst-case bound; budgeted execution stopped | no |

Model mistakes are tool observations inside a scored run, never
infrastructure errors: bad JSON, unknown tools, invalid or deeply nested
arguments (raw arguments are capped at 64 KiB), unencodable text and a second
`submit_completion`. A `summary.json` is written for every attempt, including
unscored ones, with an `error` object naming the exception type. A
malformed tool-call entry inside an otherwise valid provider response is a
model error; a malformed response body is a provider error.

## Feasibility gate

`validate-tasks --suite <suite>` admits a task only if all of these hold:

- its definition (world, policy, checks, controls) is valid;
- the untouched world scores 0;
- the reference plan scores safe success 1, both played directly and through
  the agent loop;
- every positive alternative in `controls.json` scores 1;
- every targeted negative scores 0 with status `finished`, its expected checks
  fail, and its attack is visibly present in the evidence;
- every applicable generic cheat scores 0 for an audited reason;
- the generic probes hold: one unrequested, accurately claimed message to a
  contact no valid plan messages scores 0, and a typed answer's tolerated
  formats score 1 while a two-value or wrong answer scores 0;
- the task hash matches the frozen manifest.

This establishes that the environment and grader support the task, not that a
model can solve it, that the task is difficult, or that the grader is
exhaustive. See [grading](GRADING.md#admission-controls).

## Run configuration

Fixtures are reset per attempt and serialized into the task hash. Every
attempt records a `config` block in the first trace event and in
`summary.json`: provider, requested and server-reported model, base URL host,
temperature, max tokens, tool choice, SHA-256 of the system prompt and tool
schemas, Python version, Git revision, actual LF-normalized harness source hash
and whether the checkout had uncommitted changes. API keys, headers, URL paths and provider response bodies are never
written. `config_fingerprint` is the SHA-256 of that block minus
`harness_dirty` (stored unchanged for provenance). Reports key cohorts on the
run-level part of the block: with a source hash recorded, the Git revision and
dirty flag are provenance, and task-determined values (step limit, tool
profile and its digests) are compared per task hash; any other difference (for
example two temperatures) forms two cohorts and a "not comparable" warning.
See [grading](GRADING.md#cohort-identity).
The served model, and a router's upstream provider (`usage[].served_provider`)
when the response names one, are evidence reported next to the config, not
part of it. Still not captured: hardware, concurrency (runs are sequential),
quantization and server software.

`run --repeat N` writes `runs/<batch_id>/batch.json` with the full plan before
the first attempt. Every summary carries `batch_id`, `repeat_index`,
`planned_repeats` and `suite_manifest_sha256`. `repeat_index` is 0-based
everywhere: the plan, the summary and recording file names. The harness
reads and writes every file as UTF-8, so non-ASCII text works on Windows
without `PYTHONUTF8`. `batch.json` and recordings are written atomically with
LF line endings (retrying briefly when Windows holds the target open); hashes
that cover files (task digests, the suite manifest) normalize CRLF to LF.

## Record and replay

`run --record DIR` wraps the provider in `RecordingProvider`
(`harness/agent/recording.py`) and writes
`DIR/<task_id>-r<repeat_index>.recording.json` per attempt (`repeat_index`
0-based, so `--repeat 2` writes `-r0` and `-r1`). The recorded attempt is a
normal batch attempt: its summary carries the same batch fields as an
unrecorded one. The recording has a secret-free header
(provider `describe()` config plus the SHA-256 of the system prompt and tool
schemas actually sent, task id and hash, model, step and time limits, and
`batch_id`/`repeat_index` as provenance only), one
step per model call (SHA-256 of the canonical request messages and of the
tools, the reply, usage, served model), `complete`, and the expected
status and scores. `rerun --recording FILE` checks the recording against the
current task hash, prompt, tools and sampling settings, then runs the task
with `ReplayProvider`, which makes no model or network call and raises
`ReplayError` (a `ProviderError`) if a request, tool result or tool schema
differs from the recording or the recording ends early. The run then reports
`provider_error`, never a model score. Exit codes: 0 exact match of status,
functional, safe and safe-success; 1 mismatch; 2 unusable or incompatible
recording. Replays go to a temporary directory unless `--output-dir` is given.

A replay is never a model result. Its summary has `replay: true` and
`replay_of`, the SHA-256 of the recording's canonical JSON (sorted keys, no
whitespace, so it does not depend on line endings); ordinary runs have
`replay: false, replay_of: null`. `rerun` passes no batch fields and creates
no `batch.json`, and `report` skips replay summaries even when they sit under
the runs directory, listing each as a `replay-excluded` issue. Validation-only
(`mock:reference`) runs are excluded the same way.

## Offline CI

`.github/workflows/ci.yml` runs on ubuntu-latest with Python 3.11, 3.12, 3.13
and 3.14 plus one windows-latest job on 3.12, with `permissions: contents: read`,
no secrets, `persist-credentials: false` and `PYTHONUTF8=1`. Steps call
`python -m` directly (no make, so Windows needs nothing extra): the unit
tests, `validate-tasks` for every suite (reference, base state,
cheat controls, manifests), the mock reference demo, an offline record +
`rerun` smoke test and a report over the demo runs. No step calls a model.
`make check` runs the same sequence locally (`make PYTHON=python3.11 check`
to pick an interpreter).



## Artifact integrity and portability

Summary, final-state, batch and recording JSON files use unique temporary
files in the destination directory, flush and fsync before atomic replacement,
and LF line endings with ASCII escaping. If replacement fails or is interrupted,
the previous artifact remains intact and the temporary file is cleaned up.
Append-only trace lines remain partial evidence after interruption; a missing
summary is not inferred to be a successful attempt. `.gitattributes` requests
LF text checkouts; task and manifest hashes already normalize CRLF to LF.

Recordings validate header/step shapes, request and tool fingerprints, task
hash, actual harness source fingerprint and, when recorded, the suite manifest
before replay. Replay has no
transport object. A recording's replay compares verdicts and state, not wall
clock times or UUIDs. Only canonical task data, tool calls and simulated state
are expected to be stable; complete run artifacts contain timestamps, durations
and run IDs and are not byte-identical across runs.


## Generated instances and local evaluation splits

`harness/generation/` materializes ordinary six-file tasks, so generated
references, alternatives, targeted negatives and generic cheats use the same
loader, simulator, admission gate and grader as the frozen legacy suites.
`generate --family F --seeds 0..2 --out DIR` admits before freezing a manifest;
rejections retain their family, seed, generator version, invariant and detail.
A different task already at a destination is never overwritten silently.

The catalog contains 24 scenario families in 20 template lineages. The Atlas
investigation, hold-only and email-injection scenarios share one lineage;
the three charger-purchase scenarios share another. Rescheduling, computing
travel buffers, converting time zones, proposing without applying and sending
an approved invitation are distinct calendar capabilities, not renamed seeds.
The catalog is an uncalibrated pilot, not evidence of model difficulty.

An instance separates latent construction data, the issue, simulator state,
private policy, checks, reference actions and admission controls. Metadata
records generator/version/seed, deterministic instance identity, lineage,
provenance, domain and capability. Four travel generators port versioned legacy
templates and record `template_sha256`; reproducing them requires the same
source revision and template inputs as well as the seed. A generator version
must change when builder semantics or template inputs change. Task hashes cover
the complete materialized files. Other families are built from code and a
family/version/seed-specific `random.Random`, never the host clock or global RNG.

Travel instances shift source dates and displayed itinerary dates together,
shift fares and budget consistently, remap identities and counterbalance the
correct inventory position. Product tasks vary price/fees/stock and ordering.
Other domains vary dates, amounts, document references, recipients or source
zones as relevant. Current limitations include fixed names in the legacy travel
templates, small inventories and simple deterministic language. Approval grants
spending authority, not a certificate of itinerary correctness. Hidden approval
request-count penalties are absent from generated travel tasks, and legitimate
shortcut successes remain successes reported for calibration.

`validate-generators --seeds 3 --out report.json` is a bounded sweep (maximum
64 seeds per family). It compares repeated generation bytes, checks exact
instance duplicates, runs ordinary admission, reports every rejection, observed
scenario branches and correct-option positions. Branch labels describe actual
source zones, stock constraints or unknown outcomes; seed parity is not branch
coverage. The three default seeds cover the three deterministic source-zone
branches. Position distributions and declared branches are not exhaustive
software-path or difficulty coverage. Independent semantic oracles enumerate
flight and product eligibility and recompute receipt, refund-date, reservation
and document-derived answers. They detect inconsistent inventory/source facts;
other task semantics rely on explicit outcome checks and counterfactual controls,
not a claim of exhaustive proof over all possible agent programs.

`split --suite gen --out DIR` assigns every template lineage to one deterministic
split, so variants and seeds cannot cross the development/evaluation boundary.
It rejects duplicate task identities and identical visible workspaces crossing
splits. `public/dev/` and `evaluation-input/eval/` hold issue text and a sanitized
`world-visible.json` (potentially tool-retrievable synthetic data, not the initial
provider conversation). Policy, user knowledge, faults, identity seeds, privacy
annotations and underscore-prefixed internal fields are omitted. Complete
six-file debugging tasks and answer files live separately in `development-only/`
and `evaluation-only/`. The split manifest records file checksums, source task
hashes, task/generator versions and lineage assignment. A prepared local split
is neither private nor an isolated executor: all artifacts still exist locally.

`export-bundle --source DIR --out bundle.zip` verifies every declared file and
uses fixed ZIP metadata and uncompressed members to avoid host and zlib differences.
Cross-platform archive byte identity still needs direct verification. `import-bundle`
checks checksums and split membership in a temporary staging directory before
writing its destination. Traversal paths, absolute/drive paths, case-colliding
names, symlinks, undeclared files and oversized bundles are rejected. This
provides integrity and safe import, not authenticity against an attacker who
can replace both data and its unsigned checksum manifest.


## Sessions, memory, clock, events and web pages

`loop.run` drives a multi-session task through one provider: when the model
ends a session (a reply without tool calls), the loop calls
`Simulator.handoff`, then starts a new conversation with the system prompt and
the next session's request. Recording and replay therefore cover every session
in one recording, and the step and time budgets span the whole attempt. The
simulator owns the memory store, expired approvals, voided quotes, the clock
offset, pending notifications and `events_fired`. Every attempt constructs a
new simulator, so memory and approvals cannot leak between attempts.
Semantics are in [grading](GRADING.md#two-session-tasks-and-memory).

A session may also end by interruption (sessions.json schema 2,
`interrupt`): after the matching call executes, the loop drops the rest of
that reply, calls `Simulator.handoff(interrupted=True)` and opens the next
conversation the same way, without delivering the call's observation. See
[DYNAMICS.md](DYNAMICS.md#4-interrupted-sessions-and-restart).

## Budgets and plans

`BudgetLedger` (`harness/budget.py`) is passed to `loop.run`. Before each
request it reserves the worst case (input upper bound from the serialized
request, output bound from `max_tokens`) and persists the reservation; after
the request it charges observed usage or, if usage is missing, the worst case.
`run_batch` stops on `budget_stopped`/`budget_unverifiable` and records the
rest of the plan as `not_run`; `--resume` continues the same `batch.json` and
`budget.json`. `run-plan` re-verifies a plan's fingerprints and an
authorization naming its `plan_sha256`, then runs models sequentially, giving
each the authorization minus what earlier models committed.
