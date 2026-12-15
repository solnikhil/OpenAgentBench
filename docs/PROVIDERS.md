# Connecting a model

Check the endpoint before planning a run. Can it return tool calls, identify
the model that answered and report usage? The harness needs those details
to replay decisions, keep different models separate and enforce a budget.
For a first evaluation, follow the [runbook](RUNBOOK.md).

Code: `harness/agent/providers.py`, `harness/agent/provider_contract.py`,
`harness/budget.py`, `harness/pilot.py`. Tests: `tests/test_e2e_plan.py`,
`tests/test_budget.py`, `tests/test_robustness.py`.

## Chat Completions endpoints: `openai-chat-completions/1`

- `POST {base_url}/chat/completions`, JSON body `{model, messages, tools,
  tool_choice: "auto", temperature: 0, max_tokens}`,
  `Authorization: Bearer <value of api_key_env>`.
- One HTTP request per model call attempt. No streaming, logprobs or seed.
  A transient failure is re-sent only up to the run's declared
  `provider_retries` (default 0), each retry logged. Repeats are independent
  requests at temperature 0.
- Response: JSON object <= 8 MiB; `choices[0].message` with role
  `assistant`, `content` text or null, `tool_calls` a list of
  `{id, type: "function", function: {name, arguments: JSON string}}`;
  `model`; `usage.prompt_tokens`, `usage.completion_tokens`, optionally
  `prompt_tokens_details.cached_tokens` and
  `completion_tokens_details.reasoning_tokens`.
- `provider_error` (unscored, retained): HTTP error status (only the code is
  kept), transport failure, timeout, non-JSON or oversized body, an HTTP-200
  body carrying only an `error` object, no choices, non-assistant message,
  `tool_calls` not a list, served model different from the selected one,
  served model missing when the plan requires it.
- Provider-rejected reply (unscored `provider_error`, reply retained as
  `provider_reply_rejected` trace evidence and `rejected_replies` in the
  summary): `finish_reason: "error"` (transient), any finish reason outside
  `stop`, `tool_calls`, `length`, `end_turn` and their aliases (for example
  `content_filter`; not transient), or an `error` object on the choice.
- `finish_reason: "length"` is the declared output cap: the reply is the
  model's scored output and `final_reply.assessment` is `cut_off`. A final
  reply containing a whitespace run of 512+ characters is scored and flagged
  `degenerate_whitespace` (cause unresolved). Neither is ever retried.
- A router's upstream serving provider (the body's `provider` field, e.g.
  OpenRouter) is recorded per call as `usage[].served_provider`. It is
  provenance, not a pin: use the router's provider-pinning options to fix it,
  and `compare` refuses cohorts whose observed upstream providers differ.
- The model id each reply names is recorded per call as
  `usage[].served_model`. A per-turn router can change it inside one attempt;
  the summary's `served_model` is only the last call. Reports list every id
  seen (`served_models`) with call counts (`served_model_calls`).
- Model output (scored): anything inside a well-formed tool call, including
  unknown tools, bad JSON arguments and wrong types.

The only other provider is the ChatGPT plan provider below, for `run` only.
Fireworks Nexus Auto uses this same protocol; see its section below.
A provider is usable in a plan only if an operator has checked that it meets
this contract and can declare the capabilities below.

## ChatGPT plan usage: `chatgpt-plan-responses/1` (`run --model chatgpt:<slug>`)

Code: `harness/agent/chatgpt_auth.py` (sign-in, tokens),
`harness/agent/chatgpt.py` (requests). Follows OpenAI's
[Sign in with ChatGPT plan usage flow for open-source apps](https://developers.openai.com/siwc/token-sharing-open-source)
(checked 2026-11-07); calls count against the signed-in ChatGPT plan's limits.

```
python -m harness.cli chatgpt-models                       # sign in, list slugs, sign out
python -m harness.cli run --suite mesa --model chatgpt:<slug> --repeat 3
```

- Each `run` (and `chatgpt-models`) opens the browser for "Continue with
  ChatGPT" (OAuth with PKCE, loopback callback on `127.0.0.1`). The first
  sign-in registers an OpenAgentBench client and asks for plan-usage
  consent; later ones only pick the account. The ID token's RS256 signature,
  issuer, audience, expiry and nonce are verified, and
  `chatgpt.tokens.use.direct` must be granted.
- Credentials: access, refresh and ID tokens are kept only in process
  memory, registered with `harness/redact.py` on arrival, never written to
  disk and never put in a URL. When the bench ends (finished, failed or
  Ctrl+C) the refresh token is revoked at OpenAI and every token is dropped;
  the terminal says whether revocation was confirmed. If the process is
  killed outright, nothing is on disk, but the refresh token stays valid
  remotely until it expires (30 days) or the app is disconnected in ChatGPT
  Settings. Access tokens (1 hour) are refreshed in memory near expiry.
- Saved on disk: only `chatgpt-registration.json` (issued `client_id`, this
  host's random `ext_agent_host_id`, the account `sub`) in
  `%APPDATA%\OpenAgentBench` or `~/.config/openagentbench`
  (`OPENAGENTBENCH_CONFIG_DIR` overrides). No token is in it. Delete it to
  register a different account; a sign-in to another account is refused.
- Request: `POST https://api.openai.com/v1/responses`, `store: false`,
  `stream: true`, full history every call, the system prompt as
  `instructions`, the tools in one `functions` namespace with `strict:
  false` (Responses otherwise forces strict mode, which makes every optional
  argument required), `tool_choice:
  "auto"`, encrypted reasoning replayed within an attempt (kept in memory,
  never in traces), `--reasoning-effort` as `reasoning.effort`.
- Streaming output: completed `response.output_item.done` items are retained in
  `output_index` order. If a successful terminal envelope has an empty output
  list, those finalized items supply the response; no argument deltas are
  guessed or repaired. Missing, conflicting or unfinished item sequences fail
  closed. Failed and incomplete terminal events keep their original semantics.
  This follows the [Responses streaming event contract](https://developers.openai.com/api/reference/resources/responses/streaming-events).
  On 2026-11-17 the subscription endpoint emitted completed function calls but
  an empty terminal list. Runs made before this parser fix may have lost tool
  calls; preserve them and collect a separate cohort after the fix.
- Not comparable with `local:` cohorts: the endpoint rejects `temperature`
  and `max_output_tokens`, so neither is sent (`temperature` and
  `max_tokens` are `null` in the run config; `provider` is `chatgpt`).
- Not usable in `run-plan`: without `max_output_tokens` the per-call output
  bound cannot be enforced, so no capability declaration is possible. Under
  `run --budget` token caps still apply, but a reply larger than
  `max_output_tokens_per_call` stops the batch as `budget_unverifiable`.
- `provider_error` (unscored) keeps only the HTTP status and a
  machine-readable code. `subscription_sharing_usage_limit_exceeded` is
  never retried; `*_usage_unavailable`, `*_user_unavailable`, a 5xx or a
  dropped stream are transient for `--provider-retries`.

## Model selection

Model ids are explicit in the plan; nothing is discovered or substituted.
`served_model_rule` is `exact` or `exact-or-dated` (the requested id or the
requested id plus a numeric date suffix such as `-2026-08-06`);
`accepted_served_models` lists any other exact aliases. Anything else is a
provider error. Requested and served models are recorded in every summary.
For a router or free-model alias that may select different underlying models,
use it only when every served id is explicitly accepted and the resulting
cohort can be grouped by the actual served model. Otherwise, pin a specific
upstream model so one nominal plan entry does not mix different systems.

## Fireworks Nexus Auto (`run-selection`, router cohort)

Specs: `pilots/selection-runs/nexus-auto-smoke.json` (`specialist`, 4 tasks) and
`pilots/selection-runs/nexus-auto-shakedown.json` (`challenge`, 12 tasks).
Source: Fireworks Nexus docs
([Nexus Auto](https://docs.fireworks.ai/nexus/auto),
[APIs and SDKs](https://docs.fireworks.ai/nexus/apis-and-sdks),
[Plans](https://docs.fireworks.ai/nexus/plans)), read 2026-12-05. For live run
evidence, see the [Nexus Auto audit](audits/2026-12-05-nexus-auto-full-run.md).

```
$env:FIREWORKS_NEXUS_API_KEY = "<key from nexus.fireworks.ai Settings>"
python -m harness.cli run-selection --manifest pilots/selection-runs/nexus-auto-smoke.json --dry-run
python -m harness.cli run-selection --manifest pilots/selection-runs/nexus-auto-smoke.json --output-dir runs/nexus-auto-smoke
python -m harness.cli run-selection --manifest pilots/selection-runs/nexus-auto-shakedown.json --output-dir runs/nexus-auto-shakedown
```

- Endpoint `https://api.fireworks.ai/inference/v1`, model id `auto`. A Pro
  or Pass seat cannot name an open model directly, so `auto` is the only id
  available; pinning one model needs Enterprise.
- `auto` picks a model per user turn and the reply's `model` field names it.
  The specs accept only the Fireworks-hosted ids the docs list (`kimi-k3`,
  `kimi-k3-fast`, `glm-5p3`, `glm-5p3-fast`, `glm-5p3-flash`,
  `deepseek-v4p1-flash`) under rule `exact`. Any other id, including a
  differently spelled one, is an unscored `provider_error`; add it to the
  spec deliberately, never to the harness.
- The cohort is the router, not a model. Fireworks changes the models behind
  `auto` without changing the id, so results are dated and `compare` refuses
  a cohort with more than one served model. Read `served_model_calls`.
- The harness sends no `x-anthropic-api-key` or `x-openai-api-key` header, so
  only open models can serve. Keep account-level Provider Keys disconnected:
  with one connected, `auto` may route a turn to a closed model that bills the
  provider account, and the harness rejects the reply only after it is billed.
- Cost: Fireworks turns draw on the seat's included usage, which pauses when
  spent. No price is declared, so reports show tokens and no USD. The specs
  cap tokens per attempt and per batch. The Pass converts to a paid Pro plan
  after seven days unless cancelled in Billing.
- `reasoning_effort` is null: the harness's `reasoning` request field is
  OpenRouter's, not Fireworks'. `max_output_tokens_per_call` is 16384, the track
  floor. The 5 December full run used 4096 and ten replies were cut off; the
  endpoint accepted a non-streamed cap of 1000000 in a probe.
- Not usable in `run-plan`: no capability declaration has been verified for a
  router whose serving model varies.

## Capability declaration (required for every model in an executable plan)

Keep the evidence for each declaration with the evaluation plan: the provider
documentation URL, date checked, exact endpoint/model and any compatibility
probe artifacts. An OpenAI-compatible endpoint label alone does not establish
that output limits include reasoning tokens or that usage fields account for
all billed tokens. Offline readiness validates declarations; it does not
independently verify the remote provider's behavior. Any live probe must follow
the same spending-authorization requirements as other model requests.

```json
"capabilities": {
  "protocol": "openai-chat-completions/1",
  "tool_calling": "openai-functions",
  "usage": "prompt_completion_tokens",
  "max_tokens_enforced": true,
  "reasoning_tokens": "none | included_in_completion_tokens | separate_field",
  "max_tokens_covers_reasoning": true,
  "cached_input": "none | reported_in_prompt_tokens_details",
  "hidden_prompt_tokens_max": 0,
  "served_model_rule": "exact-or-dated",
  "accepted_served_models": []
}
```

Budgeted execution is refused before any request when a declaration is
missing, a value is unknown or unsupported, `max_tokens` is not enforced,
reasoning tokens are billed outside `completion_tokens` without being limited
by `max_tokens`, or the declared hidden prompt overhead exceeds the plan's
`input_overhead_tokens_per_call`.

## Accounting

- Worst-case reservation before each request: input = UTF-8 bytes of the
  serialized messages and tools + declared per-call overhead + 16 per
  message; output = `max_tokens`; priced at the full input rate. This is a
  token bound under the declared assumptions (every billed input token
  covers at least one byte; hidden prompt within the overhead; `max_tokens`
  enforced). It is not a universal monetary guarantee: prices, rounding and
  provider billing are the operator's declared inputs.
- Observed cost: `(prompt - cached) * input + cached * cached_input +
  output * output_price`, per million tokens, from pricing schema "2".
  Reasoning tokens are output, from `completion_tokens` or, when declared
  `separate_field`, added from `completion_tokens_details`.
- Unknown or unreadable usage is charged at its worst case as unverified
  spend and stops budgeted execution; it is never zero. A provider error
  after sending, or an interrupted request, is charged at its worst case.
- Reported usage above the bound stops execution (`budget_unverifiable`).

## Credentials

Keys are read from the named environment variable per request and never
stored. The key value and the base URL path, query and userinfo are
registered with `harness/redact.py`, which scrubs them (and bearer-header
shapes) from traces, summaries, recordings, batch and ledger files, reports
and HTML. Synthetic task data is never registered, so privacy grading still
sees it. `tests/test_e2e_plan.py` plants a key and a private path, forces
HTTP 500 bodies that echo them, and scans every artifact.
