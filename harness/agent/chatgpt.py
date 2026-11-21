"""ChatGPT plan usage provider: protocol "chatgpt-plan-responses/1".

Requests go to ``POST https://api.openai.com/v1/responses`` with the access
token of a ``ChatGPTSession`` (harness/agent/chatgpt_auth.py), as documented
for Sign in with ChatGPT plan usage (checked 2026-11-07):

- ``store: false`` and ``stream: true``; the full history is sent each call.
- No ``system`` items: the harness system prompt becomes ``instructions``.
- Function tools are grouped in one namespace (``NAMESPACE``).
- ``temperature`` and ``max_output_tokens`` are unsupported and never sent,
  so this provider cannot enforce a per-call output bound (see
  docs/PROVIDERS.md).

The loop keeps speaking Chat Completions; this adapter translates each call
both ways. Reasoning items the model returns are replayed (encrypted) on the
next request of the same attempt, the way a stateless Responses client must,
and are kept only in this object, never in traces. One HTTP request per
model call; failures are ``ProviderError`` (unscored) with only the status
and a machine-readable error code kept.
"""
import http.client
import json
import time
import urllib.error
import urllib.request

from harness.agent.chatgpt_auth import RESOURCE, USER_AGENT, AuthError, safe_code
from harness.agent.provider_contract import MAX_RESPONSE_BYTES, served_model_ok
from harness.agent.providers import (QUOTA_WAIT_S, TRANSIENT_HTTP, ProviderError, ProviderReplyError,
                                     _rate_limit_headers, _usage_subset, classify_finish)

PROTOCOL = "chatgpt-plan-responses/1"
RESPONSES_URL = RESOURCE + "/responses"
NAMESPACE = "functions"
NAMESPACE_DESCRIPTION = "Tools available in this conversation."
TOOL_CHOICE = "auto"
REASONING_EFFORTS = (None, "low", "medium", "high")
TERMINAL = ("response.completed", "response.incomplete", "response.failed", "error")
USAGE_LIMIT = "subscription_sharing_usage_limit_exceeded"
TRANSIENT_CODES = frozenset({"subscription_sharing_usage_unavailable", "subscription_sharing_user_unavailable",
                             "server_error", "rate_limit_exceeded"})
MAX_ERROR_BODY = 64 * 1024


def _reject_nonfinite(value):
    raise ValueError("Provider JSON contains a non-finite number")


def _failure(code, status=None, retry_after=None, reset_s=None):
    """ProviderError for a server-reported failure; transient only when a retry can help."""
    wait = retry_after if retry_after is not None else reset_s
    where = f"HTTP {status}, " if status is not None else ""
    if code == USAGE_LIMIT:
        return ProviderError(f"ChatGPT plan usage limit reached ({where}{code}); "
                             "see ChatGPT Settings > Usage", transient=False, http_status=status,
                             retry_after_s=retry_after, rate_limit_reset_s=reset_s)
    if status == 429 and wait is not None and wait > QUOTA_WAIT_S:
        return ProviderError(f"ChatGPT request failed ({where}{code or 'no code'}, "
                             f"quota resets in {wait // 60} min)", transient=False, http_status=status,
                             retry_after_s=retry_after, rate_limit_reset_s=reset_s)
    transient = code in TRANSIENT_CODES or (code is None and status in TRANSIENT_HTTP)
    return ProviderError(f"ChatGPT request failed ({where}{code or 'no code'})", transient=transient,
                         http_status=status, retry_after_s=retry_after, rate_limit_reset_s=reset_s)


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    return ""


def to_responses_tools(tools):
    functions = []
    for tool in tools:
        spec = tool.get("function") if isinstance(tool, dict) and tool.get("type") == "function" else None
        if not isinstance(spec, dict) or not isinstance(spec.get("name"), str):
            raise ValueError("harness tool schema is not a Chat Completions function")
        item = {"type": "function", "name": spec["name"], "description": spec.get("description", ""),
                "parameters": spec.get("parameters", {"type": "object", "properties": {}})}
        # Responses normalizes a function to strict mode when "strict" is omitted,
        # which makes every optional argument required. The harness schemas are
        # written for best-effort Chat Completions semantics, so keep them that way.
        item["strict"] = spec.get("strict", False)
        functions.append(item)
    return [{"type": "namespace", "name": NAMESPACE, "description": NAMESPACE_DESCRIPTION, "tools": functions}]


def _replayable(item):
    """An output item as stateless input: no server ids (store is false)."""
    kind = item.get("type")
    if kind == "reasoning":
        if not isinstance(item.get("encrypted_content"), str):
            return None
        return {"type": "reasoning", "summary": item.get("summary") if isinstance(item.get("summary"), list)
                else [], "encrypted_content": item["encrypted_content"]}
    if kind == "function_call":
        out = {"type": "function_call", "call_id": item.get("call_id"), "name": item.get("name"),
               "arguments": item.get("arguments")}
        if isinstance(item.get("namespace"), str):
            out["namespace"] = item["namespace"]
        return out
    if kind == "message":
        text = _text(item.get("content"))
        return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
    return None


class ChatGPTProvider:
    """Responses adapter for a signed-in ChatGPT session. No task files or verifier data enter this class."""

    def __init__(self, model, session, reasoning_effort=None, served_model_rule="exact-or-dated",
                 accepted_served_models=(), require_served_model=False):
        if not isinstance(model, str) or not model.strip():
            raise ValueError("chatgpt model must be an explicit model slug")
        if reasoning_effort not in REASONING_EFFORTS:
            raise ValueError("reasoning_effort must be low, medium or high")
        self.model = model
        self.session = session
        self.reasoning_effort = reasoning_effort
        self.served_model_rule = served_model_rule
        self.accepted_served_models = tuple(accepted_served_models)
        self.require_served_model = require_served_model
        self.served_model = None
        # call ids of one reply -> that reply's output items, for stateless replay.
        self._turns = {}

    def describe(self):
        # Nothing account-specific: no token, client id, host id or account.
        return {"provider": "chatgpt", "protocol": PROTOCOL, "base_url_host": "api.openai.com",
                "base_url_port": None, "temperature": None, "max_tokens": None,
                "tool_choice": TOOL_CHOICE, "reasoning_effort": self.reasoning_effort, "seed": None}

    # ------------------------------------------------------------------ #
    # Chat Completions history -> Responses request
    # ------------------------------------------------------------------ #

    def to_request(self, messages, tools):
        instructions, items = [], []
        for message in messages:
            role = message.get("role") if isinstance(message, dict) else None
            if role == "system":
                instructions.append(_text(message.get("content")))
            elif role == "user":
                items.append({"type": "message", "role": "user",
                              "content": [{"type": "input_text", "text": _text(message.get("content"))}]})
            elif role == "assistant":
                items.extend(self._assistant_items(message))
            elif role == "tool":
                content = message.get("content")
                items.append({"type": "function_call_output", "call_id": message.get("tool_call_id"),
                              "output": content if isinstance(content, str) else json.dumps(content)})
            else:
                raise ValueError(f"unsupported message role {role!r}")
        payload = {"model": self.model, "instructions": "\n\n".join(instructions), "input": items,
                   "tools": to_responses_tools(tools), "tool_choice": TOOL_CHOICE,
                   "store": False, "stream": True, "include": ["reasoning.encrypted_content"]}
        if self.reasoning_effort is not None:
            payload["reasoning"] = {"effort": self.reasoning_effort}
        return payload

    def _assistant_items(self, message):
        calls = message.get("tool_calls") or []
        key = tuple(c.get("id") for c in calls if isinstance(c, dict))
        if key and key in self._turns:
            return list(self._turns[key])
        items = []
        text = _text(message.get("content"))
        if text:
            items.append({"type": "message", "role": "assistant",
                          "content": [{"type": "output_text", "text": text}]})
        for call in calls:
            function = call.get("function") if isinstance(call, dict) else None
            function = function if isinstance(function, dict) else {}
            items.append({"type": "function_call", "call_id": call.get("id") if isinstance(call, dict) else None,
                          "name": function.get("name"), "arguments": function.get("arguments"),
                          "namespace": NAMESPACE})
        return items

    # ------------------------------------------------------------------ #
    # Responses output -> Chat Completions assistant message
    # ------------------------------------------------------------------ #

    def from_response(self, response, finish=None):
        output = response.get("output")
        if not isinstance(output, list):
            raise ProviderError("Provider response has no output list")
        texts, calls, replay = [], [], []
        for item in output:
            if not isinstance(item, dict):
                raise ProviderError("Provider output item is not an object")
            kind = item.get("type")
            if kind == "message":
                for part in item.get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "output_text" \
                            and isinstance(part.get("text"), str):
                        texts.append(part["text"])
                    elif isinstance(part, dict) and part.get("type") == "refusal" \
                            and isinstance(part.get("refusal"), str):
                        texts.append(part["refusal"])
            elif kind == "function_call":
                if not isinstance(item.get("call_id"), str) or not isinstance(item.get("name"), str) \
                        or not isinstance(item.get("arguments"), str):
                    raise ProviderError("Provider function_call item is malformed")
                calls.append({"id": item["call_id"], "type": "function",
                              "function": {"name": item["name"], "arguments": item["arguments"]}})
            elif kind != "reasoning":
                raise ProviderError("Provider returned an unsupported output item type")
            converted = _replayable(item)
            if converted is not None:
                replay.append(converted)
        message = {"role": "assistant", "content": "".join(texts) if texts else (None if calls else "")}
        if calls:
            message["tool_calls"] = calls
            self._turns[tuple(c["id"] for c in calls)] = replay
        usage = response.get("usage") if isinstance(response.get("usage"), dict) else {}
        chat_usage = {"prompt_tokens": usage.get("input_tokens"), "completion_tokens": usage.get("output_tokens"),
                      "total_tokens": usage.get("total_tokens"),
                      "prompt_tokens_details": {"cached_tokens": (usage.get("input_tokens_details") or {})
                                                .get("cached_tokens")}
                      if isinstance(usage.get("input_tokens_details"), dict) else None,
                      "completion_tokens_details": {"reasoning_tokens": (usage.get("output_tokens_details") or {})
                                                    .get("reasoning_tokens")}
                      if isinstance(usage.get("output_tokens_details"), dict) else None,
                      "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")}
        tokens = _usage_subset(chat_usage) if usage else None
        if tokens is not None and "total_tokens" not in tokens \
                and {"prompt_tokens", "completion_tokens"} <= set(tokens):
            tokens["total_tokens"] = tokens["prompt_tokens"] + tokens["completion_tokens"]
        if tokens is not None:
            tokens["finish_reason"] = finish or ("tool_calls" if calls else "stop")
        return message, tokens

    # ------------------------------------------------------------------ #
    # HTTP + server-sent events
    # ------------------------------------------------------------------ #

    def complete(self, messages, tools, timeout):
        deadline = time.monotonic() + timeout
        payload = self.to_request(messages, tools)
        try:
            token = self.session.access_token()
        except AuthError as exc:
            raise ProviderError(f"ChatGPT session unavailable: {exc}", transient=exc.transient) from None
        request = urllib.request.Request(RESPONSES_URL, data=json.dumps(payload).encode("ascii"), headers={
            "Content-Type": "application/json", "Accept": "text/event-stream", "User-Agent": USER_AGENT,
            "Authorization": "Bearer " + token})
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProviderError("Provider call deadline expired before sending request", transient=True)
        try:
            with urllib.request.urlopen(request, timeout=remaining) as response:
                event = self._read_stream(response, deadline)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read(MAX_ERROR_BODY)
                body = json.loads(raw.decode("utf-8"))
            except (OSError, ValueError, UnicodeDecodeError, RecursionError):
                body = None
            error = body.get("error") if isinstance(body, dict) else None
            code = safe_code(error.get("code")) if isinstance(error, dict) else None
            retry_after, reset_s = _rate_limit_headers(getattr(exc, "headers", None))
            raise _failure(code, exc.code, retry_after, reset_s) from None
        except (OSError, http.client.HTTPException) as exc:
            raise ProviderError(f"Provider request failed ({type(exc).__name__})", transient=True) from None
        except (ValueError, RecursionError) as exc:
            raise ProviderError(f"Provider request failed ({type(exc).__name__})", transient=False) from None
        kind = event.get("type")
        if kind == "error":
            error = event.get("error") if isinstance(event.get("error"), dict) else event
            raise _failure(safe_code(error.get("code")))
        body = event.get("response")
        if not isinstance(body, dict):
            raise ProviderError("Provider terminal event has no response object")
        if kind == "response.failed":
            error = body.get("error") if isinstance(body.get("error"), dict) else {}
            raise _failure(safe_code(error.get("code")))
        finish = None
        if kind == "response.incomplete":
            reason = (body.get("incomplete_details") or {}).get("reason") \
                if isinstance(body.get("incomplete_details"), dict) else None
            finish = {"max_output_tokens": "length", "content_filter": "content_filter"}.get(reason, "incomplete")
        served = body.get("model") if isinstance(body.get("model"), str) else None
        if served is not None:
            self.served_model = served
        if served is None and self.require_served_model:
            raise ProviderError("Provider did not report the served model")
        if served is not None and not served_model_ok(self.model, served, self.served_model_rule,
                                                      self.accepted_served_models):
            raise ProviderError("Provider served a different model than the one selected")
        message, tokens = self.from_response(body, finish)
        rejected = classify_finish(finish, body)
        if rejected is not None:
            raise ProviderReplyError(rejected[0], message, tokens, finish if isinstance(finish, str) else None,
                                     rejected[1])
        return message, tokens

    @staticmethod
    def _read_stream(response, deadline):
        """Retain completed output items when a terminal envelope omits them.

        Only finalized items are used, in output_index order. Deltas are never
        guessed into tool calls, and an unsuccessful terminal event stays failed.
        """
        total, data = 0, []
        completed, started = {}, set()

        def flush():
            if not data:
                return None
            text = b"\n".join(data).decode("utf-8")
            data.clear()
            if text.strip() == "[DONE]":
                return None
            event = json.loads(text, parse_constant=_reject_nonfinite)
            if not isinstance(event, dict):
                return None
            kind = event.get("type")
            if kind in ("response.output_item.added", "response.output_item.done"):
                index, item = event.get("output_index"), event.get("item")
                if type(index) is not int or index < 0 or not isinstance(item, dict):
                    raise ProviderError("Provider streamed a malformed output item")
                started.add(index)
                if kind == "response.output_item.done":
                    if index in completed and completed[index] != item:
                        raise ProviderError("Provider streamed conflicting completed output items")
                    completed[index] = item
            if kind in TERMINAL:
                body = event.get("response")
                if kind == "response.completed" and isinstance(body, dict):
                    output = body.get("output")
                    if (output == [] or output is None) and started:
                        if started != set(completed) or sorted(completed) != list(range(len(completed))):
                            raise ProviderError("Provider stream has unfinished or missing output items", transient=True)
                        body["output"] = [completed[i] for i in range(len(completed))]
                    elif isinstance(output, list) and len(output) < len(completed):
                        raise ProviderError("Provider terminal output omits streamed items", transient=True)
                return event
            return None

        while True:
            if time.monotonic() > deadline:
                raise ProviderError("Provider stream exceeded the call timeout", transient=True)
            line = response.readline(MAX_RESPONSE_BYTES + 1 - total)
            if not line:
                break
            total += len(line)
            if total > MAX_RESPONSE_BYTES:
                raise ProviderError("Provider response exceeds the size limit")
            line = line.rstrip(b"\r\n")
            if not line:
                event = flush()
                if event is not None:
                    return event
                continue
            if line.startswith(b":"):
                continue
            field, _, value = line.partition(b":")
            if field == b"data":
                data.append(value[1:] if value.startswith(b" ") else value)
        event = flush()
        if event is not None:
            return event
        raise ProviderError("Provider stream ended before the response completed", transient=True)
