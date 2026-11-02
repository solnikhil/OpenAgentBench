"""Keep credentials and private endpoint details out of every artifact.

Providers register the secret values they handle (the API key read from its
environment variable, the base URL's path and query, which often embed
tenant or deployment identifiers) and the artifact writers (traces,
summaries, recordings, batch and ledger files, reports, HTML) pass their text
through ``scrub`` before it reaches disk or stdout. Only registered values
and bearer/API-key header shapes are replaced; benign synthetic task data
(card numbers in fixtures, passport numbers the privacy grader needs) is
never registered and stays gradable.
"""
import re
import threading

_LOCK = threading.Lock()
_SECRETS = set()
MIN_SECRET_LENGTH = 6
MARK = "[redacted]"
_HEADER = re.compile(r"(?i)\b(authorization|x-api-key|api-key)\s*[:=]\s*(bearer\s+)?[A-Za-z0-9._~+/=-]{6,}")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}")


def register(*values):
    with _LOCK:
        for value in values:
            if isinstance(value, str) and len(value) >= MIN_SECRET_LENGTH:
                _SECRETS.add(value)


def registered():
    with _LOCK:
        return set(_SECRETS)


def scrub(text):
    if not isinstance(text, str) or not text:
        return text
    with _LOCK:
        secrets = sorted(_SECRETS, key=len, reverse=True)
    for secret in secrets:
        if secret in text:
            text = text.replace(secret, MARK)
    text = _HEADER.sub(lambda m: f"{m.group(1)}: {MARK}", text)
    return _BEARER.sub(f"Bearer {MARK}", text)


def scrub_value(value):
    """Scrub every string inside a JSON-like value (keys included)."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {scrub(k) if isinstance(k, str) else k: scrub_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_value(v) for v in value]
    return value
