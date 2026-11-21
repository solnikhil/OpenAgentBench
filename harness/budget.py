"""Runtime budgets for chargeable model requests, enforced before each request.

A ``BudgetLedger`` is consulted before every provider request and updated
after it. It stops BEFORE a request whose worst-case cost or token use could
exceed an authorized bound, and it fails closed whenever it cannot account
for a request it allowed.

Worst-case input bound
----------------------
Before a request the ledger computes an upper bound on billable input
tokens: the UTF-8 byte length of the JSON-serialized messages and tool
schemas, plus a declared per-call overhead (chat-template and tool-rendering
tokens, ``input_overhead_tokens_per_call``, default 512) and 16 tokens per
message. This is a bound only under an explicit assumption: every billed
non-special input token encodes at least one byte of the text the harness
sent, and the provider adds no hidden prompt larger than the declared
overhead. Byte-level BPE and SentencePiece-with-byte-fallback tokenizers
satisfy the first part. A provider that bills hidden prompts, reasoning or
cached-context tokens outside these terms does not, and must not be run
under a budget (``bound_supported: false`` in the budget file refuses it).

Worst-case output is the ``max_tokens`` sent with the request. A response
whose reported usage exceeds either bound proves the assumption false for
that provider: it is charged as reported and budgeted execution stops
(``budget_unverifiable``).

Accounting
----------
- Observed cost uses the provider-reported prompt/completion tokens and the
  explicit, versioned price. Nothing is fetched or guessed.
- A response without usable token counts is charged at its worst case as
  ``unverified_usd`` and stops budgeted execution: unknown usage is never
  treated as zero.
- A provider error after the request was sent is charged at its worst case
  (the request may have been billed) as ``unverified_usd``.
- The reservation for an in-flight request is persisted before the request.
  If the process dies mid-request, resuming converts it into unverified spend.
- The harness makes one HTTP request per model call attempt. Declared
  transient retries (``provider_retries``) are each reserved before sending,
  logged as ``provider_retry``, and charged to the ledger at worst case on
  failure. A provider SDK or proxy that retries internally violates this and
  must not be used.

Pricing and usage semantics
---------------------------
Prices are USD per million tokens, explicit and versioned. Pricing schema
"2" adds an optional ``cached_input_per_mtok`` (at most the input price);
schema "1" files have none and every input token is priced as uncached (the
conservative reading). Cached tokens are counted only when the provider's
capability declaration says it reports them in
``prompt_tokens_details.cached_tokens``; reasoning tokens are billed as
output, either inside ``completion_tokens`` or, when declared
``separate_field``, added from ``completion_tokens_details``. Worst-case
reservations always price input at the full (uncached) rate. Usage that
cannot be read under the declared semantics is unknown: it is charged at the
worst case, never as zero. This is a token bound under declared assumptions,
not a universal monetary guarantee.

Statuses: ``token_limit`` (an attempt-level token cap stopped the attempt; a
scored outcome like ``step_limit``), ``budget_stopped`` (a batch-level token
or spending ceiling would be exceeded; unscored, the batch stops) and
``budget_unverifiable`` (usage missing or a bound violated; unscored, the
batch stops).
"""
import json
import math
from pathlib import Path

PRICING_SCHEMA_VERSION = "2"
PRICING_SCHEMA_VERSIONS = ("1", "2")
BUDGET_SCHEMA_VERSION = "1"
LEDGER_SCHEMA_VERSION = "1"
DEFAULT_OVERHEAD = 512
PER_MESSAGE_OVERHEAD = 16
BUDGET_KEYS = {"schema_version", "spending_limit_usd", "max_total_tokens_per_attempt",
               "max_total_tokens_per_batch", "max_input_tokens_per_call",
               "max_output_tokens_per_call", "input_overhead_tokens_per_call",
               "bound_supported", "authorized_by", "authorization_note"}
LEDGER_COUNTERS = ("observed_usd", "unverified_usd", "observed_input_tokens",
                   "observed_output_tokens", "unverified_tokens", "requests",
                   "requests_without_usage", "provider_errors", "bound_violations",
                   "observed_cached_input_tokens")


class BudgetStop(Exception):
    """Raised before (or right after) a request that the budget does not permit."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status
        self.reason = reason


class BudgetDefinitionError(ValueError):
    pass


def _number(value, name, integer=False, positive=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or (integer and not isinstance(value, int)) or (value <= 0 if positive else value < 0):
        raise BudgetDefinitionError(f"{name} must be a finite {'positive' if positive else 'non-negative'} "
                                    f"{'integer' if integer else 'number'}")
    return value


def validate_pricing(data, where="pricing"):
    """Versioned pricing: explicit, dated inputs. Returns the models table."""
    if not isinstance(data, dict) or data.get("schema_version") not in PRICING_SCHEMA_VERSIONS:
        raise BudgetDefinitionError(f"{where}: schema_version must be one of {PRICING_SCHEMA_VERSIONS}")
    required = {"schema_version", "pricing_version", "currency", "source", "effective_date", "models"}
    if set(data) != required:
        raise BudgetDefinitionError(f"{where}: needs exactly {sorted(required)}")
    for key in ("pricing_version", "source", "effective_date"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise BudgetDefinitionError(f"{where}: {key} must be a non-empty string")
    if data["currency"] != "USD":
        raise BudgetDefinitionError(f"{where}: currency must be USD")
    if not isinstance(data["models"], dict) or not data["models"]:
        raise BudgetDefinitionError(f"{where}: models must be a non-empty object")
    allowed = {"input_per_mtok", "output_per_mtok"} | (
        {"cached_input_per_mtok"} if data["schema_version"] == "2" else set())
    for model, price in data["models"].items():
        if not isinstance(price, dict) or not {"input_per_mtok", "output_per_mtok"} <= set(price) \
                or set(price) - allowed:
            raise BudgetDefinitionError(f"{where}: {model!r} needs input_per_mtok and output_per_mtok"
                                        + (" (and optionally cached_input_per_mtok)" if data["schema_version"] == "2"
                                           else "; cached prices need pricing schema 2"))
        for key in price:
            _number(price[key], f"{model}.{key}", positive=False)
        if price.get("cached_input_per_mtok", 0) > price["input_per_mtok"]:
            raise BudgetDefinitionError(f"{where}: {model!r} cached input price exceeds the input price")
    return data["models"]


def load_pricing_file(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BudgetDefinitionError(f"pricing file {path}: {type(exc).__name__}") from None
    validate_pricing(data, str(path))
    return data


def validate_budget(data):
    if not isinstance(data, dict) or data.get("schema_version") != BUDGET_SCHEMA_VERSION:
        raise BudgetDefinitionError(f"budget schema_version must be {BUDGET_SCHEMA_VERSION!r}")
    if set(data) - BUDGET_KEYS:
        raise BudgetDefinitionError(f"unknown budget keys {sorted(set(data) - BUDGET_KEYS)}")
    _number(data.get("max_output_tokens_per_call"), "max_output_tokens_per_call", integer=True)
    for key in ("max_total_tokens_per_attempt", "max_total_tokens_per_batch", "max_input_tokens_per_call"):
        if data.get(key) is not None:
            _number(data[key], key, integer=True)
    if data.get("spending_limit_usd") is not None:
        _number(data["spending_limit_usd"], "spending_limit_usd", positive=False)
        if data["spending_limit_usd"] == 0 and not any(
                data.get(k) is not None for k in ("max_total_tokens_per_batch", "max_total_tokens_per_attempt")):
            raise BudgetDefinitionError("spending_limit_usd of 0 requires a token ceiling")
    if "input_overhead_tokens_per_call" in data:
        _number(data["input_overhead_tokens_per_call"], "input_overhead_tokens_per_call",
                integer=True, positive=False)
    if data.get("bound_supported", True) is not True:
        raise BudgetDefinitionError("this provider does not support a defensible worst-case bound; "
                                    "budgeted execution is refused (fail closed)")
    if data.get("spending_limit_usd") is not None and not (
            isinstance(data.get("authorized_by"), str) and data["authorized_by"].strip()):
        raise BudgetDefinitionError("a spending limit needs authorized_by (who authorized the spend)")
    if not any(data.get(k) is not None for k in ("spending_limit_usd", "max_total_tokens_per_batch",
                                                 "max_total_tokens_per_attempt")):
        raise BudgetDefinitionError("a budget needs a spending limit or a token ceiling")
    return data


def upper_bound_input_tokens(messages, tools, overhead=DEFAULT_OVERHEAD):
    payload = json.dumps({"messages": messages, "tools": tools}, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8", errors="surrogatepass")
    return len(payload) + overhead + PER_MESSAGE_OVERHEAD * len(messages)


def call_tokens(usage):
    """(input, output) tokens from a usage object, or None when not both known."""
    if not isinstance(usage, dict):
        return None
    tokens_in = usage.get("prompt_tokens", usage.get("input_tokens"))
    tokens_out = usage.get("completion_tokens", usage.get("output_tokens"))
    if not all(isinstance(t, int) and not isinstance(t, bool) and t >= 0 for t in (tokens_in, tokens_out)):
        return None
    return tokens_in, tokens_out


def _write(path, data):
    from harness.batch import write_json_atomic
    write_json_atomic(path, data)


class BudgetLedger:
    """Cumulative, persisted accounting for one evaluation batch (or plan)."""

    def __init__(self, budget, price=None, pricing_version=None, path=None, state=None, capabilities=None):
        self.budget = validate_budget(dict(budget))
        self.capabilities = dict(capabilities) if capabilities else None
        if self.budget.get("spending_limit_usd") is not None and price is None:
            raise BudgetDefinitionError("a spending limit needs an explicit price for the model; "
                                        "prices are never fetched or guessed")
        if price is not None:
            for key in ("input_per_mtok", "output_per_mtok"):
                _number(price.get(key), key, positive=False)
            if "cached_input_per_mtok" in price:
                _number(price["cached_input_per_mtok"], "cached_input_per_mtok", positive=False)
                if price["cached_input_per_mtok"] > price["input_per_mtok"]:
                    raise BudgetDefinitionError("cached input price exceeds the input price")
        self.price = dict(price) if price is not None else None
        self.pricing_version = pricing_version
        self.path = Path(path) if path is not None else None
        self.state = {k: 0 for k in LEDGER_COUNTERS}
        self.state.update({"schema_version": LEDGER_SCHEMA_VERSION, "pending": None, "events": []})
        if state is not None:
            self._restore(state)
        self.attempt_tokens = 0
        self._persist()

    # ------------------------------------------------------------ persistence
    def _restore(self, state):
        if not isinstance(state, dict) or state.get("schema_version") != LEDGER_SCHEMA_VERSION:
            raise BudgetDefinitionError("unreadable budget ledger")
        for key in LEDGER_COUNTERS:
            self.state[key] = state.get(key, 0)
        self.state["events"] = list(state.get("events", []))
        pending = state.get("pending")
        if pending:
            # A request was in flight when the process stopped: it may have
            # been billed, so its worst case is charged.
            self._charge_unverified(pending, "interrupted_request")

    @staticmethod
    def _stored(path):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("budget"), dict):
            raise BudgetDefinitionError(f"budget ledger {path} is unreadable; refusing to resume")
        return data

    @classmethod
    def reopen(cls, path, price=None, pricing_version=None, capabilities=None):
        """Resume a ledger under the budget it stored (a plan or manifest already pins that budget)."""
        return cls.resume(path, cls._stored(path)["budget"], price, pricing_version, capabilities)

    @classmethod
    def resume(cls, path, budget, price=None, pricing_version=None, capabilities=None):
        data = cls._stored(path)
        if data.get("budget") != validate_budget(dict(budget)):
            raise BudgetDefinitionError("resumed budget differs from the original batch budget")
        if data.get("price") != (dict(price) if price is not None else None):
            raise BudgetDefinitionError("resumed price differs from the original batch price")
        if data.get("capabilities") != (dict(capabilities) if capabilities else None):
            raise BudgetDefinitionError("resumed provider capabilities differ from the original batch")
        return cls(budget, price, pricing_version, path, data.get("ledger"), capabilities)

    def _persist(self):
        if self.path is not None:
            _write(self.path, self.snapshot())

    def snapshot(self):
        return {"schema_version": LEDGER_SCHEMA_VERSION, "budget": self.budget, "price": self.price,
                "pricing_version": self.pricing_version, "capabilities": self.capabilities,
                "ledger": dict(self.state),
                "committed_usd": self.committed_usd(), "committed_tokens": self.committed_tokens(),
                "cost_kind": {"observed_usd": "observed from provider-reported usage",
                              "unverified_usd": "worst-case charge for requests whose usage is unknown"}}

    # ------------------------------------------------------------- accounting
    def _cost(self, tokens_in, tokens_out, cached=0):
        from harness.agent.provider_contract import cost_usd
        return cost_usd(self.price, tokens_in, cached, tokens_out)

    def committed_usd(self):
        pending = self.state.get("pending") or {}
        return self.state["observed_usd"] + self.state["unverified_usd"] + pending.get("worst_usd", 0.0)

    def committed_tokens(self):
        pending = self.state.get("pending") or {}
        return (self.state["observed_input_tokens"] + self.state["observed_output_tokens"]
                + self.state["unverified_tokens"] + pending.get("worst_tokens", 0))

    def _charge_unverified(self, pending, reason):
        self.state["unverified_usd"] += pending["worst_usd"]
        self.state["unverified_tokens"] += pending["worst_tokens"]
        self.state["events"].append({"kind": reason, "worst_usd": pending["worst_usd"],
                                     "worst_tokens": pending["worst_tokens"]})
        self.state["pending"] = None

    def begin_attempt(self):
        self.attempt_tokens = 0

    @property
    def max_output_tokens(self):
        return self.budget["max_output_tokens_per_call"]

    def before_call(self, messages, tools):
        """Reserve the worst case of the next request or raise BudgetStop."""
        if self.state.get("pending"):
            raise BudgetStop("budget_unverifiable", "a previous request was never accounted")
        tokens_in = upper_bound_input_tokens(messages, tools, self.budget.get(
            "input_overhead_tokens_per_call", DEFAULT_OVERHEAD))
        tokens_out = self.max_output_tokens
        worst_tokens = tokens_in + tokens_out
        worst_usd = self._cost(tokens_in, tokens_out)
        cap = self.budget.get("max_input_tokens_per_call")
        if cap is not None and tokens_in > cap:
            raise BudgetStop("token_limit", f"input upper bound {tokens_in} exceeds per-call cap {cap}")
        cap = self.budget.get("max_total_tokens_per_attempt")
        if cap is not None and self.attempt_tokens + worst_tokens > cap:
            raise BudgetStop("token_limit", f"next request could exceed the per-attempt cap {cap}")
        cap = self.budget.get("max_total_tokens_per_batch")
        if cap is not None and self.committed_tokens() + worst_tokens > cap:
            raise BudgetStop("budget_stopped", f"next request could exceed the batch token ceiling {cap}")
        limit = self.budget.get("spending_limit_usd")
        if limit is not None and self.committed_usd() + worst_usd > limit:
            raise BudgetStop("budget_stopped", f"next request could exceed the spending limit {limit}")
        self.state["pending"] = {"worst_input_tokens": tokens_in, "worst_output_tokens": tokens_out,
                                 "worst_tokens": worst_tokens, "worst_usd": worst_usd}
        self.state["requests"] += 1
        self._persist()
        return self.state["pending"]

    def after_call(self, usage):
        pending = self.state["pending"]
        cached = 0
        if self.capabilities is not None:
            from harness.agent.provider_contract import billed_tokens
            billed = billed_tokens(usage, self.capabilities)
            tokens = None if billed is None else (billed[0], billed[2])
            cached = 0 if billed is None else billed[1]
        else:
            tokens = call_tokens(usage)
        if tokens is None:
            self.state["requests_without_usage"] += 1
            self.attempt_tokens += pending["worst_tokens"]
            self._charge_unverified(pending, "missing_usage")
            self._persist()
            raise BudgetStop("budget_unverifiable", "provider reported no usable token usage")
        tokens_in, tokens_out = tokens
        self.state["observed_input_tokens"] += tokens_in
        self.state["observed_output_tokens"] += tokens_out
        self.state["observed_usd"] += self._cost(tokens_in, tokens_out, cached)
        self.state["observed_cached_input_tokens"] += cached
        self.attempt_tokens += tokens_in + tokens_out
        self.state["pending"] = None
        if tokens_in > pending["worst_input_tokens"] or tokens_out > pending["worst_output_tokens"]:
            self.state["bound_violations"] += 1
            self.state["events"].append({"kind": "bound_violated", "input": tokens_in, "output": tokens_out,
                                         "bound_input": pending["worst_input_tokens"],
                                         "bound_output": pending["worst_output_tokens"]})
            self._persist()
            raise BudgetStop("budget_unverifiable", "reported usage exceeded the worst-case bound")
        self._persist()

    def on_provider_error(self):
        pending = self.state.get("pending")
        if pending:
            self.state["provider_errors"] += 1
            self.attempt_tokens += pending["worst_tokens"]
            self._charge_unverified(pending, "provider_error")
            self._persist()


def ledger_for(budget_path, pricing_path, model, ledger_path, resume=False, capabilities=None):
    """Construct a ledger from files: the price for ``model`` must be listed explicitly."""
    try:
        budget = json.loads(Path(budget_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BudgetDefinitionError(f"budget file {budget_path}: {type(exc).__name__}") from None
    price, version = None, None
    if pricing_path is not None:
        pricing = load_pricing_file(pricing_path)
        name = model.split(":", 1)[1] if model.startswith(("local:", "chatgpt:")) else model
        if name not in pricing["models"]:
            raise BudgetDefinitionError(f"pricing file lists no price for {name!r}")
        price, version = pricing["models"][name], pricing["pricing_version"]
    if resume:
        return BudgetLedger.resume(ledger_path, budget, price, version, capabilities=capabilities)
    return BudgetLedger(budget, price, version, ledger_path, capabilities=capabilities)
