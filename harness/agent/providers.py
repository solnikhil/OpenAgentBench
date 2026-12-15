import email.utils
import http.client
import json
import os
import threading
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from harness import redact
from harness.agent.provider_contract import MAX_RESPONSE_BYTES, PROTOCOL, served_model_ok


class ProviderError(RuntimeError):
    """A failed model request. transient: the same request may succeed if retried
    (rate limit, server overload, dropped connection), never a model output."""
    def __init__(self, message="", transient=False, http_status=None,
                 retry_after_s=None, rate_limit_reset_s=None, rate_limit=None):
        super().__init__(message)
        self.transient = transient
        self.http_status = http_status
        self.retry_after_s = retry_after_s
        self.rate_limit_reset_s = rate_limit_reset_s
        # x-ratelimit-* counts of the failed response (parse_rate_limit_headers), or None.
        self.rate_limit = rate_limit


class ProviderReplyError(ProviderError):
    """A reply arrived, but the provider itself marked it as failed.

    Raised for ``finish_reason: "error"`` (the serving stack aborted the
    generation), a non-standard finish reason such as ``content_filter``, or
    an in-band ``error`` object on the choice. The reply is never the model's
    decision: it is unscored like any provider_error, but the loop records it
    (``provider_reply_rejected`` in the trace, ``rejected_replies`` in the
    summary) so the evidence is retained. ``message`` and ``usage`` are the
    parsed assistant message and the integer usage subset; nothing else of
    the provider body is kept.
    """
    def __init__(self, message_text, reply, usage, finish_reason, transient):
        super().__init__(message_text, transient=transient)
        self.reply = reply
        self.usage = usage
        self.finish_reason = finish_reason


# Finish reasons that describe a model-terminated generation. "length" is the
# declared output cap (a scored, flagged truncation); None means the server
# did not say. Anything else is the provider's verdict, not the model's.
MODEL_FINISH_REASONS = frozenset({"stop", "tool_calls", "function_call", "length", "end_turn", "stop_sequence",
                                  "max_tokens", "tool_use", None})
# A provider-aborted generation: retrying the same request may succeed.
TRANSIENT_FINISH_REASONS = frozenset({"error"})


def classify_finish(finish, choice):
    """None if the reply is a model output; else (detail, transient) for a ProviderReplyError."""
    if isinstance(choice, dict) and choice.get("error") is not None:
        return "Provider reported an error inside the reply", True
    if finish in MODEL_FINISH_REASONS:
        return None
    if not isinstance(finish, str):
        return "Provider reply has a non-text finish_reason", False
    label = finish if len(finish) <= 40 and finish.replace("_", "").isalnum() else "unrecognized"
    return f"Provider reply finished with finish_reason {label!r}", finish in TRANSIENT_FINISH_REASONS


# HTTP statuses worth retrying: request timeout, rate limiting, server-side failures.
TRANSIENT_HTTP = frozenset({408, 409, 425, 429, 500, 502, 503, 504})
# A rate limit that resets later than this is a spent quota, not a transient failure.
QUOTA_WAIT_S = 600


def _parse_retry_after(value, now):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    try:
        dt = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        from datetime import timezone
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, int(dt.timestamp() - now))


def _rate_limit_headers(headers, now=None):
    """Return (retry_after_s, rate_limit_reset_s) parsed from HTTP headers."""
    import time
    if headers is None:
        return None, None
    now = time.time() if now is None else now
    retry_after = _parse_retry_after(headers.get("Retry-After"), now)
    reset_s = None
    reset = headers.get("X-RateLimit-Reset")
    if isinstance(reset, str) and reset.strip().isdigit():
        value = int(reset.strip())
        value = value / 1000 if value > 10 ** 11 else value  # milliseconds or seconds since the epoch
        reset_s = max(0, int(value - now))
    return retry_after, reset_s


# Meta Model API (and OpenAI-style) per-window quota headers. Only these
# integer counts are kept; they carry no request data or secrets.
RATE_LIMIT_HEADERS = {
    "limit_requests": "x-ratelimit-limit-requests",
    "remaining_requests": "x-ratelimit-remaining-requests",
    "limit_tokens": "x-ratelimit-limit-tokens",
    "remaining_tokens": "x-ratelimit-remaining-tokens",
}
_MAX_HEADER_COUNT = 10 ** 15


def _header_value(headers, name):
    getter = getattr(headers, "get", None)
    value = getter(name) if callable(getter) else None
    if value is None:
        items = getattr(headers, "items", None)
        if callable(items):
            lowered = name.lower()
            for key, candidate in items():
                if isinstance(key, str) and key.lower() == lowered:
                    return candidate
    return value


def _header_count(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
    else:
        return None
    return number if 0 <= number <= _MAX_HEADER_COUNT else None


def parse_rate_limit_headers(headers):
    """The four x-ratelimit-* counts as a dict, or None when none is usable.

    Lookup is case-insensitive. Malformed values count as absent; a
    remaining count above its limit is clamped to the limit.
    """
    if headers is None:
        return None
    snapshot = {key: _header_count(_header_value(headers, name)) for key, name in RATE_LIMIT_HEADERS.items()}
    if all(value is None for value in snapshot.values()):
        return None
    for kind in ("requests", "tokens"):
        limit, remaining = snapshot["limit_" + kind], snapshot["remaining_" + kind]
        if limit is not None and remaining is not None and remaining > limit:
            snapshot["remaining_" + kind] = limit
    return snapshot


def _limit_reset_seconds(headers, now=None):
    """Seconds until a rate limit resets, from Retry-After (delta or HTTP-date) or X-RateLimit-Reset; None if absent."""
    retry_after, reset_s = _rate_limit_headers(headers, now=now)
    if retry_after is not None:
        return retry_after
    return reset_s


TEMPERATURE = 0
MAX_TOKENS = 4096
TOOL_CHOICE = "auto"


def _reject_nonfinite(value):
    raise ValueError("Provider JSON contains a non-finite number")

# Everything that can go wrong between sending the request and holding a
# parsed body: transport (URLError, HTTPError, TimeoutError and
# ConnectionResetError are all OSError), protocol (http.client), and a body
# that is not JSON (JSONDecodeError and UnicodeDecodeError are ValueError;
# absurd nesting is RecursionError).
_TRANSPORT_ERRORS = (OSError, http.client.HTTPException, ValueError, RecursionError)


def parse_chat_completion(body):
    """Return (assistant_message, usage, served_model) or raise ProviderError.

    Only the response *shape* is checked here. What the model put inside a
    well-formed tool call (missing function or name, odd ids, bad arguments)
    is the model's output: the loop logs it as an invalid call and scores it.
    """
    if not isinstance(body, dict):
        raise ProviderError("Provider response is not a JSON object")
    if body.get("error") is not None and not body.get("choices"):
        # An HTTP 200 carrying only an error object (seen on routers): never a reply.
        raise ProviderError("Provider response is an error object", transient=True)
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderError("Provider response has no choices")
    choice = choices[0]
    if not isinstance(choice, dict):
        raise ProviderError("Provider response choice is not an object")
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise ProviderError("Provider response has no assistant message")
    tool_calls = message.get("tool_calls")
    if tool_calls is not None and not isinstance(tool_calls, list):
        raise ProviderError("Provider response tool_calls is not a list")
    content = message.get("content")
    if content is not None and not isinstance(content, (str, list)):
        raise ProviderError("Provider response content is not text")
    usage = body.get("usage")
    served = body.get("model")
    return message, usage if isinstance(usage, dict) else None, \
        served if isinstance(served, str) else None


META_EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")


class LocalProvider:
    """Chat Completions adapter (provider_contract.PROTOCOL). No task files or verifier data enter this class."""
    def __init__(self, model, base_url=None, max_tokens=MAX_TOKENS, api_key_env="OPENAGENTBENCH_API_KEY",
                 served_model_rule="exact-or-dated", accepted_served_models=(), require_served_model=False,
                 reasoning_effort=None, seed=None):
        self.model = model
        self.base_url = (base_url or os.environ.get(
            "OPENAGENTBENCH_BASE_URL", "http://127.0.0.1:8080/v1")).rstrip("/")
        self.meta_api = self.base_url == "https://api.meta.ai/v1"
        if self.meta_api and reasoning_effort is not None and reasoning_effort not in META_EFFORTS:
            raise ValueError("unsupported Meta reasoning_effort")
        if not self.meta_api and reasoning_effort not in (None, "low", "medium", "high"):
            raise ValueError("reasoning_effort must be low, medium or high")
        if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
            raise ValueError("seed must be an integer or None")
        self.reasoning_effort = reasoning_effort
        self.seed = seed
        self.served_model_rule = served_model_rule
        self.accepted_served_models = tuple(accepted_served_models)
        self.require_served_model = require_served_model
        if not isinstance(api_key_env, str) or not api_key_env.isidentifier():
            raise ValueError("api_key_env must name an environment variable")
        # Only the variable's name is kept; the key is read per request and never stored.
        self.api_key_env = api_key_env
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
            raise ValueError("max_tokens must be a positive integer")
        # Sent with every request; a budget's worst-case output bound.
        self.max_tokens = max_tokens
        parts = urlsplit(self.base_url)
        # Paths and queries of private endpoints often carry deployment or
        # tenant identifiers: they are registered so no artifact contains them.
        redact.register(parts.path if parts.path not in ("", "/", "/v1") else None,
                        parts.query or None, parts.username, parts.password)
        # Name the server reported it actually served; filled after the first
        # reply. Stays None if the server omits it. Best-effort evidence only.
        self.served_model = None
        # x-ratelimit-* counts of this thread's latest response (see
        # last_rate_limit). Read only by the opt-in harness.agent.ratelimit;
        # never sent to the model, never part of the run config.
        self._thread_state = threading.local()

    @property
    def last_rate_limit(self):
        """parse_rate_limit_headers of the latest response on this thread, or None."""
        return getattr(self._thread_state, "rate_limit", None)

    def describe(self):
        # Only host and port of base_url are recorded, never paths, API keys or headers.
        parts = urlsplit(self.base_url)
        try:
            port = parts.port
        except ValueError:
            port = None
        return {"provider": "local", "protocol": PROTOCOL, "base_url_host": parts.hostname,
                "base_url_port": port, "temperature": TEMPERATURE, "max_tokens": self.max_tokens,
                "tool_choice": TOOL_CHOICE, "reasoning_effort": self.reasoning_effort,
                "seed": self.seed}

    def complete(self, messages, tools, timeout):
        payload = {"model": self.model, "messages": messages, "tools": tools,
                   "tool_choice": TOOL_CHOICE, "temperature": TEMPERATURE, "max_tokens": self.max_tokens}
        if self.meta_api and self.reasoning_effort is not None:
            payload["reasoning_effort"] = self.reasoning_effort
        elif self.reasoning_effort is not None:
            payload["reasoning"] = {"effort": self.reasoning_effort}
        if self.seed is not None:
            payload["seed"] = self.seed
        # ensure_ascii (the default) escapes any lone surrogate a model wrote
        # earlier in the conversation, so encoding the request cannot fail.
        key = os.environ.get(self.api_key_env, "local")
        redact.register(key if key != "local" else None)
        request = urllib.request.Request(self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("ascii"), headers={
                "Content-Type": "application/json", "Authorization": "Bearer " + key})
        self._thread_state.rate_limit = None
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                headers = getattr(response, "headers", None)
                self._thread_state.rate_limit = parse_rate_limit_headers(headers)
                declared = headers.get("Content-Length") if headers is not None else None
                if isinstance(declared, str) and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
                    raise ProviderError("Provider response exceeds the size limit")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ProviderError("Provider response exceeds the size limit")
            body = json.loads(raw.decode("utf-8"), parse_constant=_reject_nonfinite)
        except urllib.error.HTTPError as exc:
            # Status code only: provider error bodies may echo request data.
            retry_after, reset_s = _rate_limit_headers(getattr(exc, "headers", None))
            rate_limit = parse_rate_limit_headers(getattr(exc, "headers", None))
            self._thread_state.rate_limit = rate_limit
            wait = retry_after if retry_after is not None else reset_s
            if exc.code == 429 and wait is not None and wait > QUOTA_WAIT_S:
                # A quota that resets far in the future (e.g. a daily cap) is not worth retrying.
                raise ProviderError(f"Provider request failed (HTTP 429, quota resets in {wait // 60} min)",
                                    transient=False, http_status=exc.code,
                                    retry_after_s=retry_after, rate_limit_reset_s=reset_s,
                                    rate_limit=rate_limit) from None
            raise ProviderError(f"Provider request failed (HTTP {exc.code})",
                                transient=exc.code in TRANSIENT_HTTP, http_status=exc.code,
                                retry_after_s=retry_after, rate_limit_reset_s=reset_s,
                                rate_limit=rate_limit) from None
        except _TRANSPORT_ERRORS as exc:
            # Do not persist headers, keys or provider response bodies. A broken
            # connection or timeout is transient; a body that is not JSON is not.
            transient = isinstance(exc, (OSError, http.client.HTTPException))
            raise ProviderError(f"Provider request failed ({type(exc).__name__})", transient=transient) from None
        message, usage, served = parse_chat_completion(body)
        # Record only the model name the server reports, not the body.
        if served is not None:
            self.served_model = served
        if served is None and self.require_served_model:
            raise ProviderError("Provider did not report the served model")
        if served is not None and not served_model_ok(self.model, served, self.served_model_rule,
                                                      self.accepted_served_models):
            # Never score a substitute for an explicitly selected model.
            raise ProviderError("Provider served a different model than the one selected")
        tokens = _usage_subset(usage)
        choice = body["choices"][0]
        finish = choice.get("finish_reason")
        if tokens is not None and isinstance(finish, str) and len(finish) <= 40:
            # Kept so a reply cut off at max_tokens ("length") is visible, not a silent empty answer.
            tokens["finish_reason"] = finish
        if tokens is not None and served is not None and len(served) <= 200:
            tokens["served_model"] = served
        upstream = body.get("provider")
        if tokens is not None and isinstance(upstream, str) and 0 < len(upstream) <= 80:
            # A router's upstream serving provider (OpenRouter "provider"); provenance only.
            tokens["served_provider"] = upstream
        rejected = classify_finish(finish, choice)
        if rejected is not None:
            raise ProviderReplyError(rejected[0], message, tokens, finish if isinstance(finish, str) else None,
                                     rejected[1])
        return message, tokens


def _usage_subset(usage):
    """Integer token counts only; nothing else from the provider body is kept."""
    if not isinstance(usage, dict):
        return None
    keep = {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(usage.get(k), int) and not isinstance(usage.get(k), bool)}
    for group, field in (("prompt_tokens_details", "cached_tokens"),
                         ("completion_tokens_details", "reasoning_tokens")):
        value = (usage.get(group) or {}).get(field) if isinstance(usage.get(group), dict) else None
        if isinstance(value, int) and not isinstance(value, bool):
            keep[group] = {field: value}
    for key in ("input_tokens", "output_tokens"):
        if isinstance(usage.get(key), int) and not isinstance(usage.get(key), bool):
            keep[key] = usage[key]
    if "total_tokens" not in keep:
        tokens_in = keep.get("prompt_tokens", keep.get("input_tokens"))
        tokens_out = keep.get("completion_tokens", keep.get("output_tokens"))
        if tokens_in is not None and tokens_out is not None:
            keep["total_tokens"] = tokens_in + tokens_out
    return keep


class ReferenceProvider:
    """Fixture replay for harness validation only. Never a model benchmark."""
    def __init__(self, plan):
        self.plan = iter(plan)
        self.step = 0
        self.served_model = None

    def describe(self):
        return {"provider": "mock:reference"}

    def complete(self, messages, tools, timeout):
        self.step += 1
        action = next(self.plan)
        if "final" in action:
            return {"role": "assistant", "content": action["final"]}, None
        return {"role": "assistant", "content": None, "tool_calls": [{
            "id": f"reference-{self.step}", "type": "function", "function": {
                "name": action["tool"], "arguments": json.dumps(action["args"])}}]}, None
