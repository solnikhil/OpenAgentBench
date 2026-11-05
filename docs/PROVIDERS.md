# Supported provider protocol, capabilities and accounting

Code: `harness/agent/providers.py`, `harness/agent/provider_contract.py`,
`harness/budget.py`, `harness/pilot.py`. Tests: `tests/test_e2e_plan.py`,
`tests/test_budget.py`, `tests/test_robustness.py`.

## The one supported protocol: `openai-chat-completions/1`

- `POST {base_url}/chat/completions`, JSON body `{model, messages, tools,
  tool_choice: "auto", temperature: 0, max_tokens}`,
  `Authorization: Bearer <value of api_key_env>`.
- One HTTP request per model call. No retries, streaming, logprobs or seed.
  Repeats are independent requests at temperature 0.
- Response: JSON object <= 8 MiB; `choices[0].message` with role
  `assistant`, `content` text or null, `tool_calls` a list of
  `{id, type: "function", function: {name, arguments: JSON string}}`;
  `model`; `usage.prompt_tokens`, `usage.completion_tokens`, optionally
  `prompt_tokens_details.cached_tokens` and
  `completion_tokens_details.reasoning_tokens`.
- `provider_error` (unscored, retained, never retried): HTTP error status
  (only the code is kept), transport failure, timeout, non-JSON or oversized
  body, no choices, non-assistant message, `tool_calls` not a list, served
  model different from the selected one, served model missing when the plan
  requires it.
- Model output (scored): anything inside a well-formed tool call, including
  unknown tools, bad JSON arguments and wrong types.

Other providers are not added. A provider is usable only if an operator has
checked that it meets this contract and can declare the capabilities below.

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
