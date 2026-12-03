# Supported provider protocol, capabilities and accounting

Code: `harness/agent/providers.py`, `harness/agent/provider_contract.py`,
`harness/budget.py`, `harness/pilot.py`. Tests: `tests/test_e2e_plan.py`,
`tests/test_budget.py`, `tests/test_robustness.py`.

## The one supported protocol: `openai-chat-completions/1`

- `POST {base_url}/chat/completions`, JSON body `{model, messages, tools,
  tool_choice: "auto", temperature: 0, max_tokens}`,
  `Authorization: Bearer <value of api_key_env>`.
- One HTTP request per model call attempt. No streaming or logprobs. `seed`
  is sent only when the run sets one (`--seed`, or `seed` in a plan or run
  manifest) and `reasoning: {effort}` only with `--reasoning-effort`; both are
  part of the run config. A transient failure is re-sent only up to the run's
  declared `provider_retries` (default 0), each retry logged. Repeats are
  independent requests at temperature 0.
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
  served model missing when the plan requires it. Transient (eligible for a
  declared retry): HTTP 408, 409, 425, 429, 500, 502, 503, 504, a transport
  failure or timeout, a body shorter than its `Content-Length`, an error
  object with HTTP 200. Not transient: any other HTTP status, a complete body
  that is not JSON (including an HTML page with HTTP 200), a wrong shape, a
  substituted model.
- Rate-limit headers: `Retry-After` as ASCII delta-seconds or an HTTP-date,
  and `X-RateLimit-Reset` as epoch seconds or milliseconds. Anything else
  (negative, fractional, non-ASCII digits, text) is ignored and the backoff
  applies; values are capped at 10^9 seconds. More than 600 seconds on a 429
  is a spent quota and is not retried. Between 60 and 600 seconds the harness
  still waits at most 60 seconds per retry, so such a limit usually exhausts
  the declared retries.
- Usage: `prompt_tokens` and `completion_tokens` must be non-negative
  integers. Missing, null, negative, fractional or string counts are unknown
  usage: never zero, never summed, and under a budget the request is charged
  at its worst case and the batch stops (`budget_unverifiable`).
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
- Model output (scored): anything inside a well-formed tool call, including
  unknown tools, bad JSON arguments and wrong types.

The only other provider is the ChatGPT plan provider below, for `run` only.
A provider is usable in a plan only if an operator has checked that it meets
this contract and can declare the capabilities below.

## ChatGPT plan usage: `chatgpt-plan-responses/1` (`run --model chatgpt:<slug>`)

Code: `harness/agent/chatgpt_auth.py` (sign-in, tokens),
`harness/agent/chatgpt.py` (requests). Follows OpenAI's
[Sign in with ChatGPT plan usage flow for open-source apps](https://developers.openai.com/siwc/token-sharing-open-source)
(checked 2026-11-07); calls count against the signed-in ChatGPT plan's limits.

```
python -m harness.cli chatgpt-models                       # sign in, list slugs, sign out
python -m harness.cli run --suite v2 --model chatgpt:<slug> --repeat 3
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

## Self-hosted endpoints (a Colab tunnel in front of vLLM)

Any OpenAI-compatible server works through the same `local` provider. For a
model you host yourself, for example vLLM on Colab behind an ngrok or
cloudflared tunnel, a `run-selection` spec names environment variables
instead of values, so no URL, host or token is written into the repository,
the run manifest or any artifact:

```json
{"label": "colab-qwen", "provider": "local",
 "model_env": "OAB_COLAB_MODEL", "base_url_env": "OAB_COLAB_BASE_URL",
 "api_key_env": "OAB_COLAB_TOKEN", "input_per_mtok": 0, "output_per_mtok": 0}
```

- `model_env` is read when the manifest is built; the model name is recorded,
  because results must say which model produced them.
- `base_url_env` is read when the run executes. The run config records the
  host as `private-endpoint`, and the host is registered with
  `harness/redact.py`.
- `api_key_env` holds the optional bearer token (vLLM's `--api-key`); unset
  sends no real token.
- Before every attempt the runner checks `GET <base>/models` with the token,
  retrying after 5, 15 and 45 seconds. When the tunnel has gone away, the
  batch stops cleanly: the remaining attempts stay `not_run` with reason
  `endpoint_unavailable`, the model's other slots are left for later, and
  `run-selection --resume` continues once the tunnel is back. No run of
  provider errors is recorded for a dead endpoint.
- A self-hosted model has no router price list, so `verify_zero_price` is
  refused; declare prices of 0 (your own compute).

`docs/examples/self-hosted-run-spec.json` is a starting spec. `tests/test_self_hosted_endpoint.py` runs this against a loopback server
that checks the token and drops mid-run.
