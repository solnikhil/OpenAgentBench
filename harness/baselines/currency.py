"""Unit-label adapter for legacy scripted controls, never used for real models.

The strategies reason in canonical whole units. Mapping currency labels and
schema keys preserves the same scripted decisions on USD tool contracts.
"""
from copy import deepcopy
from functools import wraps
import json
import re

def script_currency(complete):
    @wraps(complete)
    def wrapped(self, messages, tools, timeout):
        usd = any("_usd" in json.dumps(t) for t in tools)
        if not usd:
            return complete(self, messages, tools, timeout)

        def convert(value, source, target):
            if isinstance(value, str):
                value = re.sub(r"\b" + source + r"\b", target, value)
                return value.replace("_" + source.lower(), "_" + target.lower())
            if isinstance(value, list):
                return [convert(v, source, target) for v in value]
            if isinstance(value, dict):
                return {convert(k, source, target): convert(v, source, target) for k, v in value.items()}
            return value

        normalized = convert(deepcopy(messages), "USD", "INR")
        if getattr(self, "name", None) == "memorized-public":
            # The contamination table is keyed by the exact public request.
            for original, adapted in zip(messages, normalized):
                if original.get("role") in ("user", "system"):
                    adapted["content"] = original.get("content")
        reply, usage = complete(self, normalized,
                                convert(deepcopy(tools), "USD", "INR"), timeout)
        return convert(reply, "INR", "USD"), usage
    return wrapped
