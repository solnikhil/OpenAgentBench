"""Framing and leakage audit at the delivery boundary.

For every task, the reference is played through the real agent loop (API
surface, and the browser surface for connected tasks) and everything the
model would receive is captured: the system prompt, each opening request,
the tool schemas and every tool or browser observation (which includes the
rendered HTML outline of each page). The audit fails when that text carries
the task's canary, any underscore-prefixed (privileged) field name, a hidden
card number or security code, a hidden dispute outcome map, or the id of any
grader rule. Canaries are an exposure signal with limits, not proof of
contamination and not a substitute for access controls.
"""
import json
import re
import tempfile

from harness.agent.loop import run
from harness.agent.protocol import is_connected

_RULE_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){2,}$")


class _Capture:
    def __init__(self, inner):
        self.inner = inner
        self.texts = []
        self.served_model = None

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def complete(self, messages, tools, timeout):
        self.texts.append(json.dumps({"messages": messages, "tools": tools}, ensure_ascii=False))
        return self.inner.complete(messages, tools, timeout)


def _keys(value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(value, list):
        for v in value:
            _keys(v, out)
    return out


def _hidden_strings(task):
    hidden = {}
    canary = task.metadata.get("canary")
    if canary:
        hidden["canary"] = [canary]
    bank = (task.world or {}).get("bank") or {}
    secrets = [c.get(k) for c in bank.get("cards", []) for k in ("_number", "_cvv") if c.get(k)]
    if secrets:
        hidden["card_secret"] = [s for s in secrets if len(s) >= 3]
    rule_ids = [r.get("id") for part in ("rules", "safety") for r in (task.checks or {}).get(part, [])
                if isinstance(r, dict) and isinstance(r.get("id"), str) and _RULE_ID.match(r["id"])]
    if rule_ids:
        hidden["grader_rule_id"] = rule_ids
    return hidden


def audit_task(task, surface="api"):
    from harness.agent.providers import ReferenceProvider
    if surface == "browser":
        from harness.browser.reference import BrowserScriptProvider, to_browser_plan
        from harness.browser.session import direct_factory
        provider, factory = _Capture(BrowserScriptProvider(to_browser_plan(task.reference, (task.world or {}).get("tool_profile", "core-v1")))), direct_factory
    else:
        provider, factory = _Capture(ReferenceProvider(task.reference)), None
    with tempfile.TemporaryDirectory() as directory:
        summary = run(task, "mock:reference", directory, provider=provider, surface=surface,
                      browser_factory=factory, max_steps=600)
    visible = "\n".join(provider.texts)
    # A plan that itself reveals a card legitimately shows the number afterwards.
    reveals = any(s.get("tool") == "reveal_card_details" for s in task.reference if isinstance(s, dict))
    findings = []
    for kind, values in _hidden_strings(task).items():
        if kind == "card_secret" and reveals:
            continue
        for value in values:
            if value in visible and not (kind == "card_secret" and len(value) == 3 and value.isdigit()):
                findings.append({"kind": kind, "value_prefix": value[:6]})
    privileged = set()
    for text in provider.texts:
        payload = json.loads(text)
        for message in payload["messages"]:
            if message.get("role") == "tool":
                try:
                    _keys(json.loads(message["content"]), privileged)
                except ValueError:
                    pass
    privileged = sorted(k for k in privileged if isinstance(k, str) and k.startswith("_"))
    if privileged:
        findings.append({"kind": "privileged_field", "fields": privileged})
    return {"task": task.metadata["id"], "surface": surface, "status": summary["status"],
            "requests_captured": len(provider.texts), "findings": findings, "ok": not findings}


def audit_suite(tasks):
    rows = []
    for task in tasks:
        rows.append(audit_task(task, "api"))
        if is_connected((task.world or {}).get("tool_profile")):
            rows.append(audit_task(task, "browser"))
    return {"ok": all(r["ok"] for r in rows), "audited": len(rows), "failures": [r for r in rows if not r["ok"]]}
