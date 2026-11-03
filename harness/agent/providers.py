import http.client
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from harness import redact
from harness.agent.provider_contract import MAX_RESPONSE_BYTES, PROTOCOL, served_model_ok


class ProviderError(RuntimeError):
    pass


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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not forward an OpenRouter bearer token to another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_chat_completion(body):
    """Return (assistant_message, usage, served_model) or raise ProviderError.

    Only the response *shape* is checked here. What the model put inside a
    well-formed tool call (missing function or name, odd ids, bad arguments)
    is the model's output: the loop logs it as an invalid call and scores it.
    """
    if not isinstance(body, dict):
        raise ProviderError("Provider response is not a JSON object")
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


class LocalProvider:
    """Chat Completions adapter (provider_contract.PROTOCOL). No task files or verifier data enter this class."""
    def __init__(self, model, base_url=None, max_tokens=MAX_TOKENS, api_key_env="OPENAGENTBENCH_API_KEY",
                 served_model_rule="exact-or-dated", accepted_served_models=(), require_served_model=False,
                 openrouter_provider=None):
        self.model = model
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
        self.base_url = (base_url or os.environ.get(
            "OPENAGENTBENCH_BASE_URL", "http://127.0.0.1:8080/v1")).rstrip("/")
        parts = urlsplit(self.base_url)
        # Paths and queries of private endpoints often carry deployment or
        # tenant identifiers: they are registered so no artifact contains them.
        redact.register(parts.path if parts.path not in ("", "/", "/v1") else None,
                        parts.query or None, parts.username, parts.password)
        # Name the server reported it actually served; filled after the first
        # reply. Stays None if the server omits it. Best-effort evidence only.
        self._is_openrouter = parts.hostname in {"openrouter.ai", "eu.openrouter.ai"}
        if self._is_openrouter and parts.scheme != "https":
            raise ValueError("OpenRouter endpoints must use HTTPS")
        if openrouter_provider is not None and (not self._is_openrouter or
                not isinstance(openrouter_provider, str) or
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/._-]*", openrouter_provider)):
            raise ValueError("openrouter_provider must be a valid OpenRouter provider slug")
        self.provider_routing = None
        if self._is_openrouter:
            self.provider_routing = {"require_parameters": True, "allow_fallbacks": False}
            if openrouter_provider is not None:
                self.provider_routing["order"] = [openrouter_provider]
        self.served_model = None

    def describe(self):
        # Only the host of base_url is recorded, never the API key or headers.
        return {"provider": "openrouter" if self._is_openrouter else "local", "protocol": PROTOCOL,
                "base_url_host": urlsplit(self.base_url).hostname,
                "temperature": TEMPERATURE, "max_tokens": self.max_tokens,
                "tool_choice": TOOL_CHOICE, "provider_routing": self.provider_routing}

    def complete(self, messages, tools, timeout):
        payload = {"model": self.model, "messages": messages, "tools": tools,
                   "tool_choice": TOOL_CHOICE, "temperature": TEMPERATURE, "max_tokens": self.max_tokens}
        # ensure_ascii (the default) escapes any lone surrogate a model wrote
        # earlier in the conversation, so encoding the request cannot fail.
        key = os.environ.get(self.api_key_env)
        if self._is_openrouter:
            # Never route scored tool calls to a backend that silently ignores
            # tools, tool_choice, temperature, or the output limit.
            if not key:
                raise ProviderError(f"OpenRouter credential environment variable {self.api_key_env} is not set")
            payload["provider"] = self.provider_routing
        key = key or "local"
        redact.register(key if key != "local" else None)
        request = urllib.request.Request(self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("ascii"), headers={
                "Content-Type": "application/json", "Authorization": "Bearer " + key})
        try:
            # OpenRouter redirects must fail instead of forwarding bearer keys.
            opener = (urllib.request.build_opener(_NoRedirect()).open
                      if self._is_openrouter else urllib.request.urlopen)
            with opener(request, timeout=timeout) as response:
                headers = getattr(response, "headers", None)
                declared = headers.get("Content-Length") if headers is not None else None
                if isinstance(declared, str) and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
                    raise ProviderError("Provider response exceeds the size limit")
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ProviderError("Provider response exceeds the size limit")
            body = json.loads(raw.decode("utf-8"), parse_constant=_reject_nonfinite)
        except urllib.error.HTTPError as exc:
            # Status code only: provider error bodies may echo request data.
            raise ProviderError(f"Provider request failed (HTTP {exc.code})") from None
        except _TRANSPORT_ERRORS as exc:
            # Do not persist headers, keys or provider response bodies.
            raise ProviderError(f"Provider request failed ({type(exc).__name__})") from None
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
        return message, _usage_subset(usage)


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
