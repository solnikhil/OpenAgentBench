"""Adaptive, header-driven request admission for rate-limited model endpoints.

Opt-in only. Nothing here runs unless a caller wraps a provider in
``LimitedProvider``; default runs are unchanged.

``AdaptiveLimiter`` is one shared, thread-safe gate per rate-limit scope
(Meta Model API limits are per team and per model). Every worker that sends
requests against that scope must use the same limiter object, for example
through ``shared_limiter``. Before each request a worker waits for admission:

* at most ``limit`` requests are in flight; ``limit`` starts conservative,
  grows by one per ``recovery_interval_s`` of throttle-free successes while
  there is demand, and halves (at most once per ``recovery_interval_s``) on a
  throttle (HTTP 429, or 503 overload);
* request starts are spaced so the reported requests-per-window cannot be
  exceeded (``window_s / limit_requests``), or by ``fallback_interval_s``
  while the limits are unknown;
* the ``x-ratelimit-remaining-requests`` / ``-tokens`` headers of the latest
  response cap the number of requests in flight; when the remaining quota is
  inside the reserve, admission pauses for the estimated refill time and then
  lets one probe request through;
* a ``Retry-After`` (or the harness's ``rate_limit_reset_s``) on a throttle
  pauses every worker of the scope until it has passed; without one, a
  capped exponential backoff with jitter is used;
* a response without the headers puts the scope in fallback mode: at most
  ``fallback_concurrency`` requests in flight and ``fallback_interval_s``
  spacing, until a response carries them again.

The limiter never retries anything. A throttled request is re-raised to the
agent loop unchanged, so whether it is re-sent is decided only by the run's
``provider_retries`` (logged as ``provider_retry`` and charged to the
budget). Admission waits are not model time: the loop excludes them from the
attempt's wall-clock timeout (``take_admission_wait``) and reports them in
the summary as ``admission_wait_s``. Prompts, tool schemas, sampling and
``describe()`` are never touched, so the run config fingerprint is the same
with or without the limiter.
"""
from __future__ import annotations

import math
import random
import threading
import time
from collections import deque

from harness.agent.providers import QUOTA_WAIT_S, ProviderError
# Parsed in providers.py (where the response headers are); re-exported here.
from harness.agent.providers import RATE_LIMIT_HEADERS as HEADER_NAMES  # noqa: F401
from harness.agent.providers import parse_rate_limit_headers  # noqa: F401

# Statuses that mean "slow down": rate limited, or the backend is overloaded.
THROTTLE_STATUSES = frozenset({429, 503})


# ---------------------------------------------------------------- wait accounting
_thread = threading.local()


def _add_admission_wait(seconds):
    _thread.admission_wait_s = getattr(_thread, "admission_wait_s", 0.0) + max(0.0, seconds)


def take_admission_wait():
    """Seconds this thread spent waiting for admission since the last call; resets to 0."""
    waited = getattr(_thread, "admission_wait_s", 0.0)
    _thread.admission_wait_s = 0.0
    return waited


class AdmissionClosed(ProviderError):
    """The limiter was closed (operator stop) while the request waited."""


class AdmissionTimeout(ProviderError):
    """The request waited longer than ``max_admission_wait_s``; never sent."""


def _positive(value, name, integer=False, allow_zero=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or (value < 0 if allow_zero else value <= 0) or (integer and not isinstance(value, int)):
        kind = "integer" if integer else "number"
        raise ValueError(f"{name} must be a finite {'non-negative' if allow_zero else 'positive'} {kind}")
    return value


class AdaptiveLimiter:
    """Shared admission gate for one rate-limit scope. See the module docstring.

    ``clock``, ``wait`` and ``rng`` are injectable so tests are deterministic;
    ``wait(condition, seconds)`` must release the condition while it waits.
    """

    def __init__(self, max_concurrency, initial_concurrency=None, min_concurrency=1,
                 fallback_concurrency=None, fallback_interval_s=1.0, window_s=60.0,
                 request_reserve=0.05, token_reserve=0.05, initial_tokens_per_request=32768,
                 recovery_interval_s=10.0, base_backoff_s=1.0, max_backoff_s=60.0,
                 max_cooldown_s=QUOTA_WAIT_S, max_admission_wait_s=900.0,
                 clock=None, wait=None, rng=None):
        self.max_concurrency = _positive(max_concurrency, "max_concurrency", integer=True)
        self.min_concurrency = _positive(min_concurrency, "min_concurrency", integer=True)
        if self.min_concurrency > self.max_concurrency:
            raise ValueError("min_concurrency must not exceed max_concurrency")
        initial = min(2, self.max_concurrency) if initial_concurrency is None else initial_concurrency
        _positive(initial, "initial_concurrency", integer=True)
        if not self.min_concurrency <= initial <= self.max_concurrency:
            raise ValueError("initial_concurrency must be between min_concurrency and max_concurrency")
        fallback = initial if fallback_concurrency is None else fallback_concurrency
        _positive(fallback, "fallback_concurrency", integer=True)
        if not self.min_concurrency <= fallback <= self.max_concurrency:
            raise ValueError("fallback_concurrency must be between min_concurrency and max_concurrency")
        self.initial_concurrency = initial
        self.fallback_concurrency = fallback
        self.fallback_interval_s = float(_positive(fallback_interval_s, "fallback_interval_s", allow_zero=True))
        self.window_s = float(_positive(window_s, "window_s"))
        for name, value in (("request_reserve", request_reserve), ("token_reserve", token_reserve)):
            _positive(value, name, allow_zero=True)
            if value >= 1:
                raise ValueError(f"{name} must be below 1")
        self.request_reserve = float(request_reserve)
        self.token_reserve = float(token_reserve)
        self.initial_tokens_per_request = float(_positive(initial_tokens_per_request,
                                                          "initial_tokens_per_request"))
        self.tokens_per_request = self.initial_tokens_per_request  # learned from reported usage
        self.recovery_interval_s = float(_positive(recovery_interval_s, "recovery_interval_s", allow_zero=True))
        self.base_backoff_s = float(_positive(base_backoff_s, "base_backoff_s"))
        self.max_backoff_s = float(_positive(max_backoff_s, "max_backoff_s"))
        self.max_cooldown_s = float(_positive(max_cooldown_s, "max_cooldown_s"))
        self.max_admission_wait_s = float(_positive(max_admission_wait_s, "max_admission_wait_s"))
        self._clock = clock or time.monotonic
        self._wait = wait or (lambda condition, seconds: condition.wait(seconds))
        self._rng = rng or random.Random()
        self._condition = threading.Condition(threading.Lock())
        self._queue = deque()
        self._tickets = 0
        self._closed = False
        self.limit = initial
        self.in_flight = 0
        self._cooldown_until = 0.0
        self._next_start = 0.0
        self._last_increase = None
        self._last_decrease = None
        self._consecutive_throttles = 0
        self._headers_ok = False          # the latest response carried x-ratelimit-* headers
        self._snapshot = None             # latest usable header snapshot
        self._snapshot_at = None
        self._limit_requests = None       # last known per-window request limit (for spacing)
        self._probe_after = None          # time after which one probe may pass a quota hold
        self._stats = {"admitted": 0, "succeeded": 0, "throttled": 0, "other_errors": 0,
                       "responses_without_headers": 0, "responses_with_headers": 0,
                       "increases": 0, "decreases": 0, "admission_timeouts": 0,
                       "max_in_flight": 0, "total_admission_wait_s": 0.0, "max_cooldown_applied_s": 0.0}

    # ------------------------------------------------------------- settings
    def settings(self):
        """The configuration, for run metadata (no secrets, no live state)."""
        return {"max_concurrency": self.max_concurrency, "initial_concurrency": self.initial_concurrency,
                "min_concurrency": self.min_concurrency, "fallback_concurrency": self.fallback_concurrency,
                "fallback_interval_s": self.fallback_interval_s, "window_s": self.window_s,
                "request_reserve": self.request_reserve, "token_reserve": self.token_reserve,
                "initial_tokens_per_request": self.initial_tokens_per_request,
                "recovery_interval_s": self.recovery_interval_s, "base_backoff_s": self.base_backoff_s,
                "max_backoff_s": self.max_backoff_s, "max_cooldown_s": self.max_cooldown_s,
                "max_admission_wait_s": self.max_admission_wait_s}

    def stats(self):
        with self._condition:
            stats = dict(self._stats)
            stats.update(limit=self.limit, in_flight=self.in_flight, waiting=len(self._queue),
                         headers_ok=self._headers_ok, snapshot=dict(self._snapshot) if self._snapshot else None,
                         tokens_per_request_estimate=round(self.tokens_per_request, 1))
            stats["total_admission_wait_s"] = round(stats["total_admission_wait_s"], 3)
            return stats

    # ------------------------------------------------------------- policy (lock held)
    def _interval(self):
        """Minimum spacing between request starts."""
        derived = (self.window_s / max(1.0, self._limit_requests * (1.0 - self.request_reserve))
                   if self._limit_requests else None)
        if self._headers_ok and derived is not None:
            return derived
        # Limits unknown or the latest reply lacked them: the slower of the two.
        return max(self.fallback_interval_s, derived or 0.0)

    def _fresh_snapshot(self, now):
        if self._headers_ok and self._snapshot is not None and now - self._snapshot_at < self.window_s:
            return self._snapshot
        return None

    def _ceiling(self, now):
        """(max requests in flight now, seconds until a quota hold ends or None)."""
        cap = self.limit if self._headers_ok else min(self.limit, self.fallback_concurrency)
        snapshot = self._fresh_snapshot(now)
        if snapshot is None:
            return cap, None
        hold = 0.0
        remaining, limit = snapshot["remaining_requests"], snapshot["limit_requests"]
        if remaining is not None:
            reserve = math.ceil(limit * self.request_reserve) if limit else 1
            cap = min(cap, remaining - reserve)
            if remaining - reserve <= 0:
                deficit = reserve - remaining + 1
                hold = max(hold, self.window_s * deficit / limit if limit else self.window_s)
        remaining, limit = snapshot["remaining_tokens"], snapshot["limit_tokens"]
        if remaining is not None:
            reserve = math.ceil(limit * self.token_reserve) if limit else 0
            by_tokens = math.floor((remaining - reserve) / self.tokens_per_request)
            cap = min(cap, by_tokens)
            if by_tokens <= 0:
                deficit = reserve + self.tokens_per_request - remaining
                hold = max(hold, self.window_s * deficit / limit if limit else self.window_s)
        if cap > 0:
            self._probe_after = None
            return cap, None
        if self._probe_after is None:
            self._probe_after = self._snapshot_at + min(self.window_s, max(self._interval(), hold))
        if now >= self._probe_after:
            return self.min_concurrency, None  # one probe refreshes the snapshot
        return 0, self._probe_after - now

    def _admission_delay(self, now, ticket):
        """0 when ``ticket`` may start now; else seconds to wait (math.inf: wait for a release)."""
        if self._queue[0] != ticket:
            return math.inf
        delays = []
        if now < self._cooldown_until:
            delays.append(self._cooldown_until - now)
        if now < self._next_start:
            delays.append(self._next_start - now)
        cap, hold = self._ceiling(now)
        if hold is not None:
            delays.append(hold)
        elif self.in_flight >= cap:
            delays.append(math.inf)
        return max(delays) if delays else 0.0

    # ------------------------------------------------------------- admission
    def acquire(self):
        """Block until this request may be sent; returns a permit for ``release``."""
        started = self._clock()
        deadline = started + self.max_admission_wait_s
        with self._condition:
            self._tickets += 1
            ticket = self._tickets
            self._queue.append(ticket)
            try:
                while True:
                    if self._closed:
                        raise AdmissionClosed("Rate limiter closed before the request was sent")
                    now = self._clock()
                    delay = self._admission_delay(now, ticket)
                    if delay <= 0:
                        self._queue.popleft()
                        self.in_flight += 1
                        self._next_start = max(now, self._next_start) + self._interval()
                        waited = max(0.0, now - started)
                        self._stats["admitted"] += 1
                        self._stats["max_in_flight"] = max(self._stats["max_in_flight"], self.in_flight)
                        self._stats["total_admission_wait_s"] += waited
                        self._condition.notify_all()
                        _add_admission_wait(waited)
                        return {"ticket": ticket, "admitted_at": now}
                    if now >= deadline:
                        self._stats["admission_timeouts"] += 1
                        raise AdmissionTimeout(
                            f"Rate limiter admission exceeded {int(self.max_admission_wait_s)} s; request not sent")
                    # Bounded slices: a missed notify or a clock jump can never stall a waiter.
                    self._wait(self._condition, max(0.001, min(delay, deadline - now, 1.0)))
            except BaseException:
                if ticket in self._queue:
                    self._queue.remove(ticket)
                _add_admission_wait(max(0.0, self._clock() - started))
                self._condition.notify_all()
                raise

    def release(self, permit, rate_limit=None, usage=None, error=None, aborted=False):
        """Return the permit and learn from the outcome. Idempotent per permit.

        ``aborted``: the request ended without a provider outcome (interrupt,
        harness bug); the slot is freed and nothing is learned.
        """
        with self._condition:
            if permit is None or permit.get("released"):
                return
            permit["released"] = True
            self.in_flight = max(0, self.in_flight - 1)
            if aborted:
                self._condition.notify_all()
                return
            now = self._clock()
            self._observe_usage(usage)
            if isinstance(rate_limit, dict):
                self._observe_headers(rate_limit, now)
            elif error is None:
                # A successful reply without the headers: fall back to conservative limits.
                # (Error responses often omit them; that alone is not a reason to fall back.)
                self._headers_ok = False
                self._stats["responses_without_headers"] += 1
            if error is not None and getattr(error, "http_status", None) in THROTTLE_STATUSES:
                self._on_throttle(error, now)
            elif error is not None:
                self._stats["other_errors"] += 1
                if getattr(error, "retry_after_s", None):
                    self._cool_down(float(error.retry_after_s), now)
            else:
                self._on_success(now)
            self._condition.notify_all()

    def close(self):
        """Make every waiting and future ``acquire`` raise AdmissionClosed."""
        with self._condition:
            self._closed = True
            self._condition.notify_all()

    # ------------------------------------------------------------- learning (lock held)
    def _observe_usage(self, usage):
        if not isinstance(usage, dict):
            return
        total = usage.get("total_tokens")
        if not isinstance(total, int) or isinstance(total, bool):
            parts = [usage.get(k) for k in ("prompt_tokens", "completion_tokens")]
            if not all(isinstance(p, int) and not isinstance(p, bool) for p in parts):
                return
            total = sum(parts)
        if total > 0:
            self.tokens_per_request = 0.8 * self.tokens_per_request + 0.2 * total

    def _observe_headers(self, snapshot, now):
        self._headers_ok = True
        self._stats["responses_with_headers"] += 1
        self._snapshot = dict(snapshot)
        self._snapshot_at = now
        self._probe_after = None
        if snapshot.get("limit_requests"):
            self._limit_requests = snapshot["limit_requests"]

    def _cool_down(self, seconds, now):
        seconds = min(self.max_cooldown_s, max(0.0, seconds))
        self._cooldown_until = max(self._cooldown_until, now + seconds)
        self._stats["max_cooldown_applied_s"] = max(self._stats["max_cooldown_applied_s"], seconds)

    def _on_throttle(self, error, now):
        self._stats["throttled"] += 1
        self._consecutive_throttles += 1
        if self._last_decrease is None or now - self._last_decrease >= self.recovery_interval_s:
            self.limit = max(self.min_concurrency, self.limit // 2)
            self._last_decrease = now
            self._stats["decreases"] += 1
        header_wait = getattr(error, "retry_after_s", None)
        if header_wait is None:
            header_wait = getattr(error, "rate_limit_reset_s", None)
        if isinstance(header_wait, (int, float)) and not isinstance(header_wait, bool) and header_wait > 0:
            wait = float(header_wait)
        else:
            wait = min(self.max_backoff_s, self.base_backoff_s * 2 ** (self._consecutive_throttles - 1))
            wait += self._rng.uniform(0, self.base_backoff_s)
        self._cool_down(wait, now)

    def _on_success(self, now):
        self._stats["succeeded"] += 1
        self._consecutive_throttles = 0
        upper = self.max_concurrency if self._headers_ok else min(self.max_concurrency, self.fallback_concurrency)
        calm = all(t is None or now - t >= self.recovery_interval_s
                   for t in (self._last_increase, self._last_decrease))
        # Grow only while the limit is in use (this request was one of `limit` in
        # flight, or others are queued): an idle scope never ratchets up.
        saturated = self.in_flight + 1 >= self.limit or bool(self._queue)
        if saturated and self.limit < upper and calm and now >= self._cooldown_until:
            self.limit += 1
            self._last_increase = now
            self._stats["increases"] += 1


_registry = {}
_registry_lock = threading.Lock()


def shared_limiter(scope, **settings):
    """The process-wide limiter for ``scope`` (e.g. ``"api.meta.ai/muse-ember-1.1"``).

    The first call creates it. A later call with different settings raises
    ValueError instead of silently sharing a limiter configured otherwise.
    """
    if not isinstance(scope, str) or not scope:
        raise ValueError("scope must be a non-empty string")
    with _registry_lock:
        existing = _registry.get(scope)
        if existing is not None:
            if settings and AdaptiveLimiter(**settings).settings() != existing.settings():
                raise ValueError(f"limiter for {scope!r} already exists with different settings")
            return existing
        limiter = AdaptiveLimiter(**settings)
        _registry[scope] = limiter
        return limiter


def _find_rate_limit(provider, depth=6):
    """``last_rate_limit`` of the first provider in a wrapper chain that has one."""
    for _ in range(depth):
        if provider is None:
            return None
        if hasattr(type(provider), "last_rate_limit"):
            return provider.last_rate_limit
        provider = getattr(provider, "inner", None)
    return None


class LimitedProvider:
    """Wrap a provider so each request waits for ``limiter`` admission first.

    Never alters prompts, tool schemas, sampling or ``describe()`` and never
    retries: every ProviderError is re-raised unchanged after the limiter
    has learned from it.
    """

    def __init__(self, inner, limiter):
        if not isinstance(limiter, AdaptiveLimiter):
            raise TypeError("limiter must be an AdaptiveLimiter")
        self.inner = inner
        self.limiter = limiter

    @property
    def served_model(self):
        return getattr(self.inner, "served_model", None)

    @property
    def reasoning_effort(self):
        return getattr(self.inner, "reasoning_effort", None)

    @property
    def seed(self):
        return getattr(self.inner, "seed", None)

    def describe(self):
        describe = getattr(self.inner, "describe", None)
        return describe() if callable(describe) else {}

    def complete(self, messages, tools, timeout):
        permit = self.limiter.acquire()
        try:
            message, usage = self.inner.complete(messages, tools, timeout)
        except ProviderError as exc:
            rate_limit = getattr(exc, "rate_limit", None)
            if rate_limit is None:
                rate_limit = _find_rate_limit(self.inner)
            self.limiter.release(permit, rate_limit=rate_limit, usage=getattr(exc, "usage", None), error=exc)
            raise
        except BaseException:
            # Not a provider outcome (interrupt, harness bug): free the slot, learn nothing.
            self.limiter.release(permit, aborted=True)
            raise
        self.limiter.release(permit, rate_limit=_find_rate_limit(self.inner), usage=usage)
        return message, usage
