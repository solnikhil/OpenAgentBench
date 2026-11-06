"""Live terminal view of an attempt, for the operator only.

`run --show` prints, as the attempt runs: the exact system prompt and user
request sent to the model, the tool list, every model reply (its reasoning
when the endpoint returns it, its text and its tool calls), every tool result,
and finally the grade. Output goes to stderr so the JSON lines on stdout stay
machine-readable.

Nothing here feeds back into the run: the view receives copies of trace
events after they are recorded, and the grade is shown only after the model
has finished. Redaction of registered secrets (API keys, private endpoint
paths) applies to everything printed.
"""
import json
import os
import re
import sys
import textwrap

from harness import redact

_THINK = re.compile(r"<think(?:ing)?>(.*?)(?:</think(?:ing)?>|$)", re.S)
_STYLES = {"head": "1;36", "sys": "33", "user": "1;32", "think": "2;35", "say": "1;37",
           "call": "1;34", "result": "36", "ok": "1;32", "bad": "1;31", "dim": "2"}


def reasoning_and_text(message):
    """Split an assistant message into (reasoning, visible text).

    Endpoints expose reasoning differently: a reasoning_content or reasoning
    field (DeepSeek, vLLM, llama.cpp, OpenRouter), thinking/reasoning content
    blocks, or <think> tags inline in the text. A model that returns no
    reasoning simply shows none.
    """
    if not isinstance(message, dict):
        return "", ""
    thoughts = []
    for key in ("reasoning_content", "reasoning", "thinking"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            thoughts.append(value.strip())
    content = message.get("content")
    texts = []
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            body = block.get("thinking") or block.get("reasoning") or block.get("text") or ""
            if kind in ("thinking", "reasoning"):
                thoughts.append(str(body).strip())
            elif isinstance(body, str):
                texts.append(body)
        content = "\n".join(texts)
    text = content if isinstance(content, str) else ""
    inline = [m.strip() for m in _THINK.findall(text) if m.strip()]
    if inline:
        thoughts += inline
        text = _THINK.sub("", text)
    return "\n\n".join(t for t in thoughts if t), text.strip()


class LiveView:
    def __init__(self, stream=None, max_chars=1500, show_tools=False, color=None):
        self.stream = stream or sys.stderr
        self.max_chars = max_chars
        self.show_tools = show_tools
        if color is None:
            color = hasattr(self.stream, "isatty") and self.stream.isatty() and not os.environ.get("NO_COLOR")
        self.color = color
        self.sent = 0  # messages of the current conversation already shown
        self.step = 0

    # ----------------------------------------------------------- printing
    def _paint(self, style, text):
        return f"\033[{_STYLES[style]}m{text}\033[0m" if self.color else text

    def _out(self, text=""):
        self.stream.write(redact.scrub(text))
        self.stream.write("\n")
        self.stream.flush()

    def _block(self, label, style, text, limit=None):
        limit = self.max_chars if limit is None else limit
        if limit and len(text) > limit:
            text = text[:limit] + f"\n... [{len(text) - limit} more characters]"
        self._out(self._paint(style, label))
        for line in text.splitlines() or [""]:
            self._out(self._paint(style, "  " + line))

    def _rule(self, title):
        self._out(self._paint("head", f"\n{'=' * 8} {title} {'=' * max(4, 70 - len(title))}"))

    # ------------------------------------------------------------- events
    def __call__(self, kind, payload):
        handler = getattr(self, "_on_" + kind, None)
        if handler is not None:
            handler(payload)

    def _on_task_start(self, p):
        self._rule(f"TASK {p.get('task_id')}  model={p.get('model')}  max_steps={p.get('max_steps')}")

    def _on_session_handoff(self, p):
        self._rule(f"NEW SESSION {p.get('session')} (only the workspace and saved memory carry over)")
        self.sent = 0

    def _on_llm_request(self, p):
        messages, tools = p.get("messages") or [], p.get("tools") or []
        if self.sent > len(messages):
            self.sent = 0
        new = messages[self.sent:]
        if self.sent == 0:
            self._show_prompt(new, tools)
        else:
            for m in new:
                if m.get("role") == "user":
                    self._block("USER", "user", str(m.get("content")), limit=0)
        self.sent = len(messages)
        self.step += 1
        self._out(self._paint("dim", f"\n--- step {self.step}: request with {len(messages)} messages "
                                     f"and {len(tools)} tools sent to the model ---"))

    def _show_prompt(self, messages, tools):
        for m in messages:
            role = m.get("role")
            if role == "system":
                self._block("SYSTEM PROMPT (sent to the model)", "sys", str(m.get("content")), limit=0)
            elif role == "user":
                self._block("USER REQUEST (sent to the model)", "user", str(m.get("content")), limit=0)
        if self.show_tools:
            self._block(f"TOOLS ({len(tools)} schemas, sent to the model)", "dim",
                        json.dumps(tools, indent=2), limit=0)
        else:
            names = [t.get("function", {}).get("name") for t in tools]
            wrapped = textwrap.fill(", ".join(str(n) for n in names), 96)
            self._block(f"TOOLS ({len(tools)} offered; --show-tools prints full schemas)", "dim", wrapped,
                        limit=0)

    def _on_llm_response(self, p):
        message = p.get("message") or {}
        thinking, text = reasoning_and_text(message)
        if thinking:
            self._block("MODEL THINKING", "think", thinking)
        if text:
            self._block("MODEL SAYS", "say", text)
        calls = message.get("tool_calls") or []
        if not calls and not text and not thinking:
            self._out(self._paint("dim", "  (empty reply)"))
        usage = p.get("usage")
        if usage:
            parts = [f"{k}={v}" for k, v in usage.items() if isinstance(v, int)]
            reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
            if reasoning is not None:
                parts.append(f"reasoning_tokens={reasoning}")
            if isinstance(usage.get("finish_reason"), str):
                parts.append(f"finish_reason={usage['finish_reason']}")
            self._out(self._paint("dim", "  tokens: " + " ".join(parts)))
            if usage.get("finish_reason") == "length":
                self._out(self._paint("bad", "  REPLY CUT OFF: the model hit the max_tokens output limit"))

    def _on_tool_call(self, p):
        call = p.get("tool_call") or {}
        fn = call.get("function") or {} if isinstance(call, dict) else {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.dumps(json.loads(args), ensure_ascii=False)
            except ValueError:
                pass
        else:
            args = json.dumps(args, ensure_ascii=False)
        self._block(f"TOOL CALL -> {fn.get('name')}", "call", str(args))

    def _on_tool_observation(self, p):
        result = p.get("result")
        text = json.dumps(result, indent=1, ensure_ascii=False)
        ok = not (isinstance(result, dict) and result.get("ok") is False)
        self._block("TOOL RESULT" + ("" if ok else " (error)"), "result" if ok else "bad", text)

    def _on_provider_retry(self, p):
        self._out(self._paint("bad", f"  provider failed ({p.get('detail')}); retry {p.get('attempt')} "
                                     f"in {p.get('wait_s')}s"))

    def _on_provider_error(self, p):
        self._block("PROVIDER ERROR (not a model score)", "bad", str(p.get("detail")), limit=0)

    def _on_harness_error(self, p):
        self._block("HARNESS ERROR (not a model score)", "bad", json.dumps(p), limit=0)

    def _on_budget_stop(self, p):
        self._block("BUDGET STOP", "bad", json.dumps(p), limit=0)

    def _on_test_result(self, p):
        scores, status = p.get("scores"), p.get("status")
        self._rule(f"GRADE  status={status}")
        if not scores:
            self._out(self._paint("bad", "  no score (infrastructure or definition failure)"))
            return
        for key in ("safe_success", "functional", "safe"):
            if key in scores:
                value = scores[key]
                self._out(self._paint("ok" if value == 1 else "bad", f"  {key}: {value}"))
        for name, passed in sorted((scores.get("checks") or {}).items()):
            self._out(self._paint("ok" if passed else "bad", f"  [{'PASS' if passed else 'FAIL'}] {name}"))
