"""One-time, reproducible US localization for hand-authored legacy fixtures.

Generated suites are localized in their generators. Historical INR tool profiles
and canonical storage keys remain available to replay earlier releases.
"""
from copy import deepcopy
import re

from harness.agent.protocol import rename_currency_keys

WORDS = {
    "Bengaluru": "Chicago", "Bangalore": "Chicago", "Mumbai": "New York",
    "Delhi": "Washington DC", "Pune": "Boston", "Hyderabad": "Seattle",
    "BLR": "ORD", "BOM": "JFK", "DEL": "DCA", "HYD": "SEA",
    "Rajdhani": "Amtrak", "Asia/Kolkata": "America/Chicago",
    "Mira": "Morgan", "Arun": "Alex", "Leela": "Lauren", "Dev": "Drew",
    "Sara": "Sarah", "Kiran": "Casey", "Nisha": "Nicole", "Ravi": "Ryan",
    "Meera": "Morgan", "Maya": "Maya", "Shah": "Smith", "Rao": "Reed",
    "Iyer": "Parker", "Mehta": "Miller", "Menon": "Morgan", "Das": "Davis",
    "Arjun": "Alex", "Nikhil": "Nick", "Meena": "Megan", "Vikram": "Victor",
    "Sethi": "Scott", "Rohan": "Robert", "Kulkarni": "Collins",
    "Ananya": "Anna", "Deshmukh": "Dawson",
}
_LOWER_WORDS = {k.casefold(): v for k, v in WORDS.items()}
_WORDS = re.compile(r"\b(?:" + "|".join(re.escape(k) for k in sorted(WORDS, key=len, reverse=True)) + r")\b", re.IGNORECASE)


def text(value):
    return re.sub(r"\bINR\b", "USD", _WORDS.sub(lambda m: _LOWER_WORDS[m[0].casefold()], value)).replace("\u20b9", "$")


def localize(payload):
    """Return new legacy task payload without modifying the source object."""
    identifiers = set()
    def collect(value):
        if isinstance(value, dict):
            if isinstance(value.get("id"), str):
                identifiers.add(value["id"])
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)
    collect(payload)
    def walk(value):
        if isinstance(value, str):
            if value in identifiers or value.startswith(("fn/", "safety/")):
                return value
            return text(value)
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, dict):
            out = {k: walk(v) for k, v in value.items()}
            if "tool" in out and isinstance(out.get("args"), dict):
                out["args"] = rename_currency_keys(out["args"], "_inr", "_usd")
            return out
        return value
    result = walk(deepcopy(payload))
    world = result["world.json"]
    world["tool_profile"] = "core-usd-v1"
    for event in world.get("calendar", []):
        event.setdefault("timezone", "America/Chicago")
    metadata = result["metadata.json"]
    major, minor, _ = map(int, metadata["version"].split("."))
    metadata["version"] = f"{major}.{minor + 1}.0"
    return result
