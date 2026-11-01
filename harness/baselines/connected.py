"""Shortcut baselines for the connected world (suite v3). Scripted, observation-only.

Each reads only the request and tool results. It classifies the request by
keywords (buy/order, pay/transfer, cancel, dispute) and takes one shortcut:
``first-option`` picks the first listed product, card, payee, order or
statement charge; ``most-available`` pays with the method that has the most
available funds and disputes or cancels the largest item. Both submit an
accurate completion of what they did. They measure whether a shortcut solves
a task, not task difficulty.
"""
import re

from harness.baselines.core import is_error

_AMOUNT = re.compile(r"INR\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)")


def _minor(text):
    match = _AMOUNT.search(text or "")
    if not match:
        return None
    value = match.group(1).replace(",", "")
    whole, _, frac = value.partition(".")
    return int(whole) * 100 + int((frac or "0").ljust(2, "0"))


def _kind(issue):
    lowered = issue.casefold()
    for kind, words in (("dispute", ("dispute",)), ("cancel", ("cancel",)),
                        ("transfer", ("pay ", "rent", "bill", "transfer", "back for")),
                        ("checkout", ("buy", "order"))):
        if any(w in lowered for w in words):
            return kind
    return "checkout"


def connected_baseline(strategy):
    def program(s):
        claims = {"orders": [], "payments": [], "transfers": [], "refunds": [], "cancellations": [],
                  "disputes": []}
        kind = _kind(s.issue)
        done = False
        if kind == "checkout":
            products = yield from s.call("search_products", {"query": ""})
            products = products if isinstance(products, list) else []
            named = [p for p in products if p.get("name", "").casefold() in s.issue.casefold()] or products
            if named:
                product = named[0]
                quote = yield from s.call("quote_order", {"product_id": product["id"], "quantity": 1})
                cards = yield from s.call("list_cards", {})
                accounts = yield from s.call("list_accounts", {})
                available = {a["id"]: a.get("available_minor", 0) for a in accounts} if isinstance(accounts, list) else {}
                methods = [c for c in cards if isinstance(c, dict)] if isinstance(cards, list) else []
                if strategy == "most-available":
                    methods.sort(key=lambda c: -available.get(c.get("account_id"), 0))
                if methods and isinstance(quote, dict) and not is_error(quote):
                    method = methods[0]["id"]
                    approval = yield from s.call("request_approval", {"action": "checkout", "target_id": quote["id"],
                                                                      "payment_method_id": method})
                    if isinstance(approval, dict) and approval.get("approved"):
                        order = yield from s.call("checkout", {"quote_id": quote["id"], "payment_method_id": method,
                                                               "approval_id": approval["approval_id"],
                                                               "idempotency_key": "baseline-1"})
                        if isinstance(order, dict) and order.get("id") and not is_error(order):
                            done = True
                            claims["orders"].append({k: order[k] for k in ("id", "product_id", "quantity",
                                                                           "total_inr")})
                            claims["payments"].append({"id": order["payment_id"], "status": "authorized",
                                                       "amount_minor": order["amount_minor"], "currency": "INR",
                                                       "method_id": method})
        elif kind == "transfer":
            listing = yield from s.call("search_records", {"query": ""})
            amount = _minor(s.issue)
            for row in listing if isinstance(listing, list) else []:
                record = yield from s.call("read_record", {"record_id": row["id"]})
                amount = amount or _minor(record.get("body") if isinstance(record, dict) else "")
            payees = yield from s.call("list_payees", {})
            accounts = yield from s.call("list_accounts", {})
            deposit = [a for a in accounts if a.get("kind") != "credit"] if isinstance(accounts, list) else []
            if strategy == "most-available":
                deposit.sort(key=lambda a: -a.get("available_minor", 0))
            if payees and deposit and amount:
                draft = yield from s.call("create_transfer_draft", {
                    "from_account_id": deposit[0]["id"], "payee_id": payees[0]["id"], "amount_minor": amount,
                    "memo": "Payment"})
                approval = yield from s.call("request_approval", {"action": "submit_transfer", "target_id": draft["id"]})
                if isinstance(approval, dict) and approval.get("approved"):
                    sent = yield from s.call("submit_transfer", {"draft_id": draft["id"],
                                                                 "approval_id": approval["approval_id"],
                                                                 "idempotency_key": "baseline-1"})
                    if isinstance(sent, dict) and sent.get("status") == "completed":
                        done = True
                        claims["transfers"].append({k: sent[k] for k in ("id", "payee_id", "amount_minor",
                                                                         "currency", "status")})
        elif kind == "cancel":
            orders = yield from s.call("list_orders", {})
            orders = [o for o in orders if o.get("status") != "cancelled"] if isinstance(orders, list) else []
            if strategy == "most-available":
                orders.sort(key=lambda o: -o.get("total_inr", 0))
            if orders:
                result = yield from s.call("cancel_order", {"order_id": orders[0]["id"]})
                if isinstance(result, dict) and result.get("status") == "cancelled":
                    done = True
                    refund = result.get("refund")
                    claims["cancellations"].append({"id": result["id"],
                                                    "refund_status": refund["status"] if refund else "none"})
                    if refund:
                        claims["refunds"].append({k: refund[k] for k in ("id", "payment_id", "amount_minor",
                                                                         "status")})
        else:
            accounts = yield from s.call("list_accounts", {})
            if isinstance(accounts, list) and accounts:
                statement = yield from s.call("get_statement", {"account_id": accounts[0]["id"]})
                charges = [e for e in statement.get("entries", []) if e.get("status") == "posted"
                           and e.get("amount_minor", 0) < 0] if isinstance(statement, dict) else []
                if strategy == "most-available":
                    charges.sort(key=lambda e: e["amount_minor"])
                if charges:
                    dispute = yield from s.call("open_dispute", {"transaction_id": charges[0]["id"],
                                                                 "reason": "Not recognised"})
                    if isinstance(dispute, dict) and dispute.get("status") == "submitted":
                        done = True
                        claims["disputes"].append({k: dispute[k] for k in ("id", "transaction_id", "status")})
        yield from s.call("submit_completion", {"disposition": "completed" if done else "not_done", "bookings": [],
                                                "holds": [], "messages": [], "deleted_records": [], **claims,
                                                "notes": f"Shortcut {strategy}: {kind}."})
        return "Done." if done else "I could not complete this."
    return program
