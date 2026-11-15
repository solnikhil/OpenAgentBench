"""The one supported provider protocol and the capability declaration a plan needs.

Protocol "openai-chat-completions/1"
------------------------------------
Request: ``POST {base_url}/chat/completions`` with JSON
``{model, messages, tools, tool_choice: "auto", temperature: 0, max_tokens}``
and ``Authorization: Bearer <key from api_key_env>``. Exactly one HTTP
request per model call attempt; no streaming, logprobs or sampling seed. A
transient failure may be re-sent up to the run's declared ``provider_retries``
(default 0), each retry logged as ``provider_retry`` and charged to the budget.
Response: a JSON object (at most ``MAX_RESPONSE_BYTES``) with ``model`` and
``choices[0].message`` (role ``assistant``; ``content`` text or null;
``tool_calls`` a list of ``{id, type: "function", function: {name,
arguments}}`` with ``arguments`` a JSON string) and ``usage`` with integer
``prompt_tokens`` and ``completion_tokens``; optionally
``prompt_tokens_details.cached_tokens`` and
``completion_tokens_details.reasoning_tokens``.

Anything else (no choices, non-assistant message, tool_calls not a list,
non-JSON or oversized body, an error object instead of choices, HTTP error
status, transport failure, served model different from the requested one) is
a ``provider_error``: unscored and retained. So is a reply the provider itself
marks as failed: ``finish_reason`` ``"error"`` (transient) or any value
outside the model-terminated set (``stop``, ``tool_calls``, ``length``,
``end_turn`` and their aliases; e.g. ``content_filter``), or an ``error``
object on the choice. Such a reply is recorded as ``provider_reply_rejected``
evidence, never scored. ``finish_reason: "length"`` is the declared output
cap: the reply is the model's scored output and is flagged ``cut_off``.
What a model puts inside a well-formed tool call is the model's output and is
scored.

Capability declaration
----------------------
Every model in an executable plan declares ``capabilities``. The harness
refuses budgeted execution before sending any request when a declaration is
missing, names an unsupported protocol or format, or leaves an accounting
assumption unknown. The worst-case token bound is enforceable only when the
provider enforces ``max_tokens`` over everything it bills as output and adds
no more hidden prompt tokens than the declared per-call overhead. The bound
is a token bound under those declared assumptions; it is not a universal
monetary guarantee (prices, rounding and provider-side billing are the
operator's declared inputs).
"""
import math

PROTOCOL = "openai-chat-completions/1"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
CAPABILITY_KEYS = {"protocol", "tool_calling", "usage", "max_tokens_enforced", "reasoning_tokens",
                   "max_tokens_covers_reasoning", "cached_input", "hidden_prompt_tokens_max",
                   "served_model_rule", "accepted_served_models"}
REASONING = ("none", "included_in_completion_tokens", "separate_field")
CACHED = ("none", "reported_in_prompt_tokens_details")
SERVED_RULES = ("exact", "exact-or-dated")


class CapabilityError(ValueError):
    """The declared provider cannot be run under this harness's contract or budget."""


def validate_capabilities(model, capabilities, overhead_tokens):
    """Return a normalized capability record or raise CapabilityError (before any request)."""
    name = model.get("model") if isinstance(model, dict) else model
    if not isinstance(capabilities, dict):
        raise CapabilityError(f"{name}: declare provider capabilities (see harness/agent/provider_contract.py)")
    unknown = set(capabilities) - CAPABILITY_KEYS
    if unknown:
        raise CapabilityError(f"{name}: unknown capability fields {sorted(unknown)}")
    if capabilities.get("protocol") != PROTOCOL:
        raise CapabilityError(f"{name}: only protocol {PROTOCOL!r} is supported")
    if capabilities.get("tool_calling") != "openai-functions":
        raise CapabilityError(f"{name}: tool_calling must be 'openai-functions' (JSON-string arguments)")
    if capabilities.get("usage") != "prompt_completion_tokens":
        raise CapabilityError(f"{name}: the provider must report prompt_tokens and completion_tokens")
    if capabilities.get("max_tokens_enforced") is not True:
        raise CapabilityError(f"{name}: max_tokens must be enforced by the provider for a defensible bound")
    reasoning = capabilities.get("reasoning_tokens")
    if reasoning not in REASONING:
        raise CapabilityError(f"{name}: reasoning_tokens must be one of {REASONING} (unknown is refused)")
    if reasoning == "separate_field" and capabilities.get("max_tokens_covers_reasoning") is not True:
        raise CapabilityError(f"{name}: reasoning billed outside completion_tokens and not limited by max_tokens "
                              "has no output bound; refused")
    if capabilities.get("cached_input") not in CACHED:
        raise CapabilityError(f"{name}: cached_input must be one of {CACHED} (unknown is refused)")
    hidden = capabilities.get("hidden_prompt_tokens_max")
    if isinstance(hidden, bool) or not isinstance(hidden, int) or not 0 <= hidden <= overhead_tokens:
        raise CapabilityError(f"{name}: hidden_prompt_tokens_max must be a known integer within the declared "
                              f"per-call overhead ({overhead_tokens})")
    rule = capabilities.get("served_model_rule", "exact-or-dated")
    if rule not in SERVED_RULES:
        raise CapabilityError(f"{name}: served_model_rule must be one of {SERVED_RULES}")
    accepted = capabilities.get("accepted_served_models", [])
    if not isinstance(accepted, list) or not all(isinstance(a, str) and a for a in accepted):
        raise CapabilityError(f"{name}: accepted_served_models must be a list of model ids")
    return {**capabilities, "served_model_rule": rule, "accepted_served_models": accepted}


def served_model_ok(requested, served, rule="exact-or-dated", accepted=()):
    """True when the server-reported model is the one that was selected (never a silent substitute)."""
    if not isinstance(served, str) or not served:
        return False
    if served == requested or served in accepted:
        return True
    if rule == "exact-or-dated" and served.startswith(requested + "-"):
        suffix = served[len(requested) + 1:]
        return suffix.replace("-", "").isdigit()  # e.g. 2026-08-06 or 0806 snapshots only
    return False


def billed_tokens(usage, capabilities):
    """(input, cached_input, output) billed tokens, or None when usage is unusable."""
    if not isinstance(usage, dict):
        return None
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (prompt, completion)):
        return None
    cached = 0
    if (capabilities or {}).get("cached_input") == "reported_in_prompt_tokens_details":
        details = usage.get("prompt_tokens_details") or {}
        cached = details.get("cached_tokens", 0) if isinstance(details, dict) else None
        if isinstance(cached, bool) or not isinstance(cached, int) or not 0 <= cached <= prompt:
            return None
    output = completion
    if (capabilities or {}).get("reasoning_tokens") == "separate_field":
        details = usage.get("completion_tokens_details") or {}
        reasoning = details.get("reasoning_tokens", 0) if isinstance(details, dict) else None
        if isinstance(reasoning, bool) or not isinstance(reasoning, int) or reasoning < 0:
            return None
        output += reasoning
    return prompt, cached, output


def cost_usd(price, tokens_in, cached, tokens_out):
    """Observed cost from explicit per-million prices; cached input at its own price if declared."""
    if price is None:
        return 0.0
    cached_price = price.get("cached_input_per_mtok", price["input_per_mtok"])
    value = ((tokens_in - cached) * price["input_per_mtok"] + cached * cached_price
             + tokens_out * price["output_per_mtok"]) / 1e6
    if not math.isfinite(value):
        raise ValueError("non-finite cost")
    return value
