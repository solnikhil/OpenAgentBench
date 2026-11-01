import http.client
import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlsplit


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
    """Chat Completions adapter. No task files or verifier data enter this class."""
    def __init__(self, model, base_url=None, max_tokens=MAX_TOKENS, api_key_env="OPENAGENTBENCH_API_KEY"):
        self.model = model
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
        # Name the server reported it actually served; filled after the first
        # reply. Stays None if the server omits it. Best-effort evidence only.
        self.served_model = None

    def describe(self):
        # Only the host of base_url is recorded, never the API key or headers.
        return {"provider": "local", "base_url_host": urlsplit(self.base_url).hostname,
                "temperature": TEMPERATURE, "max_tokens": self.max_tokens,
                "tool_choice": TOOL_CHOICE}

    def complete(self, messages, tools, timeout):
        payload = {"model": self.model, "messages": messages, "tools": tools,
                   "tool_choice": TOOL_CHOICE, "temperature": TEMPERATURE, "max_tokens": self.max_tokens}
        # ensure_ascii (the default) escapes any lone surrogate a model wrote
        # earlier in the conversation, so encoding the request cannot fail.
        request = urllib.request.Request(self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("ascii"), headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + os.environ.get(self.api_key_env, "local")})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.load(response, parse_constant=_reject_nonfinite)
        except _TRANSPORT_ERRORS as exc:
            # Do not persist headers, keys or provider response bodies.
            raise ProviderError(f"Provider request failed ({type(exc).__name__})") from exc
        message, usage, served = parse_chat_completion(body)
        # Record only the model name the server reports, not the body.
        if served is not None:
            self.served_model = served
        return message, usage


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
