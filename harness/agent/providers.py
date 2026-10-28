import json
import os
import urllib.error
import urllib.request


class ProviderError(RuntimeError):
    pass


class LocalProvider:
    """Chat Completions adapter. No task files or verifier data enter this class."""
    def __init__(self, model, base_url=None):
        self.model = model
        self.base_url = (base_url or os.environ.get(
            "OPENAGENTBENCH_BASE_URL", "http://127.0.0.1:8080/v1")).rstrip("/")

    def complete(self, messages, tools, timeout):
        payload = {"model": self.model, "messages": messages, "tools": tools,
                   "tool_choice": "auto", "temperature": 0, "max_tokens": 4096}
        request = urllib.request.Request(self.base_url + "/chat/completions",
            data=json.dumps(payload).encode(), headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + os.environ.get("OPENAGENTBENCH_API_KEY", "local")})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.load(response)
            message = body["choices"][0]["message"]
            if not isinstance(message, dict) or message.get("role") != "assistant":
                raise ValueError("Invalid assistant message")
            return message, body.get("usage")
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError, IndexError) as exc:
            # Do not persist headers, keys or provider response bodies.
            raise ProviderError(f"Provider request failed ({type(exc).__name__})") from exc


class ReferenceProvider:
    """Fixture replay for harness validation only. Never a model benchmark."""
    def __init__(self, plan):
        self.plan = iter(plan)
        self.step = 0

    def complete(self, messages, tools, timeout):
        self.step += 1
        action = next(self.plan)
        if "final" in action:
            return {"role": "assistant", "content": action["final"]}, None
        return {"role": "assistant", "content": None, "tool_calls": [{
            "id": f"reference-{self.step}", "type": "function", "function": {
                "name": action["tool"], "arguments": json.dumps(action["args"])}}]}, None

