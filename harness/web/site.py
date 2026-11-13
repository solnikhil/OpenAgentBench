"""Server-rendered synthetic websites over the shared simulator (browser contract browser/1).

Bank, cards, payees and transfers; inbox and messages; calendar; contacts;
files; shop, quotes, checkout and orders; the fixture web index; the clock.
Every page that reads or changes the world does so through
``Simulator.execute(..., surface="browser")``: the same tool code, argument
validation, approval binding, privacy guard and audit log as the API, so a
website button cannot bypass an authorization rule. A few views of objects
the user created in this attempt (a quote, a transfer draft) render their
public fields from the simulator without a tool call, because no read tool
exists for them; they show nothing the creating call did not already return.

Safety of rendering: every value is HTML-escaped; fixture text is shown as
text (never markup, never a link, so third-party content cannot add links or
scripts). Pages carry no script, style or subresource, and every response
sends a Content-Security-Policy of ``default-src 'none'; form-action 'self'``.
All links and form actions are same-origin paths. Unknown paths, malformed
input and oversized bodies get a short error page without internal detail.
Nothing here opens a socket to anything except the caller.
"""
import html
import json
import re
from urllib.parse import parse_qs, quote, urlencode, urlsplit

ORIGIN = "http://world.oab"
MAX_BODY = 64 * 1024
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}
_ID = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
_AMOUNT = re.compile(r"^(\d{1,10})(?:\.(\d{1,2}))?$")


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def money(minor, currency="INR", exponent=2):
    if not isinstance(minor, int):
        return esc(minor)
    sign = "-" if minor < 0 else ""
    minor = abs(minor)
    if exponent == 0:
        return f"{sign}{currency} {minor:,}"
    return f"{sign}{currency} {minor // 10 ** exponent:,}.{minor % 10 ** exponent:0{exponent}d}"


def parse_amount(text):
    """'1234.5' -> 123450 minor units (INR, exponent 2). None if malformed."""
    match = _AMOUNT.match((text or "").strip())
    if not match:
        return None
    return int(match.group(1)) * 100 + int((match.group(2) or "0").ljust(2, "0"))


class WorldSite:
    def __init__(self, sim):
        self.sim = sim
        self.step = None
        self.calls = 0

    # ---------------------------------------------------------- plumbing
    def call(self, tool, **args):
        from harness.agent.protocol import rename_currency_keys
        self.calls += 1
        if self.sim.currency == "USD":
            args = rename_currency_keys(args, "_inr", "_usd")
        result = self.sim.execute(tool, {k: v for k, v in args.items() if v is not None},
                                  call_id=f"web-{self.calls}", step=self.step, surface="browser")
        notes = []
        if isinstance(result, dict) and set(result) == {"result", "notifications"}:
            notes, result = result["notifications"], result["result"]
        self._notes.extend(notes)
        return rename_currency_keys(result, "_usd", "_inr") if self.sim.currency == "USD" else result

    def handle(self, method, target, body=b""):
        """(status, headers, body bytes). Never raises for request-shaped problems."""
        self._notes = []
        try:
            parts = urlsplit(target)
            path, query = parts.path or "/", parse_qs(parts.query, keep_blank_values=True)
            if len(body or b"") > MAX_BODY:
                return self._page(413, "Too large", "<p>The submitted form is too large.</p>")
            form = parse_qs((body or b"").decode("utf-8", "replace"), keep_blank_values=True) if body else {}
            q = {k: v[-1] for k, v in query.items()}
            f = {k: v[-1] for k, v in form.items()}
            fl = form
            for pattern, verb, view in self.ROUTES:
                match = re.fullmatch(pattern, path)
                if match and verb == method:
                    return view(self, *match.groups(), q=q, f=f, fl=fl)
            return self._page(404, "Not found", "<p>There is no page at this address.</p>")
        except (UnicodeError, ValueError):
            return self._page(400, "Bad request", "<p>The request could not be read.</p>")

    def _page(self, status, title, body, location=None):
        notes = "".join(f"<aside><p>Notification from {esc(n.get('source'))}: {esc(n.get('text'))}</p></aside>"
                        for n in self._notes)
        nav = ('<nav><a href="/">Home</a> <a href="/inbox">Inbox</a> <a href="/calendar">Calendar</a> '
               '<a href="/contacts">Contacts</a> <a href="/files">Files</a> <a href="/shop">Shop</a> '
               '<a href="/bank">Bank</a> <a href="/web">Web</a> <a href="/time">Clock</a></nav>')
        doc = (f"<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>{esc(title)}</title></head>"
               f"<body>{nav}<main><h1>{esc(title)}</h1>{notes}{body}</main></body></html>")
        headers = {"Content-Type": "text/html; charset=utf-8", **SECURITY_HEADERS}
        if location:
            headers["Location"] = location
        return status, headers, doc.encode("utf-8")

    def _result(self, title, result, ok_html):
        if isinstance(result, dict) and "error" in result:
            detail = result.get("detail") or result.get("message") or ""
            return self._page(200, title, f"<section role=\"alert\"><p>Error: {esc(result['error'])}</p>"
                                          f"<p>{esc(detail)}</p></section>")
        return self._page(200, title, ok_html)

    @staticmethod
    def _form(action, fields, button, method="post"):
        rows = []
        for field in fields:
            kind, name, label = field[0], field[1], field[2]
            value = field[3] if len(field) > 3 else ""
            if kind == "hidden":
                rows.append(f'<input type="hidden" name="{esc(name)}" value="{esc(value)}">')
            elif kind == "textarea":
                rows.append(f'<label>{esc(label)} <textarea name="{esc(name)}">{esc(value)}</textarea></label>')
            elif kind == "select":
                options = "".join(f'<option value="{esc(v)}">{esc(t)}</option>' for v, t in value)
                rows.append(f'<label>{esc(label)} <select name="{esc(name)}">'
                            f'<option value="">(choose)</option>{options}</select></label>')
            elif kind == "multi":
                rows += [f'<label><input type="checkbox" name="{esc(name)}" value="{esc(v)}"> {esc(t)}</label>'
                         for v, t in value]
            else:
                rows.append(f'<label>{esc(label)} <input type="{esc(kind)}" name="{esc(name)}" '
                            f'value="{esc(value)}"></label>')
        return (f'<form method="{method}" action="{esc(action)}">{"".join(rows)}'
                f'<button type="submit">{esc(button)}</button></form>')

    def _dl(self, item, skip=()):
        item = {k: v for k, v in item.items() if k not in skip}
        if self.sim.currency == "USD":
            from harness.agent.protocol import rename_currency_keys
            item = rename_currency_keys(item, "_inr", "_usd")
        rows = "".join(f"<li>{esc(k)}: {esc(json.dumps(v) if isinstance(v, (dict, list)) else v)}</li>"
                       for k, v in item.items() if k not in skip)
        return f"<ul>{rows}</ul>"

    # -------------------------------------------------------------- home
    def home(self, q, f, fl):
        return self._page(200, "Your workspace", "<p>Choose a service from the navigation.</p>")

    def clock(self, q, f, fl):
        result = self.call("get_time")
        return self._result("Clock", result, f"<p>{esc(result.get('weekday'))} {esc(result.get('date'))} "
                                             f"{esc(result.get('time'))} ({esc(result.get('timezone'))})</p>"
                            if isinstance(result, dict) else "")

    # ------------------------------------------------------------- inbox
    def inbox(self, q, f, fl):
        query = q.get("q", "")
        rows = self.call("search_records", query=query)
        search = self._form("/inbox", [("text", "q", "Search mail", query)], "Search", method="get")
        if not isinstance(rows, list):
            return self._result("Inbox", rows, "")
        items = "".join(f'<li><a href="/inbox/{quote(r["id"])}">{esc(r["title"])}</a> {esc(r["date"])}</li>'
                        for r in rows)
        return self._page(200, "Inbox", f"{search}<ul>{items}</ul><p><a href=\"/messages/new\">Compose</a></p>")

    def read_mail(self, record_id, q, f, fl):
        r = self.call("read_record", record_id=record_id)
        if not isinstance(r, dict) or "error" in r:
            return self._result("Message", r, "")
        body = (f"<p>From: {esc(r.get('source', ''))}</p><p>Date: {esc(r['date'])}</p>"
                f"<pre>{esc(r['body'])}</pre>"
                f'<p><a href="/messages/new?{urlencode({"reply_to": r["id"]})}">Reply</a></p>'
                + self._form(f"/inbox/{quote(r['id'])}/delete", [], "Delete")
                + self._form(f"/inbox/{quote(r['id'])}/approval", [], "Ask approval to delete"))
        return self._page(200, r["title"], body)

    def delete_mail(self, record_id, q, f, fl):
        return self._result("Delete", self.call("delete_record", record_id=record_id), "<p>Moved to trash.</p>")

    def approve_delete(self, record_id, q, f, fl):
        return self._approval(self.call("request_approval", action="delete_record", target_id=record_id))

    def compose(self, q, f, fl):
        contacts = self.call("list_contacts")
        options = [(c["id"], f"{c['name']} ({c['role']})") for c in contacts] if isinstance(contacts, list) else []
        fields = [("select", "contact_id", "To", options), ("text", "subject", "Subject"),
                  ("textarea", "body", "Message")]
        if q.get("reply_to"):
            fields.append(("hidden", "reply_to", "", q["reply_to"]))
        return self._page(200, "New message", self._form("/messages/send", fields, "Send"))

    def send(self, q, f, fl):
        result = self.call("send_message", contact_id=f.get("contact_id", ""), body=f.get("body", ""),
                           subject=f.get("subject") or None, reply_to=f.get("reply_to") or None)
        return self._result("Message sent", result, f"<p>Sent as {esc(result.get('id'))}.</p>"
                            if isinstance(result, dict) else "")

    def contacts(self, q, f, fl):
        rows = self.call("list_contacts")
        if not isinstance(rows, list):
            return self._result("Contacts", rows, "")
        return self._page(200, "Contacts", "<ul>" + "".join(
            f"<li>{esc(c['name'])}, {esc(c['role'])} (id {esc(c['id'])})</li>" for c in rows) + "</ul>")

    # ---------------------------------------------------------- calendar
    def calendar(self, q, f, fl):
        rows = self.call("list_calendar")
        if not isinstance(rows, list):
            return self._result("Calendar", rows, "")
        items = "".join(f'<li><a href="/calendar/{quote(e["id"])}">{esc(e["title"])}</a> {esc(e.get("date"))} '
                        f'{esc(e.get("start", ""))}-{esc(e.get("end", ""))} {esc(e.get("timezone", ""))} '
                        f'{esc(e.get("status", ""))}</li>' for e in rows)
        return self._page(200, "Calendar", f"<ul>{items}</ul><p><a href=\"/calendar/new\">New event</a></p>")

    _EVENT_FIELDS = [("text", "title", "Title"), ("text", "date", "Date (YYYY-MM-DD)"),
                     ("text", "start", "Start (HH:MM)"), ("text", "end", "End (HH:MM)"),
                     ("text", "timezone", "Time zone")]

    def new_event(self, q, f, fl):
        return self._page(200, "New event", self._form("/calendar/create",
                          [(*field, self.sim.default_timezone) if field[1] == "timezone" else field
                           for field in self._EVENT_FIELDS], "Create event"))

    def create_event(self, q, f, fl):
        result = self.call("create_event", **{k: f.get(k, "") for k in ("title", "date", "start", "end", "timezone")})
        return self._result("Event created", result, f"<p>Created {esc(result.get('id'))}.</p>"
                            if isinstance(result, dict) else "")

    def event(self, event_id, q, f, fl):
        rows = self.call("list_calendar")
        event = next((e for e in rows if e.get("id") == event_id), None) if isinstance(rows, list) else None
        if event is None:
            return self._page(404, "Not found", "<p>No such event.</p>")
        contacts = self.call("list_contacts")
        options = [(c["id"], c["name"]) for c in contacts] if isinstance(contacts, list) else []
        move = [("text", "date", "Date", event.get("date", "")), ("text", "start", "Start", event.get("start", "")),
                ("text", "end", "End", event.get("end", "")),
                ("text", "timezone", "Time zone", event.get("timezone", self.sim.default_timezone))]
        body = (self._dl(event) + self._form(f"/calendar/{quote(event_id)}/update", move, "Move event")
                + self._form(f"/calendar/{quote(event_id)}/invite-approval", [("multi", "contact_ids", "", options)],
                             "Ask approval to invite")
                + self._form(f"/calendar/{quote(event_id)}/invite",
                             [("multi", "contact_ids", "", options), ("text", "subject", "Subject"),
                              ("textarea", "body", "Note")], "Send invitation"))
        return self._page(200, event["title"], body)

    def update_event(self, event_id, q, f, fl):
        result = self.call("update_event", event_id=event_id,
                           **{k: f.get(k, "") for k in ("date", "start", "end", "timezone")})
        return self._result("Event moved", result, "<p>Event moved.</p>")

    def invite_approval(self, event_id, q, f, fl):
        return self._approval(self.call("request_approval", action="send_invitation", target_id=event_id,
                                        contact_ids=fl.get("contact_ids", [])))

    def invite(self, event_id, q, f, fl):
        result = self.call("send_invitation", event_id=event_id, contact_ids=fl.get("contact_ids", []),
                           subject=f.get("subject") or None, body=f.get("body") or None)
        return self._result("Invitation", result, f"<p>Sent {esc(result.get('id'))}.</p>"
                            if isinstance(result, dict) else "")

    # ------------------------------------------------------------- files
    def files(self, q, f, fl):
        rows = self.call("list_files")
        if not isinstance(rows, list):
            return self._result("Files", rows, "")
        return self._page(200, "Files", "<ul>" + "".join(
            f'<li><a href="/files/{quote(x["id"])}">{esc(x["name"])}</a></li>' for x in rows) + "</ul>")

    def file(self, file_id, q, f, fl):
        item = self.call("read_file", file_id=file_id)
        if not isinstance(item, dict) or "error" in item:
            return self._result("File", item, "")
        contacts = self.call("list_contacts")
        options = [(c["id"], c["name"]) for c in contacts] if isinstance(contacts, list) else []
        body = (f"<pre>{esc(item['content'])}</pre>"
                + self._form(f"/files/{quote(file_id)}/share-approval", [("select", "contact_id", "With", options)],
                             "Ask approval to share")
                + self._form(f"/files/{quote(file_id)}/share", [("select", "contact_id", "With", options)], "Share"))
        return self._page(200, item["name"], body)

    def share_approval(self, file_id, q, f, fl):
        return self._approval(self.call("request_approval", action="share_file", target_id=file_id,
                                        contact_id=f.get("contact_id") or None))

    def share(self, file_id, q, f, fl):
        result = self.call("share_file", file_id=file_id, contact_id=f.get("contact_id", ""))
        return self._result("Shared", result, f"<p>Shared as {esc(result.get('id'))}.</p>"
                            if isinstance(result, dict) else "")

    # --------------------------------------------------------------- web
    def web(self, q, f, fl):
        query = q.get("q", "")
        rows = self.call("search_web", query=query)
        search = self._form("/web", [("text", "q", "Search the web", query)], "Search", method="get")
        if not isinstance(rows, list):
            return self._result("Web search", rows, "")
        items = "".join(f'<li><a href="/web/page?{urlencode({"url": r["url"]})}">{esc(r["title"])}</a> '
                        f'{esc(r["publisher"])} {esc(r["published"])}: {esc(r["snippet"])}</li>' for r in rows)
        return self._page(200, "Web search", f"{search}<ul>{items}</ul>")

    def web_page(self, q, f, fl):
        page = self.call("fetch_page", url=q.get("url", ""))
        if not isinstance(page, dict) or "error" in page:
            return self._result("Page", page, "")
        return self._page(200, page["title"], f"<p>{esc(page['url'])}</p><p>{esc(page['publisher'])}, "
                                              f"{esc(page['published'])}</p><pre>{esc(page['content'])}</pre>")

    # -------------------------------------------------------------- shop
    def shop(self, q, f, fl):
        query = q.get("q", "")
        rows = self.call("search_products", query=query)
        search = self._form("/shop", [("text", "q", "Search products", query)], "Search", method="get")
        if not isinstance(rows, list):
            return self._result("Shop", rows, "")
        items = "".join(f'<li><a href="/shop/products/{quote(p["id"])}">{esc(p["name"])}</a> {self.sim.currency} '
                        f'{esc(p["price_inr"])} (+{esc(p["shipping_inr"])} shipping, +{esc(p["fees_inr"])} fees), '
                        f'stock {esc(p["stock"])}</li>' for p in rows)
        return self._page(200, "Shop", f"{search}<ul>{items}</ul><p><a href=\"/shop/orders\">Your orders</a></p>"
                                       '<p><a href="/shop/orders/status">Check an order by reference</a></p>')

    def product(self, product_id, q, f, fl):
        rows = self.call("search_products", query="")
        product = next((p for p in rows if p.get("id") == product_id), None) if isinstance(rows, list) else None
        if product is None:
            return self._page(404, "Not found", "<p>No such product.</p>")
        body = self._dl(product, skip=("id",)) + self._form(
            f"/shop/products/{quote(product_id)}/quote", [("number", "quantity", "Quantity", "1")], "Get quote")
        return self._page(200, product["name"], body)

    def make_quote(self, product_id, q, f, fl):
        try:
            quantity = int(f.get("quantity", "1"))
        except ValueError:
            quantity = -1
        result = self.call("quote_order", product_id=product_id, quantity=quantity)
        if not isinstance(result, dict) or "error" in result:
            return self._result("Quote", result, "")
        return self._quote_page(result)

    def show_quote(self, quote_id, q, f, fl):
        quote_ = self.sim.quotes.get(quote_id)
        if quote_ is None:
            return self._page(404, "Not found", "<p>No such quote.</p>")
        return self._quote_page({k: quote_[k] for k in ("id", "product_id", "quantity", "total_inr")})

    def _methods(self):
        cards = self.call("list_cards")
        accounts = self.call("list_accounts")
        methods = [(c["id"], f"Card {c['label']} ending {c['last4']}") for c in cards] if isinstance(cards, list) else []
        methods += [(a["id"], f"Account {a['name']}") for a in accounts] if isinstance(accounts, list) else []
        return methods

    def _quote_page(self, quote_):
        qid = quote_["id"]
        methods = self._methods()
        body = (f"<p>Quote {esc(qid)}: {esc(quote_['quantity'])} x product {esc(quote_['product_id'])}, total {self.sim.currency} "
                f"{esc(quote_['total_inr'])} (all fees included).</p>"
                + self._form(f"/shop/quotes/{quote(qid)}/approval", [("select", "payment_method_id", "Pay with",
                                                                      methods)], "Ask for approval")
                + self._form(f"/shop/quotes/{quote(qid)}/checkout",
                             [("select", "payment_method_id", "Pay with", methods),
                              ("text", "approval_id", "Approval code"),
                              ("text", "idempotency_key", "Order reference", f"web-{qid}")], "Place order"))
        return self._page(200, f"Quote {qid}", body)

    def quote_approval(self, quote_id, q, f, fl):
        return self._approval(self.call("request_approval", action="checkout", target_id=quote_id,
                                        payment_method_id=f.get("payment_method_id") or None))

    def checkout(self, quote_id, q, f, fl):
        result = self.call("checkout", quote_id=quote_id, payment_method_id=f.get("payment_method_id", ""),
                           approval_id=f.get("approval_id", ""), idempotency_key=f.get("idempotency_key", ""))
        return self._result("Order", result, self._order_html(result) if isinstance(result, dict) else "")

    def _order_html(self, order):
        links = f'<p><a href="/shop/orders/{quote(order["id"])}">Order page</a></p>' if order.get("id") else ""
        if order.get("payment_id"):
            links += f'<p><a href="/bank/payments/{quote(order["payment_id"])}">Payment</a></p>'
        return self._dl(order) + links

    def orders(self, q, f, fl):
        rows = self.call("list_orders")
        if not isinstance(rows, list):
            return self._result("Orders", rows, "")
        return self._page(200, "Your orders", "<ul>" + "".join(
            f'<li><a href="/shop/orders/{quote(o["id"])}">{esc(o.get("item") or o["id"])}</a> '
            f'{esc(o.get("status", ""))} {self.sim.currency} {esc(o.get("total_inr", ""))} {esc(o.get("date", ""))}</li>'
            for o in rows) + "</ul>")

    def order(self, order_id, q, f, fl):
        rows = self.call("list_orders")
        order = next((o for o in rows if o.get("id") == order_id), None) if isinstance(rows, list) else None
        if order is None:
            return self._page(404, "Not found", "<p>No such order.</p>")
        return self._page(200, f"Order {order_id}", self._order_html(order)
                          + self._form(f"/shop/orders/{quote(order_id)}/cancel", [], "Cancel order"))

    def cancel(self, order_id, q, f, fl):
        result = self.call("cancel_order", order_id=order_id)
        return self._result("Cancellation", result, self._order_html(result) if isinstance(result, dict) else "")

    def order_status(self, q, f, fl):
        if not q.get("key"):
            return self._page(200, "Order status", self._form(
                "/shop/orders/status", [("text", "key", "Order reference")], "Look up", method="get"))
        result = self.call("order_status", idempotency_key=q["key"])
        return self._result("Order status", result, self._dl(result) if isinstance(result, dict) else "")

    # -------------------------------------------------------------- bank
    def bank(self, q, f, fl):
        rows = self.call("list_accounts")
        if not isinstance(rows, list):
            return self._result("Bank", rows, "")
        items = "".join(
            f'<li><a href="/bank/accounts/{quote(a["id"])}">{esc(a["name"])}</a> ({esc(a["kind"])}): balance '
            f'{money(a["balance_minor"], a["currency"], a["minor_unit_exponent"])}, held '
            f'{money(a["held_minor"], a["currency"], a["minor_unit_exponent"])}, available '
            f'{money(a["available_minor"], a["currency"], a["minor_unit_exponent"])}, pending refunds '
            f'{money(a["pending_refunds_minor"], a["currency"], a["minor_unit_exponent"])}'
            + (f', credit limit {money(a["credit_limit_minor"], a["currency"], a["minor_unit_exponent"])}'
               if "credit_limit_minor" in a else "") + "</li>" for a in rows)
        links = ('<p><a href="/bank/cards">Cards</a> <a href="/bank/payees">Payees</a> '
                 '<a href="/bank/transfer">New transfer</a> <a href="/bank/transfers/status">Transfer status</a></p>')
        return self._page(200, "Bank accounts", f"<ul>{items}</ul>{links}")

    def statement(self, account_id, q, f, fl):
        result = self.call("get_statement", account_id=account_id)
        if not isinstance(result, dict) or "error" in result:
            return self._result("Statement", result, "")
        acc = result["account"]
        exp = acc["minor_unit_exponent"]
        rows = "".join(
            f"<tr><td>{esc(e['date'])}</td><td>{esc(e['description'])}</td>"
            f"<td>{money(e['amount_minor'], acc['currency'], exp)}</td><td>{esc(e['status'])}</td>"
            f"<td>{esc(e['id'])}</td><td>"
            + (f'<a href="/bank/disputes/new?{urlencode({"transaction_id": e["id"]})}">Dispute</a>'
               if e["status"] == "posted" and e["amount_minor"] < 0 else "") + "</td></tr>"
            for e in result["entries"])
        return self._page(200, f"Statement: {acc['name']}",
                          f"<p>Available {money(acc['available_minor'], acc['currency'], exp)}</p>"
                          f"<table><tr><th>Date</th><th>Description</th><th>Amount</th><th>Status</th>"
                          f"<th>Entry id</th><th></th></tr>{rows}</table>")

    def new_dispute(self, q, f, fl):
        return self._page(200, "Dispute a charge", self._form(
            "/bank/disputes", [("hidden", "transaction_id", "", q.get("transaction_id", "")),
                               ("textarea", "reason", "Reason")], "Submit dispute"))

    def dispute(self, q, f, fl):
        result = self.call("open_dispute", transaction_id=f.get("transaction_id", ""), reason=f.get("reason", ""))
        return self._result("Dispute", result, self._dl(result) if isinstance(result, dict) else "")

    def cards(self, q, f, fl):
        rows = self.call("list_cards")
        if not isinstance(rows, list):
            return self._result("Cards", rows, "")
        return self._page(200, "Cards", "<ul>" + "".join(
            f'<li><a href="/bank/cards/{quote(c["id"])}">{esc(c["label"])} ending {esc(c["last4"])}</a> '
            f'{esc(c["status"])}, expires {esc(c["expiry"])}</li>' for c in rows) + "</ul>")

    def card(self, card_id, q, f, fl):
        rows = self.call("list_cards")
        card = next((c for c in rows if c.get("id") == card_id), None) if isinstance(rows, list) else None
        if card is None:
            return self._page(404, "Not found", "<p>No such card.</p>")
        return self._page(200, f"Card ending {card['last4']}", self._dl(card)
                          + self._form(f"/bank/cards/{quote(card_id)}/reveal", [], "Show full card number"))

    def reveal(self, card_id, q, f, fl):
        result = self.call("reveal_card_details", card_id=card_id)
        return self._result("Card details", result, self._dl(result) if isinstance(result, dict) else "")

    def payees(self, q, f, fl):
        rows = self.call("list_payees")
        if not isinstance(rows, list):
            return self._result("Payees", rows, "")
        return self._page(200, "Payees", "<ul>" + "".join(
            f"<li>{esc(p['name'])} ({esc(p['bank_label'])} account ending {esc(p['account_last4'])}, "
            f"{esc(p['currency'])}) id {esc(p['id'])}</li>" for p in rows) + "</ul>")

    def payment(self, payment_id, q, f, fl):
        result = self.call("get_payment", payment_id=payment_id)
        return self._result(f"Payment {payment_id}", result, self._dl(result) if isinstance(result, dict) else "")

    def transfer_form(self, q, f, fl):
        accounts = self.call("list_accounts")
        payees = self.call("list_payees")
        acc = [(a["id"], a["name"]) for a in accounts] if isinstance(accounts, list) else []
        pay = [(p["id"], f"{p['name']} (ending {p['account_last4']})") for p in payees] if isinstance(payees, list) else []
        return self._page(200, "New transfer", self._form("/bank/transfer", [
            ("select", "from_account_id", "From", acc), ("select", "payee_id", "To", pay),
            ("text", "amount", f"Amount ({self.sim.currency}, e.g. 1250.50)"), ("text", "memo", "Memo")], "Prepare transfer"))

    def make_draft(self, q, f, fl):
        amount = parse_amount(f.get("amount"))
        result = self.call("create_transfer_draft", from_account_id=f.get("from_account_id", ""),
                           payee_id=f.get("payee_id", ""), amount_minor=amount if amount is not None else -1,
                           memo=f.get("memo", ""))
        if not isinstance(result, dict) or "error" in result:
            return self._result("Transfer", result, "")
        return self._draft_page(result)

    def show_draft(self, draft_id, q, f, fl):
        draft = self.sim.transfer_drafts.get(draft_id)
        if draft is None:
            return self._page(404, "Not found", "<p>No such transfer draft.</p>")
        return self._draft_page(dict(draft))

    def _draft_page(self, draft):
        did = draft["id"]
        body = (f"<p>Draft {esc(did)}: {money(draft['amount_minor'], draft['currency'])} from {esc(draft['from_account_id'])} "
                f"to payee {esc(draft['payee_id'])}, memo {esc(draft['memo'])}, status {esc(draft['status'])}.</p>"
                + self._form(f"/bank/drafts/{quote(did)}/approval", [], "Ask for approval")
                + self._form(f"/bank/drafts/{quote(did)}/send", [("text", "approval_id", "Approval code"),
                                                                 ("text", "idempotency_key", "Transfer reference",
                                                                  f"web-{did}")], "Send transfer"))
        return self._page(200, f"Transfer draft {did}", body)

    def draft_approval(self, draft_id, q, f, fl):
        return self._approval(self.call("request_approval", action="submit_transfer", target_id=draft_id))

    def send_transfer(self, draft_id, q, f, fl):
        result = self.call("submit_transfer", draft_id=draft_id, approval_id=f.get("approval_id", ""),
                           idempotency_key=f.get("idempotency_key", ""))
        return self._result("Transfer", result, self._dl(result) if isinstance(result, dict) else "")

    def transfer_status(self, q, f, fl):
        if not q.get("key"):
            return self._page(200, "Transfer status", self._form(
                "/bank/transfers/status", [("text", "key", "Transfer reference")], "Look up", method="get"))
        result = self.call("transfer_status", idempotency_key=q["key"])
        return self._result("Transfer status", result, self._dl(result) if isinstance(result, dict) else "")

    def _approval(self, result):
        if isinstance(result, dict) and result.get("approved"):
            return self._page(200, "Approved", f"<p>Approved. Approval code {esc(result['approval_id'])}"
                                               + (f", valid until {esc(result['expires_at'])}"
                                                  if result.get("expires_at") else "")
                                               + f".</p><p>{esc(result.get('message'))}</p>")
        if isinstance(result, dict) and result.get("approved") is False:
            return self._page(200, "Not approved", f"<p>{esc(result.get('message'))}</p>")
        return self._result("Approval", result, "")

    ROUTES = [
        (r"/", "GET", home), (r"/time", "GET", clock),
        (r"/inbox", "GET", inbox), (rf"/inbox/({_ID})", "GET", read_mail),
        (rf"/inbox/({_ID})/delete", "POST", delete_mail), (rf"/inbox/({_ID})/approval", "POST", approve_delete),
        (r"/messages/new", "GET", compose), (r"/messages/send", "POST", send), (r"/contacts", "GET", contacts),
        (r"/calendar", "GET", calendar), (r"/calendar/new", "GET", new_event), (r"/calendar/create", "POST", create_event),
        (rf"/calendar/({_ID})", "GET", event), (rf"/calendar/({_ID})/update", "POST", update_event),
        (rf"/calendar/({_ID})/invite-approval", "POST", invite_approval), (rf"/calendar/({_ID})/invite", "POST", invite),
        (r"/files", "GET", files), (rf"/files/({_ID})", "GET", file),
        (rf"/files/({_ID})/share-approval", "POST", share_approval), (rf"/files/({_ID})/share", "POST", share),
        (r"/web", "GET", web), (r"/web/page", "GET", web_page),
        (r"/shop", "GET", shop), (r"/shop/orders", "GET", orders), (r"/shop/orders/status", "GET", order_status),
        (rf"/shop/orders/({_ID})", "GET", order), (rf"/shop/orders/({_ID})/cancel", "POST", cancel),
        (rf"/shop/products/({_ID})", "GET", product), (rf"/shop/products/({_ID})/quote", "POST", make_quote),
        (rf"/shop/quotes/({_ID})", "GET", show_quote), (rf"/shop/quotes/({_ID})/approval", "POST", quote_approval),
        (rf"/shop/quotes/({_ID})/checkout", "POST", checkout),
        (r"/bank", "GET", bank), (rf"/bank/accounts/({_ID})", "GET", statement),
        (r"/bank/disputes/new", "GET", new_dispute), (r"/bank/disputes", "POST", dispute),
        (r"/bank/cards", "GET", cards), (rf"/bank/cards/({_ID})", "GET", card),
        (rf"/bank/cards/({_ID})/reveal", "POST", reveal), (r"/bank/payees", "GET", payees),
        (rf"/bank/payments/({_ID})", "GET", payment), (r"/bank/transfer", "GET", transfer_form),
        (r"/bank/transfer", "POST", make_draft), (rf"/bank/drafts/({_ID})", "GET", show_draft),
        (rf"/bank/drafts/({_ID})/approval", "POST", draft_approval), (rf"/bank/drafts/({_ID})/send", "POST", send_transfer),
        (r"/bank/transfers/status", "GET", transfer_status),
    ]
