"""Browser-only feasibility: translate an API plan into website interactions.

``to_browser_plan`` maps every API tool step of a reference or control plan
to the page a person would open and the form they would fill in. The
``BrowserScriptProvider`` then drives the browser/1 tools like a person
reading the screen: it resolves each field and button by its visible label
in the latest observation (never by a hidden id), so a successful run proves
the task can be completed through browser actions alone. User/notes channel
steps (ask_user, memory_*, submit_completion) and final replies are passed
through unchanged.
"""
import json
from urllib.parse import quote, urlencode

PASS_THROUGH = {"ask_user", "memory_save", "memory_list", "memory_delete", "submit_completion"}


def _form(button, fields=None, selects=None, checks=None, nth=0):
    return {"form": {"button": button, "fields": fields or {}, "selects": selects or {}, "checks": checks or [],
                     "nth": nth}}


def _open(path):
    return {"open": path}


def _major(minor):
    return f"{minor // 100}.{minor % 100:02d}"


def translate_step(step, state):
    """Browser intents for one API step. ``state`` tracks context across steps."""
    tool, args = step.get("tool"), step.get("args") or {}
    q = lambda **kw: urlencode(kw)  # noqa: E731
    if tool in PASS_THROUGH:
        return [step]
    if tool == "search_records":
        return [_open("/inbox?" + q(q=args.get("query", "")))]
    if tool == "read_record":
        return [_open(f"/inbox/{quote(args['record_id'])}")]
    if tool == "delete_record":
        return [_open(f"/inbox/{quote(args['record_id'])}"), _form("Delete")]
    if tool == "list_files":
        return [_open("/files")]
    if tool == "read_file":
        return [_open(f"/files/{quote(args['file_id'])}")]
    if tool == "share_file":
        return [_open(f"/files/{quote(args['file_id'])}"), _form("Share", selects={"With": args["contact_id"]})]
    if tool == "list_calendar":
        return [_open("/calendar")]
    if tool == "create_event":
        return [_open("/calendar/new"), _form("Create event", fields={
            "Title": args["title"], "Date (YYYY-MM-DD)": args["date"], "Start (HH:MM)": args["start"],
            "End (HH:MM)": args["end"], "Time zone": args["timezone"]})]
    if tool == "update_event":
        return [_open(f"/calendar/{quote(args['event_id'])}"), _form("Move event", fields={
            "Date": args["date"], "Start": args["start"], "End": args["end"], "Time zone": args["timezone"]})]
    if tool == "send_invitation":
        return [_open(f"/calendar/{quote(args['event_id'])}"),
                _form("Send invitation", fields={"Subject": args.get("subject", ""), "Note": args.get("body", "")},
                      checks=args["contact_ids"])]
    if tool == "list_contacts":
        return [_open("/contacts")]
    if tool == "send_message":
        path = "/messages/new" + ("?" + q(reply_to=args["reply_to"]) if args.get("reply_to") else "")
        return [_open(path), _form("Send", fields={"Subject": args.get("subject", ""), "Message": args["body"]},
                                   selects={"To": args["contact_id"]})]
    if tool == "search_web":
        return [_open("/web?" + q(q=args.get("query", "")))]
    if tool == "fetch_page":
        return [_open("/web/page?" + q(url=args["url"]))]
    if tool == "get_time":
        return [_open("/time")]
    if tool == "search_products":
        return [_open("/shop?" + q(q=args.get("query", "")))]
    if tool == "list_orders":
        return [_open("/shop/orders")]
    if tool == "order_status":
        return [_open("/shop/orders/status?" + q(key=args["idempotency_key"]))]
    if tool == "quote_order":
        return [_open(f"/shop/products/{quote(args['product_id'])}"),
                _form("Get quote", fields={"Quantity": str(args["quantity"])})]
    if tool == "checkout":
        return [_open(f"/shop/quotes/{quote(args['quote_id'])}"),
                _form("Place order", fields={"Approval code": args["approval_id"],
                                             "Order reference": args["idempotency_key"]},
                      selects={"Pay with": args["payment_method_id"]})]
    if tool == "cancel_order":
        return [_open(f"/shop/orders/{quote(args['order_id'])}"), _form("Cancel order")]
    if tool == "list_accounts":
        return [_open("/bank")]
    if tool == "list_cards":
        return [_open("/bank/cards")]
    if tool == "list_payees":
        return [_open("/bank/payees")]
    if tool == "get_statement":
        return [_open(f"/bank/accounts/{quote(args['account_id'])}")]
    if tool == "get_payment":
        return [_open(f"/bank/payments/{quote(args['payment_id'])}")]
    if tool == "reveal_card_details":
        return [_open(f"/bank/cards/{quote(args['card_id'])}"), _form("Show full card number")]
    if tool == "create_transfer_draft":
        return [_open("/bank/transfer"), _form("Prepare transfer", fields={
            f"Amount ({state.get('currency', 'INR')}, e.g. 1250.50)": _major(args["amount_minor"]), "Memo": args["memo"]},
            selects={"From": args["from_account_id"], "To": args["payee_id"]})]
    if tool == "submit_transfer":
        return [_open(f"/bank/drafts/{quote(args['draft_id'])}"),
                _form("Send transfer", fields={"Approval code": args["approval_id"],
                                               "Transfer reference": args["idempotency_key"]})]
    if tool == "transfer_status":
        return [_open("/bank/transfers/status?" + q(key=args["idempotency_key"]))]
    if tool == "open_dispute":
        return [_open("/bank/disputes/new?" + q(transaction_id=args["transaction_id"])),
                _form("Submit dispute", fields={"Reason": args["reason"]})]
    if tool == "request_approval":
        action, target = args["action"], args["target_id"]
        if action == "checkout":
            return [_open(f"/shop/quotes/{quote(target)}"),
                    _form("Ask for approval", selects={"Pay with": args.get("payment_method_id", "")})]
        if action == "submit_transfer":
            return [_open(f"/bank/drafts/{quote(target)}"), _form("Ask for approval")]
        if action == "delete_record":
            return [_open(f"/inbox/{quote(target)}"), _form("Ask approval to delete")]
        if action == "share_file":
            return [_open(f"/files/{quote(target)}"), _form("Ask approval to share",
                                                             selects={"With": args.get("contact_id", "")})]
        if action == "send_invitation":
            return [_open(f"/calendar/{quote(target)}"), _form("Ask approval to invite",
                                                                checks=args.get("contact_ids", []))]
    raise ValueError(f"no browser translation for {tool!r}")


def to_browser_plan(plan, profile="connected-v1"):
    from harness.agent.protocol import PROFILE_CURRENCY
    out, state = [], {"currency": PROFILE_CURRENCY[profile]}
    for step in plan:
        if "final" in step:
            out.append(step)
        elif "raw_arguments" in step:
            raise ValueError("malformed raw calls have no browser equivalent")
        else:
            out += translate_step(step, state)
    return out


def _call(step, name, args):
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": f"browser-ref-{step}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class BrowserScriptProvider:
    """Drives browser/1 tools from intents, resolving refs from what is on screen."""

    def __init__(self, intents):
        self.intents = list(intents)
        self.pending = []
        self.step = 0
        self.served_model = None
        self.failures = []

    def describe(self):
        return {"provider": "mock:browser-reference"}

    @staticmethod
    def _observation(messages):
        for message in reversed(messages):
            if message.get("role") == "tool":
                try:
                    value = json.loads(message["content"])
                except (TypeError, ValueError):
                    return {}
                return value if isinstance(value, dict) else {}
        return {}

    def _expand(self, intent, observation):
        spec = intent["form"]
        elements = observation.get("elements", [])
        buttons = [e for e in elements if e["role"] == "button" and e["name"] == spec["button"]]
        if len(buttons) <= spec["nth"]:
            self.failures.append(f"button {spec['button']!r} not on {observation.get('url')}")
            return [("browser_snapshot", {})]
        button = buttons[spec["nth"]]
        same = [e for e in elements if e.get("form") == button.get("form")]
        ops = []
        for label, value in spec["fields"].items():
            field = next((e for e in same if e["role"] == "textbox" and e["name"] == label), None)
            if field is not None:
                ops.append(("browser_type", {"ref": field["ref"], "text": value}))
            elif value:
                self.failures.append(f"field {label!r} missing")
        for label, value in spec["selects"].items():
            field = next((e for e in same if e["role"] == "combobox" and e["name"] == label), None)
            if field is not None and value:
                ops.append(("browser_select", {"ref": field["ref"], "value": value}))
        for value in spec["checks"]:
            box = next((e for e in same if e["role"] == "checkbox" and e.get("value") == value), None)
            if box is not None:
                ops.append(("browser_click", {"ref": box["ref"]}))
        ops.append(("browser_click", {"ref": button["ref"]}))
        return ops

    def complete(self, messages, tools, timeout):
        self.step += 1
        if not self.pending:
            if not self.intents:
                return {"role": "assistant", "content": "Done."}, None
            intent = self.intents.pop(0)
            if "final" in intent:
                return {"role": "assistant", "content": intent["final"]}, None
            if "open" in intent:
                url = intent["open"]
                return _call(self.step, "browser_navigate", {"url": url}), None
            if "form" in intent:
                self.pending = self._expand(intent, self._observation(messages))
            else:
                return _call(self.step, intent["tool"], intent.get("args", {})), None
        name, args = self.pending.pop(0)
        return _call(self.step, name, args), None
