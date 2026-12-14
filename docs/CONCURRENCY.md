# Parallel batches and adaptive rate limiting

Both features are opt-in. With the defaults (`--workers 1`, no
`--adaptive-concurrency`, no `LimitedProvider`) a batch runs exactly as
before: one attempt at a time, no admission gate, and `batch.json` gains no
new fields. The only change every run sees is a new summary field,
`admission_wait_s`, which is `0.0` when no limiter is used.

Neither feature changes what the model sees or how it is graded. Prompts,
tool schemas, sampling parameters, `provider.describe()` and therefore the run
config and its fingerprint are identical with and without them. Grading
stays in `loop.run`, one attempt per thread, with its own simulator.

## Command line

```bash
# Four attempts at a time, every request gated by one shared adaptive limiter.
python -m harness.cli run --suite v6 --model local:muse-ember-1.1 \
  --base-url https://api.meta.ai/v1 --repeat 3 \
  --workers 4 --adaptive-concurrency --provider-retries 1
```

- `--workers N` (1 to 64) runs up to N planned attempts of the batch at once.
  It is refused with `--budget`, `--show`, `chatgpt:` models and
  `--surface browser` (see Limitations).
- `--adaptive-concurrency` (`local:` models only) wraps each attempt's
  provider in a `LimitedProvider` that shares one `AdaptiveLimiter` with
  `max_concurrency = N`. Its settings are written to `batch.json` as
  `adaptive_concurrency`. Its counters (admitted, throttled, responses with or
  without headers, increases, decreases, peak in flight, total admission wait)
  are printed in the final JSON line as `concurrency`.

## How the limiter decides

One `AdaptiveLimiter` covers one rate-limit scope. Meta Model API limits apply
per team and per model ([pricing and rate limits](https://dev.meta.ai/docs/pricing-rate-limits)),
so every worker that sends requests for the same team and model must share
one limiter object.

| Signal | Effect |
|---|---|
| Start | `initial_concurrency` requests in flight (default `min(2, max)`) |
| Reply with `x-ratelimit-*` headers | Requests in flight capped by `remaining_requests` minus a 5% reserve and by `(remaining_tokens - 5% reserve) / tokens-per-request estimate`. Request starts spaced `window_s / (limit_requests * 0.95)` apart (60 s / 142.5 for a 150 RPM model) |
| Remaining quota inside the reserve | No new request until the estimated refill time has passed (deficit / limit x 60 s, at most one window), then one probe request |
| Throttle-free successes while saturated | Limit +1, at most once per `recovery_interval_s` (10 s), never above `max_concurrency` |
| HTTP 429 or 503 | Limit halved (at most once per `recovery_interval_s`, floor `min_concurrency`). Every worker pauses for `Retry-After` (or `rate_limit_reset_s`), or without one for `min(60, 2^(n-1))` s plus up to 1 s of jitter. Every pause is capped at `max_cooldown_s` (600 s) |
| Reply without the headers | Fallback mode: at most `fallback_concurrency` (default the initial value) in flight and `fallback_interval_s` (1 s) between starts, until a reply carries the headers again |
| Snapshot older than `window_s` (60 s) | It no longer binds (the window has refilled) |
| Waiting longer than `max_admission_wait_s` (900 s) | `AdmissionTimeout`, an unscored `provider_error`. The request is never sent |
| `limiter.close()` | Every waiting request ends with `AdmissionClosed` (unscored) |

The tokens-per-request estimate starts at 32,768 and follows reported usage
(exponential moving average, weight 0.2). Header values that are missing,
negative or not integers are treated as absent; a remaining count above its
limit is clamped to the limit. Only the four integer counts are kept.

Waiting uses a FIFO ticket queue, so no request can be overtaken
indefinitely. A waiter re-checks its condition at least once a second, so a
missed wake-up or a time-based change (cooldown over, snapshot stale) cannot
leave it stuck. A permit is returned on every exit path, including
exceptions that are not provider errors.

## Retries, budgets and evidence

The limiter never retries or re-sends anything. A throttled request is
re-raised to the agent loop unchanged. Whether it is sent again is decided only
by the run's `provider_retries`: each retry is logged as a `provider_retry`
event, charged to the budget at its worst case, and the loop also honours
`Retry-After` (capped at 60 s). With `provider_retries 0` a 429 ends the
attempt as an unscored `provider_error`. It is retained, never re-run by
`--resume`, and never a model score. A 429 whose quota resets more than 10
minutes away is non-transient and stops the batch as `provider_quota`, as
before.

Time spent queued for admission is not model time. The loop subtracts it from
the attempt's wall-clock timeout, as it does retry sleeps, and records it as
`admission_wait_s` (it is included in `duration_s`). The per-request
`call_timeout` starts only once the request is admitted.

## Parallel batches

`batch.run_batch(..., workers=N)` runs attempts on N threads. batch.json,
`on_result` and every stop decision stay on the calling thread, so the record
is never written concurrently. The accounting matches the sequential path,
with these differences:

- Attempts are appended in completion order. When several finish together
  they are appended in plan order.
- After a stop (budget, provider quota, disk pressure), attempts that are
  already running finish and keep their own status. Only attempts that have
  not started become `not_run`.
- If `on_result` raises, no further attempt starts. The running ones are
  recorded and then the exception is re-raised. Unstarted attempts stay
  unrecorded so `--resume` runs them.
- On Ctrl-C every running attempt is recorded `interrupted` and the batch
  `interrupted`. Their threads may still finish the HTTP request in flight
  (bounded by `call_timeout`). An evidence file they write afterwards is
  never adopted over the `interrupted` record.
- `batch.json` records `workers` (new batches) or appends to
  `resumed_with_workers` (resumed batches) when N > 1.

## Opting in from the Ember runner

The Ember sweep runner (`scripts/run_ember_sweep.py`) is an operator script
that is not in this repository. It already runs task/effort jobs on a
`ThreadPoolExecutor(max_workers=12)` with one `BudgetLedger` per attempt and
a shared `PacedProvider(provider, 0.6, *PACE)`. To use the adaptive limiter,
create one limiter for the team and model, and wrap the provider with it:

```python
from harness.agent.ratelimit import LimitedProvider, shared_limiter

WORKERS = 12
# One scope per team and model: every job of this process shares it.
LIMITER = shared_limiter("api.meta.ai/" + MODEL, max_concurrency=WORKERS)

# in attempt(): replaces PacedProvider(provider, 0.6, *PACE)
provider = LimitedProvider(provider, LIMITER)

# wherever HALT.set() is called, also stop the requests still queued:
LIMITER.close()
```

Keep `ThreadPoolExecutor(max_workers=WORKERS)`. The limiter caps requests in
flight, not jobs. To also run the three repeats of a job concurrently, pass
`workers=3` to `batch.run_batch`; the per-attempt ledgers make that safe.
`PacedProvider` can stay inside the `LimitedProvider` as a fixed floor on
spacing. `last_rate_limit` is found through wrappers that keep their provider
in `.inner`.

Do not switch a sweep that is already running. The runner pins its own
sha256 and `harness_source_sha256` in `plan.json` and refuses to mix plans.
Recordings also pin `harness_source_sha256`. Start the adaptive configuration
in a new output directory, as a new cohort, and record the limiter settings
(`LIMITER.settings()`) in its plan.

## Limitations

- Coordination is per process. Two processes (or machines) on the same team
  each run their own limiter. They see each other only through the shared
  `remaining` headers and through 429s.
- Meta sends no reset header for these limits, so refill times are estimated
  from a 60 s window (`window_s`). If the server's window differs, the
  estimate is off, and 429s with `Retry-After` remain the backstop.
- `BudgetLedger` reserves one request at a time and must not be shared by
  concurrent attempts. The CLI therefore refuses `--workers > 1` with
  `--budget`. Per-attempt ledgers (as in the Ember runner) enforce
  per-attempt limits, but not a batch-wide token or spending ceiling.
- A request that ends in `AdmissionTimeout` or `AdmissionClosed` was reserved
  by the budget before admission. It is charged at its worst case like any
  provider error, which over-counts unverified spend.
- `run-plan` (`harness/multirun.py`) is not wired to the limiter. It still
  uses `min_request_interval_s` pacing.
- The browser surface and `chatgpt:` models are sequential only.
- The limiter is tested offline: a fake clock for the policy, scripted
  providers for thread safety, and a patched `urlopen` for header capture. It
  has not been exercised against the live Meta Model API.
