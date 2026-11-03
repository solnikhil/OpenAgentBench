# Benchmarking models via OpenRouter

OpenAgentBench uses the **Chat Completions** API. The supported OpenRouter
base URL is `https://openrouter.ai/api/v1`. The harness calls
`POST /chat/completions` with explicit model IDs, OpenAI function tools,
`tool_choice: "auto"`, `temperature: 0`, and a bounded `max_tokens` value.

## Requirements

- Set the key in the environment, **never** in a plan or a committed file:
  `export OPENROUTER_API_KEY="..."` (shell-specific equivalent on Windows).
- Choose a **specific model** and a **specific upstream provider slug**
  advertised for that model on OpenRouter (for example, `anthropic` for
  supported Claude models). An OpenRouter model ID uses its namespace,
  such as `anthropic/<specific-model-id>`; it is not a local model name.
- Verify that the chosen upstream supports function/tool calling, the
  requested `temperature` and `max_tokens`, and provides all required
  token usage counters. Do not assert capabilities without testing the actual
  endpoint. Not every OpenRouter model is eligible for scored runs.
- Record current per-million-token prices and cached input rates as applicable,
  with source and effective date. Check whether provider prompt-cache writes,
  reasoning, or other billing features add charges not covered by those
  prices. Plans do not query the live price sheet.
- Give written spending authorization for the **exact plan SHA** before
  executing chargeable model calls.

## Configure a pilot

Copy `pilots/shakedown-template.json` and fill each model entry. The
OpenRouter-specific fields are illustrated below (not a complete plan):

```json
{
  "model": "anthropic/<exact-model-id>",
  "role": "strong",
  "base_url": "https://openrouter.ai/api/v1",
  "api_key_env": "OPENROUTER_API_KEY",
  "openrouter_provider": "anthropic",
  "input_per_mtok": 0,
  "output_per_mtok": 0,
  "capabilities": {
    "protocol": "openai-chat-completions/1",
    "tool_calling": "openai-functions",
    "usage": "prompt_completion_tokens",
    "max_tokens_enforced": true,
    "reasoning_tokens": "included_in_completion_tokens",
    "cached_input": "reported_in_prompt_tokens_details",
    "hidden_prompt_tokens_max": 0,
    "served_model_rule": "exact",
    "accepted_served_models": []
  }
}
```

**Values above are illustrative, not verified provider declarations or prices.**
Replace the model ID and both numeric prices with checked values. Set the
reasoning, caching, and output-cap claims based on the exact model/provider
combination. If the provider cannot support the declared limits, do not run it
under the benchmark's budget contract. The planner intentionally refuses
OpenRouter runs missing `openrouter_provider`, to prevent accidental
uncontrolled routing in scored pilots.

When calling OpenRouter the adapter sends:

```json
"provider": {
  "require_parameters": true,
  "allow_fallbacks": false,
  "order": ["anthropic"]
}
```

This prevents silent dropping of unsupported request parameters and prevents
fallback outside the pinned provider. Provider slugs can still encompass
multiple upstream regions or endpoints; a **specific endpoint variant slug**
is preferable for strict apples-to-apples evaluation. The routing object
is part of the run's configuration fingerprint. OpenRouter supplies
`usage.prompt_tokens` and `usage.completion_tokens` for Chat Completions;
reported cached and reasoning counters are retained when available.
Reported `model` must match the requested ID or a **predeclared** alias.
Auto-router or model fallback outputs are not acceptable as equivalent scored
runs.

## Run (explicit authorization required)

```bash
python -m harness.cli plan-eval --spec my-openrouter-pilot.json --out runs/openrouter-plan.json
python -m harness.cli readiness --plan runs/openrouter-plan.json
# Fill authorization.json based on pilots/authorization-template.json,
# including runs/openrouter-plan.json's exact plan_sha256.
python -m harness.cli run-plan --plan runs/openrouter-plan.json \
  --authorization authorization.json --output-dir runs/openrouter \
  --record runs/openrouter-recordings
python -m harness.cli report --runs-dir runs/openrouter --pricing my-pricing.json
python -m harness.cli review-failures --runs-dir runs/openrouter --out runs/openrouter-review.json
```

Use a one-task, one-repeat plan first; inspect the actual tool calls, model
identity, token accounting and budget ledger before approving a larger
shakedown or expanded pilot.

A real API key, a verified model/provider pair and an authorized spending
limit are necessary to demonstrate end-to-end live eligibility; offline
loopback tests alone do not prove that a model's advertised capabilities
are enforced. A provider error or missing usage is **unscored**, never a
zero for the model. See `docs/PROVIDERS.md` and `docs/RUNBOOK.md`.

Recordings for namespaced OpenRouter model IDs are written to deterministic
`model-<hash>` subdirectories, not nested paths derived from the model ID.
Find them using `find runs/openrouter-recordings -name '*.recording.json'`.
