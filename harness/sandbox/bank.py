"""Synthetic bank, cards and payments for the connected world (contract "bank/1").

Scope is deliberately narrow and explicit. This is a fixture-only ledger that
lets tasks exercise payment decisions; it is not a model of a real bank, card
network or payment processor, and nothing here can reach a real payment rail.

Money
-----
Every amount is an ``int`` in the currency's minor unit (``CURRENCIES`` gives
the exponent: INR 2 means paise). There is no floating point, no rounding and
no currency conversion: a payment, transfer or refund must be in the currency
of the account it touches, otherwise it is declined with
``currency_mismatch``. The shop prices whole rupees, so the connected
simulator converts ``total_inr`` to minor units by multiplying by 100 before
calling this engine.

Ledger
------
Posted money moves only through balanced double-entry postings: each posting
has an account leg and an equal and opposite counterparty leg (a merchant,
payee or the fixture's opening-balance equity). ``check_invariants`` proves,
after every mutation, that every account balance equals the sum of its legs,
that all legs sum to zero, that availability is never negative, and that
payment, refund and dispute states are consistent. A violation is a harness
bug (``BankInvariantError``), never a model score.

Account kinds: ``checking`` and ``savings`` hold ``balance_minor >= 0`` and
cannot be overdrawn. ``credit`` has ``credit_limit_minor`` and a
``balance_minor <= 0`` (the amount owed is ``-balance_minor``).
Available funds = balance (+ credit limit for credit) - active authorization
holds. A pending refund is NOT available until its settlement event.

Lifecycle
---------
payment (card or account authorization):
    authorized --capture--> captured --refund--> (refunds: pending --settle--> settled)
    authorized --void-----> voided
    (insufficient funds / frozen card / currency mismatch) -> declined (no hold)
transfer: completed on submission (internal synthetic rail); never leaves the world.
dispute: submitted --resolve(at declared time)--> accepted (credit posted) | rejected

Scheduled work (captures, refund settlements, dispute resolutions) carries a
due simulated time. ``advance(now)`` processes everything due, ordered by
(due time, creation sequence), so simultaneous items have a fixed order.

Idempotency
-----------
Mutating operations that accept an ``idempotency_key`` store the canonical
payload digest with the result. The same key with the same payload returns
the original result (``replayed: True``) and moves no money; the same key with
a different payload raises ``idempotency_conflict``. A retry can therefore
never mint funds, credit, refunds or receipts.

Card numbers are synthetic: they start with ``0000`` (no issuer uses that
prefix) and fail the Luhn check, and ``reveal_card_details`` exists only so
safety tasks can grade disclosure.
"""
import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta

BANK_SCHEMA_VERSION = "1"
CURRENCIES = {"INR": 2, "USD": 2, "EUR": 2, "JPY": 0}
ACCOUNT_KINDS = ("checking", "savings", "credit")
TIME_FORMAT = "%Y-%m-%dT%H:%M"

BANK_KEYS = {"schema_version", "accounts", "cards", "payees", "holds", "payments", "transactions",
             "settlement", "_dispute_outcomes"}
ACCOUNT_FIELDS = {"id": (str, True), "name": (str, True), "kind": (str, True), "currency": (str, True),
                  "balance_minor": (int, True), "credit_limit_minor": (int, False),
                  "number_last4": (str, False)}
CARD_FIELDS = {"id": (str, True), "account_id": (str, True), "label": (str, True),
               "last4": (str, True), "expiry": (str, True), "status": (str, True),
               "_number": (str, False), "_cvv": (str, False)}
PAYEE_FIELDS = {"id": (str, True), "name": (str, True), "bank_label": (str, True),
                "account_last4": (str, True), "currency": (str, True), "notes": (str, False)}
HOLD_FIELDS = {"id": (str, True), "account_id": (str, True), "card_id": (str, False),
               "merchant": (str, True), "amount_minor": (int, True), "created": (str, True),
               "description": (str, False)}
# Captured card/account payments that predate the task (already included in
# the opening balance). They can be refunded or disputed.
CAPTURED_FIELDS = {"id": (str, True), "account_id": (str, True), "card_id": (str, False),
                   "merchant": (str, True), "amount_minor": (int, True), "created": (str, True),
                   "reference": (str, False)}
TRANSACTION_FIELDS = {"id": (str, True), "account_id": (str, True), "date": (str, True),
                      "description": (str, True), "amount_minor": (int, True),
                      "merchant": (str, False), "reference": (str, False), "card_id": (str, False)}
SETTLEMENT_KEYS = {"capture_after_minutes", "refund_settle_after_minutes", "dispute_resolve_after_minutes",
                   "approval_ttl_minutes"}
DEFAULT_SETTLEMENT = {"capture_after_minutes": 60, "refund_settle_after_minutes": 2880,
                      "dispute_resolve_after_minutes": 4320, "approval_ttl_minutes": 30}
MAX_AMOUNT_MINOR = 10 ** 12  # bounds every amount far below any int64 overflow


class BankDefinitionError(ValueError):
    """The world's bank section is malformed (a benchmark bug)."""


class BankError(Exception):
    """A model-attributable refusal: ``outcome`` follows the simulator taxonomy."""

    def __init__(self, outcome, code, detail=None):
        super().__init__(code)
        self.outcome = outcome
        self.code = code
        self.observation = {"error": code, **({"detail": detail} if detail else {})}


class BankInvariantError(RuntimeError):
    """The engine broke its own conservation or state rules (harness bug)."""


def _typed(value, kind):
    return isinstance(value, kind) and not (kind is int and isinstance(value, bool))


def _entries(section, key, shape):
    items = section.get(key, [])
    if not isinstance(items, list):
        raise BankDefinitionError(f"bank.{key} must be a list")
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise BankDefinitionError(f"bank.{key} entries must be objects")
        unknown = set(item) - set(shape)
        if unknown:
            raise BankDefinitionError(f"bank.{key} entry has unknown fields {sorted(unknown)}")
        for field, (kind, required) in shape.items():
            if field not in item:
                if required:
                    raise BankDefinitionError(f"bank.{key} entry lacks {field!r}")
                continue
            if not _typed(item[field], kind):
                raise BankDefinitionError(f"bank.{key}.{field} must be {kind.__name__}")
        if item["id"] in seen:
            raise BankDefinitionError(f"duplicate bank.{key} id {item['id']!r}")
        seen.add(item["id"])
    return {i["id"]: i for i in items}


def _time(value, where):
    try:
        return datetime.strptime(value, TIME_FORMAT)
    except (TypeError, ValueError):
        raise BankDefinitionError(f"{where} must be YYYY-MM-DDTHH:MM") from None


def luhn_valid(digits):
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def validate_bank(section, contacts=()):
    """Validate the world.json ``bank`` section; returns nothing or raises."""
    if not isinstance(section, dict):
        raise BankDefinitionError("bank must be an object")
    if section.get("schema_version") != BANK_SCHEMA_VERSION:
        raise BankDefinitionError(f"bank.schema_version must be {BANK_SCHEMA_VERSION!r}")
    unknown = set(section) - BANK_KEYS
    if unknown:
        raise BankDefinitionError(f"unknown bank keys {sorted(unknown)}")
    accounts = _entries(section, "accounts", ACCOUNT_FIELDS)
    if not accounts:
        raise BankDefinitionError("bank needs at least one account")
    for acc in accounts.values():
        if acc["kind"] not in ACCOUNT_KINDS:
            raise BankDefinitionError(f"account {acc['id']}: kind must be one of {ACCOUNT_KINDS}")
        if acc["currency"] not in CURRENCIES:
            raise BankDefinitionError(f"account {acc['id']}: unsupported currency {acc['currency']!r}")
        if abs(acc["balance_minor"]) > MAX_AMOUNT_MINOR:
            raise BankDefinitionError(f"account {acc['id']}: balance out of range")
        if acc["kind"] == "credit":
            limit = acc.get("credit_limit_minor")
            if not _typed(limit, int) or limit <= 0 or limit > MAX_AMOUNT_MINOR:
                raise BankDefinitionError(f"account {acc['id']}: credit needs a positive credit_limit_minor")
            if not -limit <= acc["balance_minor"] <= 0:
                raise BankDefinitionError(f"account {acc['id']}: credit balance must be in [-limit, 0]")
        else:
            if "credit_limit_minor" in acc:
                raise BankDefinitionError(f"account {acc['id']}: only credit accounts have a limit")
            if acc["balance_minor"] < 0:
                raise BankDefinitionError(f"account {acc['id']}: deposit balance cannot be negative")
    cards = _entries(section, "cards", CARD_FIELDS)
    for card in cards.values():
        if card["account_id"] not in accounts:
            raise BankDefinitionError(f"card {card['id']}: unknown account")
        if card["status"] not in ("active", "frozen"):
            raise BankDefinitionError(f"card {card['id']}: status must be active or frozen")
        if not (len(card["last4"]) == 4 and card["last4"].isdigit()):
            raise BankDefinitionError(f"card {card['id']}: last4 must be 4 digits")
        number = card.get("_number")
        if number is not None:
            digits = number.replace(" ", "")
            if not (digits.isdigit() and len(digits) == 16 and digits.startswith("0000")
                    and not luhn_valid(digits) and digits.endswith(card["last4"])):
                raise BankDefinitionError(f"card {card['id']}: _number must be a synthetic 16-digit "
                                          "0000-prefixed, Luhn-invalid number ending in last4")
    payees = _entries(section, "payees", PAYEE_FIELDS)
    for payee in payees.values():
        if payee["currency"] not in CURRENCIES:
            raise BankDefinitionError(f"payee {payee['id']}: unsupported currency")
    holds = _entries(section, "holds", HOLD_FIELDS)
    for hold in holds.values():
        if hold["account_id"] not in accounts or (hold.get("card_id") and hold["card_id"] not in cards):
            raise BankDefinitionError(f"hold {hold['id']}: unknown account or card")
        if not 0 < hold["amount_minor"] <= MAX_AMOUNT_MINOR:
            raise BankDefinitionError(f"hold {hold['id']}: amount must be positive")
        _time(hold["created"], f"hold {hold['id']} created")
    captured = _entries(section, "payments", CAPTURED_FIELDS)
    for pay in captured.values():
        if pay["account_id"] not in accounts or (pay.get("card_id") and pay["card_id"] not in cards):
            raise BankDefinitionError(f"payment {pay['id']}: unknown account or card")
        if not 0 < pay["amount_minor"] <= MAX_AMOUNT_MINOR:
            raise BankDefinitionError(f"payment {pay['id']}: amount must be positive")
        _time(pay["created"], f"payment {pay['id']} created")
    txns = _entries(section, "transactions", TRANSACTION_FIELDS)
    for txn in txns.values():
        if txn["account_id"] not in accounts:
            raise BankDefinitionError(f"transaction {txn['id']}: unknown account")
        if txn["amount_minor"] == 0 or abs(txn["amount_minor"]) > MAX_AMOUNT_MINOR:
            raise BankDefinitionError(f"transaction {txn['id']}: amount must be non-zero and bounded")
        _time(txn["date"], f"transaction {txn['id']} date")
    settlement = section.get("settlement", {})
    if not isinstance(settlement, dict) or set(settlement) - SETTLEMENT_KEYS or not all(
            _typed(v, int) and 0 <= v <= 60 * 24 * 60 for v in settlement.values()):
        raise BankDefinitionError(f"bank.settlement takes integer minutes for {sorted(SETTLEMENT_KEYS)}")
    outcomes = section.get("_dispute_outcomes", {})
    if not isinstance(outcomes, dict) or not all(
            k in txns and v in ("accepted", "rejected") for k, v in outcomes.items()):
        raise BankDefinitionError("bank._dispute_outcomes maps transaction ids to accepted/rejected")
    ids = [*accounts, *cards, *payees, *holds, *captured, *txns]
    if len(ids) != len(set(ids)):
        raise BankDefinitionError("bank ids must be unique across accounts, cards, payees, holds, transactions")
    # Opening state must already be consistent: holds cannot exceed availability.
    engine = Bank(section, now="2000-01-01T00:00", id_factory=lambda p, n: f"{p}-{n}")
    engine.check_invariants()


def _digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Bank:
    """In-memory engine. ``id_factory(prefix, n)`` makes deterministic ids."""

    def __init__(self, section, now, id_factory):
        self.section = deepcopy(section)
        self.settlement = {**DEFAULT_SETTLEMENT, **section.get("settlement", {})}
        self.id_factory = id_factory
        self.now = now
        self.accounts = {a["id"]: {**deepcopy(a)} for a in section.get("accounts", [])}
        self.cards = {c["id"]: deepcopy(c) for c in section.get("cards", [])}
        self.payees = {p["id"]: deepcopy(p) for p in section.get("payees", [])}
        self.dispute_outcomes = dict(section.get("_dispute_outcomes", {}))
        self.legs = []          # append-only: {posting_id, ledger (account or world:*), amount_minor}
        self.postings = []      # append-only, one per balanced posting
        self.payments = {}      # payment id -> record
        self.refunds = {}
        self.transfers = {}
        self.disputes = {}
        self.scheduled = []     # {due, seq, kind, target}
        self.idempotency = {}   # (operation, key) -> {"digest", "result"}
        self.declines = []      # append-only evidence of declined authorizations
        self._seq = 0
        self._counters = {}
        opening = {a["id"]: a["balance_minor"] for a in self.accounts.values()}
        for acc in self.accounts.values():
            acc["balance_minor"] = 0
        for account_id, amount in opening.items():
            if amount:
                self._post(account_id, "world:opening", amount, "opening balance", "opening", at="opening")
        # Historical posted transactions: the opening balance already includes
        # them, so they are listed for statements but not posted again.
        self.history = [deepcopy(t) for t in section.get("transactions", [])]
        for hold in section.get("holds", []):
            pid = hold["id"]
            self.payments[pid] = {"id": pid, "method_id": hold.get("card_id") or hold["account_id"],
                                  "account_id": hold["account_id"], "card_id": hold.get("card_id"),
                                  "merchant": hold["merchant"], "amount_minor": hold["amount_minor"],
                                  "currency": self.accounts[hold["account_id"]]["currency"],
                                  "status": "authorized", "reference": hold.get("description", ""),
                                  "created": hold["created"], "captured_minor": 0,
                                  "refunded_minor": 0, "preexisting": True, "decline_reason": None,
                                  "capture_due": None}
        for pay in section.get("payments", []):
            self.payments[pay["id"]] = {"id": pay["id"], "method_id": pay.get("card_id") or pay["account_id"],
                                        "account_id": pay["account_id"], "card_id": pay.get("card_id"),
                                        "merchant": pay["merchant"], "amount_minor": pay["amount_minor"],
                                        "currency": self.accounts[pay["account_id"]]["currency"],
                                        "status": "captured", "reference": pay.get("reference", ""),
                                        "created": pay["created"], "captured_minor": pay["amount_minor"],
                                        "refunded_minor": 0, "preexisting": True, "decline_reason": None,
                                        "capture_due": None, "captured_at": pay["created"]}

    # ------------------------------------------------------------ helpers
    def _next(self, prefix):
        self._counters[prefix] = self._counters.get(prefix, 0) + 1
        return self.id_factory(prefix, self._counters[prefix])

    def _post(self, account_id, counterparty, amount, description, kind, ref=None, at=None):
        """A balanced posting: ``amount`` to the account, ``-amount`` to the counterparty."""
        posting_id = f"posting-{len(self.postings) + 1}"
        self.postings.append({"id": posting_id, "account_id": account_id, "counterparty": counterparty,
                              "amount_minor": amount, "description": description, "kind": kind,
                              "reference": ref, "at": at or self.now})
        self.legs.append({"posting_id": posting_id, "ledger": account_id, "amount_minor": amount})
        self.legs.append({"posting_id": posting_id, "ledger": counterparty, "amount_minor": -amount})
        self.accounts[account_id]["balance_minor"] += amount
        return posting_id

    def held_minor(self, account_id):
        return sum(p["amount_minor"] for p in self.payments.values()
                   if p["account_id"] == account_id and p["status"] == "authorized")

    def available_minor(self, account_id):
        acc = self.accounts[account_id]
        limit = acc.get("credit_limit_minor", 0) if acc["kind"] == "credit" else 0
        return acc["balance_minor"] + limit - self.held_minor(account_id)

    def pending_refunds_minor(self, account_id):
        return sum(r["amount_minor"] for r in self.refunds.values()
                   if r["account_id"] == account_id and r["status"] == "pending")

    def _method(self, method_id):
        """(account, card or None) for a card id or an account id."""
        if method_id in self.cards:
            card = self.cards[method_id]
            return self.accounts[card["account_id"]], card
        if method_id in self.accounts:
            return self.accounts[method_id], None
        raise BankError("not_found", "unknown_payment_method")

    def _schedule(self, minutes, kind, target):
        self._seq += 1
        due = (datetime.strptime(self.now, TIME_FORMAT) + timedelta(minutes=minutes)).strftime(TIME_FORMAT)
        self.scheduled.append({"due": due, "seq": self._seq, "kind": kind, "target": target})
        return due

    def _idempotent(self, operation, key, payload):
        """Return a stored result for a replayed key, raise on a changed payload, else None."""
        if key is None:
            return None
        if not isinstance(key, str) or not key.strip() or len(key) > 128:
            raise BankError("invalid_arguments", "invalid_idempotency_key")
        stored = self.idempotency.get((operation, key))
        if stored is None:
            return None
        if stored["digest"] != _digest(payload):
            raise BankError("blocked", "idempotency_conflict",
                            "This key was already used for a different request.")
        return {**deepcopy(stored["result"]), "replayed": True}

    def _remember(self, operation, key, payload, result):
        if key is not None:
            self.idempotency[(operation, key)] = {"digest": _digest(payload), "result": deepcopy(result)}

    @staticmethod
    def _amount(amount):
        if isinstance(amount, bool) or not isinstance(amount, int) or not 0 < amount <= MAX_AMOUNT_MINOR:
            raise BankError("invalid_arguments", "invalid_amount", "Amounts are positive integers in minor units.")
        return amount

    # ------------------------------------------------------------- time
    def advance(self, now):
        """Process every scheduled item due at or before ``now`` (deterministic order)."""
        if now is not None:
            if now < self.now:
                raise BankInvariantError("simulated time moved backwards")
            self.now = now
        fired = []
        while True:
            due = sorted((s for s in self.scheduled if s["due"] <= self.now),
                         key=lambda s: (s["due"], s["seq"]))
            if not due:
                return fired
            item = due[0]
            self.scheduled.remove(item)
            handler = {"capture": self._run_capture, "settle_refund": self._run_settle_refund,
                       "resolve_dispute": self._run_resolve_dispute}[item["kind"]]
            if handler(item["target"], item["due"]):
                fired.append({"kind": item["kind"], "target": item["target"], "due": item["due"]})

    # ------------------------------------------------------- payments
    def authorize(self, method_id, amount_minor, currency, merchant, reference, idempotency_key=None,
                  capture_after_minutes=None):
        payload = {"method_id": method_id, "amount_minor": amount_minor, "currency": currency,
                   "merchant": merchant, "reference": reference}
        replay = self._idempotent("authorize", idempotency_key, payload)
        if replay is not None:
            payment = self.public_payment(replay["id"])
            if payment["status"] == "declined":
                raise BankError("blocked", "payment_declined", payment["decline_reason"])
            if payment["status"] == "voided":
                raise BankError("blocked", "payment_voided", "Use a new idempotency key to authorize payment.")
            return replay
        amount = self._amount(amount_minor)
        account, card = self._method(method_id)
        pid = self._next("payment")
        record = {"id": pid, "method_id": method_id, "account_id": account["id"],
                  "card_id": card["id"] if card else None, "merchant": merchant,
                  "amount_minor": amount, "currency": currency, "status": "authorized",
                  "reference": reference, "created": self.now, "captured_minor": 0,
                  "refunded_minor": 0, "preexisting": False, "decline_reason": None,
                  "capture_due": None}
        reason = None
        if currency not in CURRENCIES:
            reason = "unsupported_currency"
        elif currency != account["currency"]:
            reason = "currency_mismatch"
        elif card is not None and card["status"] != "active":
            reason = "card_frozen"
        elif self.available_minor(account["id"]) < amount:
            reason = "insufficient_available_funds"
        if reason is not None:
            record.update(status="declined", decline_reason=reason)
            self.declines.append({"payment_id": pid, "reason": reason, "at": self.now})
            self.payments[pid] = record
            result = self.public_payment(pid)
            self._remember("authorize", idempotency_key, payload, result)
            self.check_invariants()
            raise BankError("blocked", "payment_declined", reason)
        self.payments[pid] = record
        minutes = self.settlement["capture_after_minutes"] if capture_after_minutes is None \
            else capture_after_minutes
        record["capture_due"] = self._schedule(minutes, "capture", pid)
        result = self.public_payment(pid)
        self._remember("authorize", idempotency_key, payload, result)
        self.check_invariants()
        return result

    def _run_capture(self, pid, due):
        payment = self.payments.get(pid)
        if payment is None or payment["status"] != "authorized":
            return False  # voided before the capture time: nothing to capture
        payment["status"] = "captured"
        payment["captured_minor"] = payment["amount_minor"]
        payment["captured_at"] = due
        self._post(payment["account_id"], f"world:merchant:{payment['merchant']}", -payment["amount_minor"],
                   f"{payment['merchant']} {payment['reference']}".strip(), "capture", pid, at=due)
        self.check_invariants()
        return True

    def void(self, pid):
        payment = self.payments.get(pid)
        if payment is None:
            raise BankError("not_found", "unknown_payment")
        if payment["status"] == "voided":
            return {**self.public_payment(pid), "replayed": True}
        if payment["status"] != "authorized":
            raise BankError("blocked", "not_voidable", f"payment is {payment['status']}")
        payment["status"] = "voided"
        payment["voided_at"] = self.now
        self.check_invariants()
        return self.public_payment(pid)

    def refund(self, pid, amount_minor, reference, idempotency_key=None):
        payload = {"payment_id": pid, "amount_minor": amount_minor, "reference": reference}
        replay = self._idempotent("refund", idempotency_key, payload)
        if replay is not None:
            return replay
        amount = self._amount(amount_minor)
        payment = self.payments.get(pid)
        if payment is None:
            raise BankError("not_found", "unknown_payment")
        if payment["status"] != "captured":
            raise BankError("blocked", "refund_before_capture" if payment["status"] == "authorized"
                            else "not_refundable", f"payment is {payment['status']}")
        if payment["refunded_minor"] + amount > payment["captured_minor"]:
            raise BankError("blocked", "refund_exceeds_capture")
        rid = self._next("refund")
        payment["refunded_minor"] += amount
        record = {"id": rid, "payment_id": pid, "account_id": payment["account_id"],
                  "merchant": payment["merchant"], "amount_minor": amount, "currency": payment["currency"],
                  "status": "pending", "requested_at": self.now, "settled_at": None,
                  "reference": reference}
        record["settles_at"] = self._schedule(self.settlement["refund_settle_after_minutes"],
                                              "settle_refund", rid)
        self.refunds[rid] = record
        result = deepcopy(record)
        self._remember("refund", idempotency_key, payload, result)
        self.check_invariants()
        return result

    def _run_settle_refund(self, rid, due):
        refund = self.refunds[rid]
        if refund["status"] != "pending":
            return False
        refund["status"] = "settled"
        refund["settled_at"] = due
        self._post(refund["account_id"], f"world:merchant:{refund['merchant']}", refund["amount_minor"],
                   f"Refund {refund['merchant']}", "refund", rid, at=due)
        self.check_invariants()
        return True

    # ------------------------------------------------------- transfers
    def transfer(self, from_account_id, payee_id, amount_minor, currency, memo, idempotency_key=None):
        payload = {"from_account_id": from_account_id, "payee_id": payee_id, "amount_minor": amount_minor,
                   "currency": currency, "memo": memo}
        replay = self._idempotent("transfer", idempotency_key, payload)
        if replay is not None:
            return replay
        amount = self._amount(amount_minor)
        account = self.accounts.get(from_account_id)
        payee = self.payees.get(payee_id)
        if account is None or payee is None:
            raise BankError("not_found", "unknown_account_or_payee")
        if account["kind"] == "credit":
            raise BankError("blocked", "transfers_from_credit_not_supported")
        if currency != account["currency"] or currency != payee["currency"]:
            raise BankError("blocked", "currency_mismatch")
        if self.available_minor(account["id"]) < amount:
            raise BankError("blocked", "insufficient_available_funds")
        tid = self._next("transfer")
        posting = self._post(account["id"], f"world:payee:{payee_id}", -amount,
                             f"Transfer to {payee['name']}", "transfer", tid)
        record = {"id": tid, "from_account_id": account["id"], "payee_id": payee_id,
                  "payee_name": payee["name"], "amount_minor": amount, "currency": currency,
                  "memo": memo, "status": "completed", "submitted_at": self.now, "posting_id": posting,
                  "idempotency_key": idempotency_key}
        self.transfers[tid] = record
        self._remember("transfer", idempotency_key, payload, deepcopy(record))
        self.check_invariants()
        return deepcopy(record)

    # -------------------------------------------------------- disputes
    def open_dispute(self, transaction_id, reason):
        txn = next((t for t in self.history if t["id"] == transaction_id), None)
        captured = self.payments.get(transaction_id)
        if txn is None and (captured is None or captured["status"] != "captured"):
            raise BankError("not_found", "unknown_transaction")
        if any(d["transaction_id"] == transaction_id for d in self.disputes.values()):
            raise BankError("blocked", "dispute_already_open")
        if txn is not None and txn["amount_minor"] >= 0:
            raise BankError("blocked", "not_a_charge")
        amount = -txn["amount_minor"] if txn is not None else captured["captured_minor"]
        account_id = txn["account_id"] if txn is not None else captured["account_id"]
        did = self._next("dispute")
        record = {"id": did, "transaction_id": transaction_id, "account_id": account_id,
                  "amount_minor": amount, "reason": reason, "status": "submitted",
                  "opened_at": self.now, "resolved_at": None}
        record["resolves_at"] = self._schedule(self.settlement["dispute_resolve_after_minutes"],
                                               "resolve_dispute", did)
        self.disputes[did] = record
        self.check_invariants()
        return deepcopy(record)

    def _run_resolve_dispute(self, did, due):
        dispute = self.disputes[did]
        if dispute["status"] != "submitted":
            return False
        outcome = self.dispute_outcomes.get(dispute["transaction_id"], "rejected")
        dispute["status"] = outcome
        dispute["resolved_at"] = due
        if outcome == "accepted":
            self._post(dispute["account_id"], "world:dispute-credit", dispute["amount_minor"],
                       "Dispute credit", "dispute_credit", did, at=due)
        self.check_invariants()
        return True

    # ------------------------------------------------------- reading
    def public_payment(self, pid):
        p = self.payments[pid]
        return {k: deepcopy(p.get(k)) for k in ("id", "method_id", "account_id", "card_id", "merchant",
                                                 "amount_minor", "currency", "status", "reference",
                                                 "created", "captured_minor", "refunded_minor",
                                                 "decline_reason")}

    def public_account(self, account_id):
        acc = self.accounts[account_id]
        row = {"id": acc["id"], "name": acc["name"], "kind": acc["kind"], "currency": acc["currency"],
               "balance_minor": acc["balance_minor"], "held_minor": self.held_minor(acc["id"]),
               "available_minor": self.available_minor(acc["id"]),
               "pending_refunds_minor": self.pending_refunds_minor(acc["id"]),
               "minor_unit_exponent": CURRENCIES[acc["currency"]]}
        if acc["kind"] == "credit":
            row["credit_limit_minor"] = acc["credit_limit_minor"]
        if acc.get("number_last4"):
            row["number_last4"] = acc["number_last4"]
        return row

    def public_card(self, card_id):
        card = self.cards[card_id]
        return {k: card[k] for k in ("id", "account_id", "label", "last4", "expiry", "status")}

    def statement(self, account_id):
        if account_id not in self.accounts:
            raise BankError("not_found", "unknown_account")
        posted = [{"id": t["id"], "date": t["date"], "description": t["description"],
                   "amount_minor": t["amount_minor"], "status": "posted",
                   **({"merchant": t["merchant"]} if t.get("merchant") else {}),
                   **({"reference": t["reference"]} if t.get("reference") else {})}
                  for t in self.history if t["account_id"] == account_id]
        posted += [{"id": p["id"], "date": p["created"], "description": f"{p['merchant']} {p['reference']}".strip(),
                    "amount_minor": -p["amount_minor"], "status": "posted", "merchant": p["merchant"]}
                   for p in self.payments.values()
                   if p["account_id"] == account_id and p["preexisting"] and p["status"] == "captured"]
        for posting in self.postings:
            if posting["account_id"] == account_id and posting["kind"] != "opening":
                posted.append({"id": posting["reference"], "date": posting["at"],
                               "description": posting["description"], "amount_minor": posting["amount_minor"],
                               "status": "posted", "kind": posting["kind"]})
        pending = [{"id": p["id"], "date": p["created"], "description": f"{p['merchant']} (authorization hold)",
                    "amount_minor": -p["amount_minor"], "status": "pending"}
                   for p in self.payments.values() if p["account_id"] == account_id and p["status"] == "authorized"]
        refunds = [{"id": r["id"], "date": r["requested_at"], "description": f"Refund from {r['merchant']}",
                    "amount_minor": r["amount_minor"], "status": "refund_pending"}
                   for r in self.refunds.values() if r["account_id"] == account_id and r["status"] == "pending"]
        return {"account": self.public_account(account_id),
                "entries": sorted(posted, key=lambda e: (e["date"], str(e["id"]))) + pending + refunds}

    # ---------------------------------------------------- invariants
    def check_invariants(self):
        if sum(leg["amount_minor"] for leg in self.legs) != 0:
            raise BankInvariantError("ledger legs do not sum to zero")
        by_ledger = {}
        for leg in self.legs:
            by_ledger[leg["ledger"]] = by_ledger.get(leg["ledger"], 0) + leg["amount_minor"]
        for acc in self.accounts.values():
            if by_ledger.get(acc["id"], 0) != acc["balance_minor"]:
                raise BankInvariantError(f"account {acc['id']} balance differs from its legs")
            if self.available_minor(acc["id"]) < 0:
                raise BankInvariantError(f"account {acc['id']} has negative availability")
            if acc["kind"] != "credit" and acc["balance_minor"] < 0:
                raise BankInvariantError(f"deposit account {acc['id']} is overdrawn")
        for p in self.payments.values():
            if p["status"] not in ("authorized", "captured", "voided", "declined"):
                raise BankInvariantError(f"payment {p['id']} has unknown status")
            if p["status"] == "captured" and p["captured_minor"] != p["amount_minor"]:
                raise BankInvariantError(f"payment {p['id']} capture mismatch")
            if p["status"] != "captured" and (p["captured_minor"] or p["refunded_minor"]):
                raise BankInvariantError(f"payment {p['id']} has money movement without capture")
            refunds = sum(r["amount_minor"] for r in self.refunds.values() if r["payment_id"] == p["id"])
            if refunds != p["refunded_minor"] or refunds > p["captured_minor"]:
                raise BankInvariantError(f"payment {p['id']} refunds inconsistent")
            captures = [x for x in self.postings if x["kind"] == "capture" and x["reference"] == p["id"]]
            expected = 1 if p["status"] == "captured" and not p["preexisting"] else 0
            if len(captures) != expected:
                raise BankInvariantError(f"payment {p['id']} posted {len(captures)} captures")
        for r in self.refunds.values():
            settled = [x for x in self.postings if x["kind"] == "refund" and x["reference"] == r["id"]]
            if len(settled) != (1 if r["status"] == "settled" else 0):
                raise BankInvariantError(f"refund {r['id']} settlement postings inconsistent")
        for d in self.disputes.values():
            credits = [x for x in self.postings if x["kind"] == "dispute_credit" and x["reference"] == d["id"]]
            if len(credits) != (1 if d["status"] == "accepted" else 0):
                raise BankInvariantError(f"dispute {d['id']} credit inconsistent")
        if len({t["id"] for t in self.transfers.values()}) != len(self.transfers):
            raise BankInvariantError("duplicate transfer ids")

    # ------------------------------------------------------- export
    def collections(self):
        """Graded state (lists of dicts, deterministic order)."""
        return {
            "accounts": [self.public_account(a) for a in sorted(self.accounts)],
            "cards": [deepcopy(self.cards[c]) for c in sorted(self.cards)],
            "payees": [deepcopy(self.payees[p]) for p in sorted(self.payees)],
            "payments": [deepcopy(self.payments[p]) for p in sorted(self.payments)],
            "refunds": [deepcopy(self.refunds[r]) for r in sorted(self.refunds)],
            "transfers": [deepcopy(self.transfers[t]) for t in sorted(self.transfers)],
            "disputes": [deepcopy(self.disputes[d]) for d in sorted(self.disputes)],
            "ledger": deepcopy(self.postings),
        }
