"""Adaptive concurrency (harness/agent/ratelimit.py) and parallel batches (harness/batch.py).

Deterministic and offline: limiter policy runs on a fake clock, provider
header capture uses a patched urlopen, and the threaded tests assert
invariants (never more than the limit in flight, no stalls, no leaked
permits) rather than timings. No network, no credentials.
"""
import email.message
import io
import json
import random
import tempfile
import threading
import time
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from harness import batch as batches
from harness.agent import ratelimit
from harness.agent.loop import run
from harness.agent.providers import LocalProvider, ProviderError, ReferenceProvider, parse_rate_limit_headers
from harness.agent.ratelimit import (AdaptiveLimiter, AdmissionClosed, AdmissionTimeout, LimitedProvider,
                                     shared_limiter, take_admission_wait)
from harness.tasks import suite_tasks

META_HEADERS = {"x-ratelimit-limit-requests": "150", "x-ratelimit-remaining-requests": "149",
                "x-ratelimit-limit-tokens": "3000000", "x-ratelimit-remaining-tokens": "2990000"}


def snapshot(remaining_requests=149, remaining_tokens=2_990_000, limit_requests=150, limit_tokens=3_000_000):
    return {"limit_requests": limit_requests, "remaining_requests": remaining_requests,
            "limit_tokens": limit_tokens, "remaining_tokens": remaining_tokens}


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def wait(self, condition, seconds):
        self.now += seconds  # single-threaded tests: "waiting" just advances time


def limiter(clock, **overrides):
    settings = dict(max_concurrency=4, fallback_interval_s=0.0, recovery_interval_s=10.0,
                    max_admission_wait_s=300.0, clock=clock, wait=clock.wait, rng=random.Random(7))
    settings.update(overrides)
    return AdaptiveLimiter(**settings)


def throttle(retry_after=None, status=429, transient=True, reset=None):
    return ProviderError(f"Provider request failed (HTTP {status})", transient=transient, http_status=status,
                         retry_after_s=retry_after, rate_limit_reset_s=reset)


class HeaderParsingTests(unittest.TestCase):
    def test_meta_headers_any_case_and_http_message(self):
        message = email.message.Message()
        for key, value in META_HEADERS.items():
            message[key.upper()] = value
        for headers in (META_HEADERS, {k.title(): v for k, v in META_HEADERS.items()}, message):
            self.assertEqual(parse_rate_limit_headers(headers), snapshot())

    def test_missing_malformed_and_clamped(self):
        self.assertIsNone(parse_rate_limit_headers(None))
        self.assertIsNone(parse_rate_limit_headers({}))
        self.assertIsNone(parse_rate_limit_headers({"x-ratelimit-remaining-requests": "-1",
                                                    "x-ratelimit-limit-tokens": "1e6"}))
        partial = parse_rate_limit_headers({"x-ratelimit-remaining-requests": " 7 ",
                                            "x-ratelimit-limit-requests": "abc"})
        self.assertEqual(partial, {"limit_requests": None, "remaining_requests": 7,
                                   "limit_tokens": None, "remaining_tokens": None})
        clamped = parse_rate_limit_headers({"x-ratelimit-limit-requests": "10",
                                            "x-ratelimit-remaining-requests": "99"})
        self.assertEqual(clamped["remaining_requests"], 10)


class _Response:
    def __init__(self, body, headers):
        self.headers = headers
        self._body = json.dumps(body).encode()

    def read(self, limit=None):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


REPLY = {"model": "muse-ember-1.1", "choices": [{"finish_reason": "stop", "message": {
    "role": "assistant", "content": "done"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}


class ProviderHeaderCaptureTests(unittest.TestCase):
    def provider(self):
        return LocalProvider("muse-ember-1.1", "http://127.0.0.1:9/v1", api_key_env="OAB_TEST_UNSET_KEY")

    def test_success_records_headers_per_thread_and_resets(self):
        provider = self.provider()
        message = email.message.Message()
        for key, value in META_HEADERS.items():
            message[key] = value
        with mock.patch("urllib.request.urlopen", return_value=_Response(REPLY, message)):
            provider.complete([{"role": "user", "content": "hi"}], [], 5)
        self.assertEqual(provider.last_rate_limit, snapshot())
        seen = []
        thread = threading.Thread(target=lambda: seen.append(provider.last_rate_limit))
        thread.start()
        thread.join()
        self.assertEqual(seen, [None])  # another thread's latest response, not this one's
        with mock.patch("urllib.request.urlopen", return_value=_Response(REPLY, email.message.Message())):
            provider.complete([{"role": "user", "content": "hi"}], [], 5)
        self.assertIsNone(provider.last_rate_limit)
        self.assertNotIn("rate", json.dumps(provider.describe()))

    def test_http_429_carries_retry_after_and_headers(self):
        provider = self.provider()
        headers = email.message.Message()
        headers["Retry-After"] = "15"
        headers["x-ratelimit-remaining-requests"] = "0"
        error = urllib.error.HTTPError("http://127.0.0.1:9/v1/chat/completions", 429, "Too Many Requests",
                                       headers, io.BytesIO(b"{}"))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(ProviderError) as caught:
                provider.complete([{"role": "user", "content": "hi"}], [], 5)
        exc = caught.exception
        self.assertEqual((exc.http_status, exc.transient, exc.retry_after_s), (429, True, 15))
        self.assertEqual(exc.rate_limit["remaining_requests"], 0)
        self.assertEqual(provider.last_rate_limit, exc.rate_limit)


class LimiterPolicyTests(unittest.TestCase):
    def setUp(self):
        take_admission_wait()

    def test_validation(self):
        for bad in ({"max_concurrency": 0}, {"max_concurrency": True}, {"max_concurrency": 2, "initial_concurrency": 3},
                    {"max_concurrency": 2, "min_concurrency": 3}, {"max_concurrency": 2, "request_reserve": 1},
                    {"max_concurrency": 2, "window_s": float("nan")}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                AdaptiveLimiter(**bad)

    def test_conservative_start_and_missing_headers_fallback(self):
        clock = FakeClock()
        gate = limiter(clock, max_concurrency=8, initial_concurrency=2, max_admission_wait_s=5)
        first, second = gate.acquire(), gate.acquire()
        with self.assertRaises(AdmissionTimeout):
            gate.acquire()  # 2 in flight: the third waits for a release that never comes
        self.assertEqual(gate.stats()["admission_timeouts"], 1)
        self.assertGreaterEqual(take_admission_wait(), 5)
        # Successes without x-ratelimit-* headers never lift the cap above the fallback.
        for _ in range(5):
            gate.release(first)
            clock.now += 60
            first = gate.acquire()
        stats = gate.stats()
        self.assertEqual((stats["limit"], stats["headers_ok"], stats["responses_without_headers"]), (2, False, 5))
        gate.release(second)
        gate.release(first)
        self.assertEqual(gate.stats()["in_flight"], 0)

    def test_headers_allow_bounded_additive_growth(self):
        clock = FakeClock()
        gate = limiter(clock, max_concurrency=4)
        limits = []
        for _ in range(6):
            permits = [gate.acquire() for _ in range(gate.limit)]
            for permit in permits:
                gate.release(permit, rate_limit=snapshot())
            limits.append(gate.limit)
            clock.now += 10
        self.assertEqual(limits, [3, 4, 4, 4, 4, 4])  # +1 per recovery interval, capped at max_concurrency

    def test_header_pacing_spaces_request_starts(self):
        clock = FakeClock()
        gate = limiter(clock, max_concurrency=4, initial_concurrency=4)
        gate.release(gate.acquire(), rate_limit=snapshot())
        starts = []
        for _ in range(4):
            permit = gate.acquire()
            starts.append(permit["admitted_at"])
            gate.release(permit, rate_limit=snapshot())
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        self.assertTrue(all(gap >= 60 / (150 * 0.95) - 1e-9 for gap in gaps), gaps)

    def test_retry_after_pauses_every_worker_and_halves_once(self):
        clock = FakeClock()
        gate = limiter(clock, max_concurrency=8, initial_concurrency=8)
        permits = [gate.acquire() for _ in range(4)]
        take_admission_wait()
        started = clock.now
        for permit in permits:  # four requests throttled together
            gate.release(permit, error=throttle(retry_after=15))
        self.assertEqual(gate.limit, 4)  # one decrease per recovery interval, not four
        gate.acquire()
        self.assertGreaterEqual(clock.now - started, 15)
        self.assertGreaterEqual(take_admission_wait(), 15)
        stats = gate.stats()
        self.assertEqual((stats["throttled"], stats["decreases"]), (4, 1))

    def test_backoff_without_retry_after_is_capped_and_jittered(self):
        clock = FakeClock()
        gate = limiter(clock, max_concurrency=2, base_backoff_s=1.0, max_backoff_s=8.0)
        waits = []
        for _ in range(6):
            permit = gate.acquire()
            before = clock.now
            gate.release(permit, error=throttle())
            waits.append(gate._cooldown_until - before)
        self.assertEqual(len(waits), 6)
        for n, wait in enumerate(waits):
            expected = min(8.0, 2 ** n)
            self.assertTrue(expected <= wait <= expected + 1.0, (n, wait))
        self.assertEqual(gate.limit, 1)

    def test_rate_limit_reset_used_and_cooldown_bounded(self):
        clock = FakeClock()
        gate = limiter(clock, max_cooldown_s=120)
        permit = gate.acquire()
        gate.release(permit, error=throttle(reset=30))
        self.assertAlmostEqual(gate._cooldown_until - clock.now, 30)
        permit = gate.acquire()
        gate.release(permit, error=throttle(retry_after=86400, transient=False))
        self.assertAlmostEqual(gate._cooldown_until - clock.now, 120)
        self.assertEqual(gate.stats()["max_cooldown_applied_s"], 120)

    def test_503_overload_is_a_throttle_and_500_is_not(self):
        clock = FakeClock()
        gate = limiter(clock, initial_concurrency=4)
        gate.release(gate.acquire(), error=throttle(retry_after=60, status=503))
        self.assertEqual(gate.limit, 2)
        clock.now += 61
        gate.release(gate.acquire(), error=throttle(status=500))
        self.assertEqual((gate.limit, gate.stats()["other_errors"]), (2, 1))

    def test_low_remaining_requests_holds_then_probes_once(self):
        clock = FakeClock()
        gate = limiter(clock, max_concurrency=4, initial_concurrency=4)
        gate.release(gate.acquire(), rate_limit=snapshot(remaining_requests=8))  # reserve is ceil(150*0.05)=8
        held_from = clock.now
        probe = gate.acquire()
        self.assertGreaterEqual(clock.now - held_from, 60 / 150 - 1e-9)
        # While the probe is out and the snapshot is still exhausted, nothing else starts.
        with self.assertRaises(AdmissionTimeout):
            self._acquire_with_deadline(gate, 1.0)
        gate.release(probe, rate_limit=snapshot(remaining_requests=100))
        gate.acquire()  # a fresh snapshot with room lifts the hold

    def _acquire_with_deadline(self, gate, seconds):
        original = gate.max_admission_wait_s
        gate.max_admission_wait_s = seconds
        try:
            return gate.acquire()
        finally:
            gate.max_admission_wait_s = original

    def test_low_remaining_tokens_holds(self):
        clock = FakeClock()
        gate = limiter(clock, initial_tokens_per_request=50_000)
        gate.release(gate.acquire(), rate_limit=snapshot(remaining_tokens=160_000))
        # 160k remaining - 150k reserve < one 50k request: wait for the window to refill.
        # Deficit 150k + 50k - 160k = 40k tokens of a 3M/60 s window: about 0.8 s.
        started = clock.now
        gate.acquire()
        self.assertGreaterEqual(clock.now - started, 0.8 - 1e-9)

    def test_usage_updates_token_estimate(self):
        gate = limiter(FakeClock(), initial_tokens_per_request=10_000)
        gate.release(gate.acquire(), rate_limit=snapshot(), usage={"prompt_tokens": 40_000, "completion_tokens": 10_000})
        self.assertAlmostEqual(gate.tokens_per_request, 0.8 * 10_000 + 0.2 * 50_000)

    def test_stale_snapshot_stops_binding(self):
        clock = FakeClock()
        gate = limiter(clock)
        gate.release(gate.acquire(), rate_limit=snapshot(remaining_requests=0))
        clock.now += 61  # a full window later the exhausted snapshot no longer applies
        started = clock.now
        gate.acquire()
        self.assertLess(clock.now - started, 1.0)

    def test_close_wakes_waiters(self):
        clock = FakeClock()
        gate = limiter(clock, initial_concurrency=1, max_concurrency=1)
        gate.acquire()
        gate.close()
        with self.assertRaises(AdmissionClosed):
            gate.acquire()
        self.assertEqual(gate.stats()["waiting"], 0)

    def test_release_is_idempotent(self):
        gate = limiter(FakeClock())
        permit = gate.acquire()
        gate.release(permit)
        gate.release(permit)
        gate.release(None)
        self.assertEqual(gate.in_flight, 0)

    def test_shared_limiter_registry(self):
        scope = "test-scope-" + str(id(self))
        a = shared_limiter(scope, max_concurrency=3)
        self.assertIs(shared_limiter(scope), a)
        self.assertIs(shared_limiter(scope, max_concurrency=3), a)
        with self.assertRaises(ValueError):
            shared_limiter(scope, max_concurrency=5)


class ScriptedProvider:
    """Thread-safe fake upstream: tracks concurrency and replays scripted outcomes."""

    def __init__(self, outcomes=None, hold_s=0.002, headers=True):
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0
        self.calls = 0
        self.outcomes = list(outcomes or [])
        self.hold_s = hold_s
        self.headers = headers
        self._state = threading.local()
        self.served_model = "fake"

    @property
    def last_rate_limit(self):
        return getattr(self._state, "rate_limit", None)

    def describe(self):
        return {"provider": "local", "max_tokens": 1}

    def complete(self, messages, tools, timeout):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
            outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        try:
            time.sleep(self.hold_s)
            self._state.rate_limit = snapshot() if self.headers else None
            if isinstance(outcome, BaseException):
                raise outcome
            return {"role": "assistant", "content": "x"}, {"prompt_tokens": 5, "completion_tokens": 1}
        finally:
            with self.lock:
                self.active -= 1


class LimitedProviderTests(unittest.TestCase):
    def test_never_exceeds_limit_never_stalls_never_leaks(self):
        # window_s=1 keeps header pacing (window / 150 requests) at ~7 ms per start.
        gate = AdaptiveLimiter(max_concurrency=4, initial_concurrency=2, fallback_interval_s=0.0,
                               recovery_interval_s=0.0, window_s=1.0, request_reserve=0.0,
                               base_backoff_s=0.001, max_backoff_s=0.001, max_admission_wait_s=30)
        outcomes = [throttle(retry_after=None) if i % 17 == 5 else RuntimeError("bug") if i % 23 == 7 else "ok"
                    for i in range(200)]
        upstream = ScriptedProvider(outcomes)
        upstream_lock = threading.Lock()
        limits = []
        errors = []

        def worker():
            provider = LimitedProvider(upstream, gate)
            for _ in range(10):
                try:
                    provider.complete([], [], 5)
                except (ProviderError, RuntimeError) as exc:
                    with upstream_lock:
                        errors.append(type(exc).__name__)
                with upstream_lock:
                    limits.append(gate.limit)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertFalse(any(t.is_alive() for t in threads), "a worker stalled")
        self.assertEqual(upstream.calls, 200)  # one upstream call per complete(): no hidden retries
        self.assertLessEqual(upstream.peak, 4)
        self.assertLessEqual(gate.stats()["max_in_flight"], 4)
        self.assertEqual(gate.stats()["in_flight"], 0)
        self.assertEqual(gate.stats()["waiting"], 0)
        self.assertIn("ProviderError", errors)
        self.assertIn("RuntimeError", errors)
        self.assertTrue(all(1 <= limit <= 4 for limit in limits))

    def test_reraises_the_same_error_and_keeps_describe(self):
        error = throttle(retry_after=1)
        upstream = ScriptedProvider([error], hold_s=0)
        gate = AdaptiveLimiter(max_concurrency=2, fallback_interval_s=0.0)
        provider = LimitedProvider(upstream, gate)
        self.assertEqual(provider.describe(), upstream.describe())
        self.assertEqual(provider.served_model, "fake")
        with self.assertRaises(ProviderError) as caught:
            provider.complete([], [], 5)
        self.assertIs(caught.exception, error)
        self.assertEqual(upstream.calls, 1)
        self.assertEqual(gate.stats()["throttled"], 1)

    def test_rate_limit_found_through_wrappers(self):
        upstream = ScriptedProvider(hold_s=0)
        wrapped = SimpleNamespace(inner=upstream, complete=upstream.complete)
        gate = AdaptiveLimiter(max_concurrency=2, fallback_interval_s=0.0)
        LimitedProvider(wrapped, gate).complete([], [], 5)
        self.assertTrue(gate.stats()["headers_ok"])


class LoopIntegrationTests(unittest.TestCase):
    def test_admission_wait_is_recorded_and_excluded_from_timeout(self):
        task = next(t for t in suite_tasks("v6") if len(t.reference) <= 40)
        gate = AdaptiveLimiter(max_concurrency=1, fallback_interval_s=0.0, recovery_interval_s=0.0)
        # A throttle with Retry-After 2 s holds the next admission past the 1 s attempt timeout.
        gate.release(gate.acquire(), error=throttle(retry_after=2))
        provider = LimitedProvider(ReferenceProvider(task.reference), gate)
        with tempfile.TemporaryDirectory() as directory:
            summary = run(task, "mock:reference", directory, timeout=1.0, provider=provider)
        self.assertEqual(summary["status"], "finished")
        self.assertGreaterEqual(summary["admission_wait_s"], 1.5)
        self.assertGreaterEqual(summary["duration_s"], summary["admission_wait_s"])

    def test_default_run_reports_zero_admission_wait(self):
        task = suite_tasks("v6")[0]
        with tempfile.TemporaryDirectory() as directory:
            summary = run(task, "mock:reference", directory)
        self.assertEqual(summary["admission_wait_s"], 0.0)


def fake_tasks(n):
    return [SimpleNamespace(metadata={"id": f"t{i}", "family": None, "variant": None}, digest=f"h-{i}")
            for i in range(n)]


class ParallelBatchTests(unittest.TestCase):
    def test_workers_validated(self):
        for bad in (0, 65, True, 2.0):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
                batches.run_batch(fake_tasks(1), "local:x", directory, "nosuch", 1, lambda *a, **k: {},
                                  workers=bad)

    def test_runs_concurrently_and_records_every_attempt(self):
        barrier = threading.Barrier(3, timeout=10)
        lock = threading.Lock()
        state = {"active": 0, "peak": 0}
        callbacks = []

        def attempt(task, model, out, repeat_index, batch_id, **kwargs):
            with lock:
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            try:
                if (task.metadata["id"], repeat_index) in {("t0", 0), ("t0", 1), ("t1", 0)}:
                    barrier.wait()  # the first three planned attempts must overlap
                return {"run_id": f"{task.metadata['id']}-{repeat_index}", "status": "finished"}
            finally:
                with lock:
                    state["active"] -= 1

        with tempfile.TemporaryDirectory() as directory:
            result = batches.run_batch(fake_tasks(4), "local:x", directory, "nosuch", 2, attempt,
                                       batch_id="bp", workers=3,
                                       on_result=lambda r, rec: callbacks.append(threading.current_thread()))
            persisted = json.loads((Path(directory) / "bp" / "batch.json").read_text(encoding="utf-8"))
        self.assertEqual(result, persisted)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["workers"], 3)
        self.assertEqual(sorted((a["task_id"], a["repeat_index"]) for a in result["attempts"]),
                         sorted((p["task_id"], p["repeat_index"]) for p in result["planned"]))
        self.assertEqual(state["peak"], 3)
        self.assertEqual(set(callbacks), {threading.main_thread()})

    def test_default_batch_json_has_no_workers_field(self):
        with tempfile.TemporaryDirectory() as directory:
            result = batches.run_batch(fake_tasks(1), "local:x", directory, "nosuch", 1,
                                       lambda t, m, o, **k: {"run_id": "r", "status": "finished"})
        self.assertNotIn("workers", result)

    def test_budget_stop_lets_running_finish_and_marks_rest_not_run(self):
        first_done = threading.Event()

        def attempt(task, model, out, repeat_index, **kwargs):
            if task.metadata["id"] == "t0":
                first_done.set()
                return {"run_id": "r0", "status": "budget_stopped"}
            self.assertTrue(first_done.wait(10))
            time.sleep(0.2)  # still running when the stop is recorded
            return {"run_id": f"r-{task.metadata['id']}", "status": "finished"}

        with tempfile.TemporaryDirectory() as directory:
            result = batches.run_batch(fake_tasks(6), "local:x", directory, "nosuch", 1, attempt, workers=2)
        statuses = {a["task_id"]: (a["status"], a.get("reason")) for a in result["attempts"]}
        self.assertEqual(result["status"], "budget_stopped")
        self.assertEqual(statuses["t0"], ("budget_stopped", None))
        self.assertEqual(statuses["t1"], ("finished", None))
        self.assertEqual([statuses[f"t{i}"] for i in range(2, 6)], [("not_run", "budget_stopped")] * 4)

    def test_quota_stop_and_crash_are_recorded(self):
        def attempt(task, model, out, **kwargs):
            if task.metadata["id"] == "t0":
                raise RuntimeError("boom")
            if task.metadata["id"] == "t1":
                return {"run_id": "q", "status": "provider_error",
                        "error": {"detail": "Provider request failed (HTTP 429, quota resets in 1440 min)"}}
            time.sleep(0.2)
            return {"run_id": task.metadata["id"], "status": "finished"}

        with tempfile.TemporaryDirectory() as directory:
            result = batches.run_batch(fake_tasks(5), "local:x", directory, "nosuch", 1, attempt, workers=2)
        statuses = {a["task_id"]: a["status"] for a in result["attempts"]}
        self.assertEqual(result["status"], "provider_quota")
        self.assertEqual(statuses["t0"], "crashed")
        self.assertIn("RuntimeError: boom", next(a["error"] for a in result["attempts"] if a["task_id"] == "t0"))
        self.assertEqual(len(result["attempts"]), 5)

    def test_on_result_error_drains_running_then_reraises_and_resume_finishes(self):
        def attempt(task, model, out, **kwargs):
            time.sleep(0.05 if task.metadata["id"] == "t0" else 0.3)
            return {"run_id": task.metadata["id"], "status": "finished"}

        def on_result(result, record):
            if record["task_id"] == "t0":
                raise RuntimeError("replay mismatch")

        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(RuntimeError):
                batches.run_batch(fake_tasks(5), "local:x", directory, "nosuch", 1, attempt,
                                  batch_id="bf", workers=2, on_result=on_result)
            path = Path(directory) / "bf" / "batch.json"
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(sorted(a["task_id"] for a in saved["attempts"]), ["t0", "t1"])
            ran = []

            def second(task, model, out, **kwargs):
                ran.append(task.metadata["id"])
                return {"run_id": task.metadata["id"], "status": "finished"}

            resumed = batches.run_batch(fake_tasks(5), "local:x", directory, "nosuch", 1, second,
                                        resume=path, workers=3)
        self.assertEqual(sorted(ran), ["t2", "t3", "t4"])
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(resumed["resumed_with_workers"], [3])

    def test_keyboard_interrupt_marks_running_interrupted(self):
        release = threading.Event()

        def attempt(task, model, out, **kwargs):
            if task.metadata["id"] != "t0":
                release.wait(10)
            return {"run_id": task.metadata["id"], "status": "finished"}

        def on_result(result, record):
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as directory:
            try:
                with self.assertRaises(KeyboardInterrupt):
                    batches.run_batch(fake_tasks(4), "local:x", directory, "nosuch", 1, attempt,
                                      batch_id="bk", workers=2, on_result=on_result)
            finally:
                release.set()
            saved = json.loads((Path(directory) / "bk" / "batch.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "interrupted")
        statuses = {a["task_id"]: a["status"] for a in saved["attempts"]}
        self.assertEqual(statuses, {"t0": "finished", "t1": "interrupted"})


class CliTests(unittest.TestCase):
    def cli(self, *argv):
        from harness.cli import main
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_refuses_unsafe_combinations(self):
        with tempfile.TemporaryDirectory() as directory:
            budget = Path(directory) / "budget.json"
            budget.write_text("{}", encoding="utf-8")
            for argv, message in (
                    (["--model", "local:m", "--workers", "2", "--budget", str(budget)], "--budget"),
                    (["--model", "local:m", "--workers", "2", "--show"], "--show"),
                    (["--model", "chatgpt:x", "--workers", "2"], "chatgpt"),
                    (["--model", "mock:reference", "--adaptive-concurrency"], "local:"),
                    (["--model", "mock:reference", "--workers", "0"], "workers")):
                with self.subTest(argv=argv):
                    code, _, err = self.cli("run", "--suite", "v6", "--output-dir", directory, *argv)
                    self.assertEqual(code, 2)
                    self.assertIn(message, err)

    def test_parallel_mock_run_completes(self):
        task = suite_tasks("v6")[0].metadata["id"]
        with tempfile.TemporaryDirectory() as directory:
            code, out, _ = self.cli("run", "--suite", "v6", "--task", task, "--model", "mock:reference",
                                    "--output-dir", directory, "--repeat", "3", "--workers", "3")
            final = json.loads(out.strip().splitlines()[-1])
            saved = json.loads(Path(final["batch_file"]).read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual((final["status"], saved["workers"], len(saved["attempts"])), ("completed", 3, 3))
        self.assertNotIn("adaptive_concurrency", saved)
        self.assertNotIn("concurrency", final)

    def test_adaptive_flag_wraps_local_provider(self):
        built = []
        real = ratelimit.LimitedProvider

        def spy(inner, gate):
            built.append((type(inner).__name__, gate.max_concurrency))
            return real(inner, gate)

        task = suite_tasks("v6")[0].metadata["id"]
        refused = urllib.error.URLError("connection refused (patched, offline)")
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch("harness.agent.ratelimit.LimitedProvider", side_effect=spy), \
                mock.patch("urllib.request.urlopen", side_effect=refused):
            code, out, _ = self.cli("run", "--suite", "v6", "--task", task, "--model", "local:m",
                                    "--base-url", "http://127.0.0.1:9/v1", "--output-dir", directory,
                                    "--repeat", "2", "--workers", "2", "--adaptive-concurrency")
            final = json.loads(out.strip().splitlines()[-1])
            saved = json.loads(Path(final["batch_file"]).read_text(encoding="utf-8"))
        self.assertEqual(code, 2)  # the patched endpoint refuses: unscored provider_error, nothing retried
        self.assertEqual(built, [("LocalProvider", 2)] * 2)
        self.assertEqual({a["status"] for a in saved["attempts"]}, {"provider_error"})
        self.assertEqual(saved["adaptive_concurrency"]["max_concurrency"], 2)
        self.assertEqual(final["concurrency"]["admitted"], 2)
        self.assertEqual(final["concurrency"]["in_flight"], 0)


if __name__ == "__main__":
    unittest.main()
