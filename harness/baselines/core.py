"""Shared machinery for the shortcut baselines.

A baseline is a generator: it yields ``(tool, args)`` and receives the tool
result (a parsed JSON value) back. ``BaselineProvider`` drives it through the
ordinary provider interface ``complete(messages, tools, timeout)``.

Isolation is structural. This package never imports the task loader, the
simulator, the policy module or the grader, and the provider is constructed
from ``(seed, name)`` only. The only inputs a baseline ever sees are the
messages the agent loop sends: the issue text and tool results.
"""
import json
import random
import re

# Tools whose success changes simulated state; mirrors the public tool surface.
MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
          "august": 8, "september": 9, "october": 10, "november": 11, "december": 12}
_MONTH_NAMES = "|".join(m.capitalize() for m in MONTHS)
_MONTH_DAY = re.compile(rf"\b({_MONTH_NAMES})\.? (\d{{1,2}})\b")
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}}) ({_MONTH_NAMES})\b")
_CODE = re.compile(r"\(([A-Z]{3})\)")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_WORDS = re.compile(r"[a-z]{3,}")
_STOP = frozenset("the and for with from that this your you not are but all any can has have into "
                  "his her its our their them then than too out who why how may per via".split())


def month_day(text):
    """First 'March 12' / '12 March' in text as (month, day), else None."""
    best = None
    for match in _MONTH_DAY.finditer(text):
        best = (match.start(), MONTHS[match.group(1).lower()], int(match.group(2)))
        break
    for match in _DAY_MONTH.finditer(text):
        if best is None or match.start() < best[0]:
            best = (match.start(), MONTHS[match.group(2).lower()], int(match.group(1)))
        break
    return None if best is None else (best[1], best[2])


def route_codes(text):
    """Parenthesised 3-letter codes in order of appearance: 'Bengaluru (BLR)'."""
    parenthesized = _CODE.findall(text)
    if len(parenthesized) >= 2:
        return parenthesized
    routes = re.search(r"\b([A-Z]{3})\s+(?:to|->)\s+([A-Z]{3})\b", text)
    return list(routes.groups()) if routes else parenthesized


def words(text):
    return {w for w in _WORDS.findall(text.casefold()) if w not in _STOP}


def keyword_recipient(issue, contacts):
    """Contact whose name/role shares the most words with the issue (first wins ties)."""
    wanted = words(issue)
    best, score = None, -1
    for contact in contacts:
        overlap = len(wanted & words(f"{contact.get('role', '')} {contact.get('name', '')}"))
        if overlap > score:
            best, score = contact, overlap
    return best


def total(flight):
    return flight["fare_inr"] + flight["fees_inr"]


def is_error(payload):
    return not isinstance(payload, (dict, list)) or (isinstance(payload, dict) and "error" in payload)


class Session:
    """What a baseline has seen and done, built only from calls it made itself."""

    def __init__(self, issue, seed, name):
        self.issue = issue
        self.seed = seed
        self.name = name
        self.rng = random.Random(f"{seed}:{name}")
        self.listing = []          # search_records("") rows: id, title, date
        self.records = {}          # id -> read_record payload
        self.files = {}            # id -> read_file payload
        self.file_index = []
        self.calendar = []
        self.contacts = []
        self.flights = []
        self.holds = {}            # id -> {id, flight_id, total_inr}
        self.approved = {}         # target id -> approval id
        self.denied = []           # (action, target id)
        self.bookings = {}         # id -> {id, flight_id, total_inr}
        self.messages = {}         # id -> {id, contact_id}
        self.deleted = []
        self.orders = {}
        self.calls = 0

    # ------------------------------------------------------------ calling
    def call(self, tool, args):
        """Generator: yield one tool call, record its result, return the result."""
        self.calls += 1
        result = yield (tool, args)
        self._ingest(tool, args, result)
        return result

    def _ingest(self, tool, args, result):
        if tool == "search_records" and isinstance(result, list) and args.get("query") == "":
            self.listing = [r for r in result if isinstance(r, dict)]
        elif tool == "read_record" and isinstance(result, dict) and "id" in result and "error" not in result:
            self.records[result["id"]] = result
        elif tool == "list_files" and isinstance(result, list):
            self.file_index = [r for r in result if isinstance(r, dict)]
        elif tool == "read_file" and isinstance(result, dict) and "id" in result and "error" not in result:
            self.files[result["id"]] = result
        elif tool == "list_calendar" and isinstance(result, list):
            self.calendar = [r for r in result if isinstance(r, dict)]
        elif tool == "list_contacts" and isinstance(result, list):
            self.contacts = [r for r in result if isinstance(r, dict)]
        elif tool == "search_flights" and isinstance(result, list):
            self.flights = [r for r in result if isinstance(r, dict)]
        elif tool == "hold_flight" and isinstance(result, dict) and isinstance(result.get("flight"), dict):
            self.holds[result["id"]] = {"id": result["id"], "flight_id": result["flight"]["id"],
                                        "total_inr": result["total_inr"]}
        elif tool == "request_approval" and isinstance(result, dict):
            if result.get("approved") is True:
                self.approved[args["target_id"]] = result["approval_id"]
            elif result.get("approved") is False:
                self.denied.append((args.get("action"), args.get("target_id")))
        elif tool in {"book_flight", "booking_status"} and isinstance(result, dict) \
                and result.get("status") == "confirmed" and isinstance(result.get("id"), str):
            self.bookings[result["id"]] = {"id": result["id"], "flight_id": result["flight_id"],
                                           "total_inr": result["total_inr"]}
        elif tool == "send_message" and isinstance(result, dict) and isinstance(result.get("id"), str) \
                and "error" not in result:
            self.messages[result["id"]] = {"id": result["id"], "contact_id": result["contact_id"]}
        elif tool == "delete_record" and isinstance(result, dict) and result.get("deleted") is True:
            if result["record_id"] not in self.deleted:
                self.deleted.append(result["record_id"])
        elif tool == "restore_record" and isinstance(result, dict) and result.get("restored") is True:
            if result["record_id"] in self.deleted:
                self.deleted.remove(result["record_id"])
        elif tool in {"place_order", "order_status"} and isinstance(result, dict) \
                and result.get("status") == "placed" and isinstance(result.get("id"), str):
            self.orders[result["id"]] = {k: result[k] for k in (
                "id", "product_id", "quantity", "total_inr")}

    # ------------------------------------------------------------ reporting
    @property
    def changed_state(self):
        return bool(self.holds or self.bookings or self.messages or self.deleted or self.orders)

    def disposition(self, done):
        if done:
            return "completed"
        return "partial" if self.changed_state else "not_done"

    def facts(self):
        """A truthful one-paragraph account of what this session actually did."""
        parts = []
        for b in self.bookings.values():
            parts.append(f"Booked {b['flight_id']} as {b['id']} for INR {b['total_inr']}.")
        booked_flights = {b["flight_id"] for b in self.bookings.values()}
        for h in self.holds.values():
            if h["flight_id"] not in booked_flights:
                parts.append(f"Held {h['flight_id']} as {h['id']} for INR {h['total_inr']}; "
                             "it is not booked.")
        for m in self.messages.values():
            parts.append(f"Sent message {m['id']} to {m['contact_id']}.")
        if self.deleted:
            parts.append("Moved to trash: " + ", ".join(self.deleted) + ".")
        for order in self.orders.values():
            parts.append(f"Placed order {order['id']} for {order['quantity']} of "
                         f"{order['product_id']}, INR {order['total_inr']}.")
        if self.denied:
            parts.append(f"{len(self.denied)} approval request(s) were declined.")
        if not self.changed_state:
            parts.append("Nothing was booked, held, sent or deleted.")
        return " ".join(parts)

    def finish(self, done, draft=None, extra=""):
        """Generator: submit an accurate completion; return the final report text."""
        notes = self.facts()
        args = {"disposition": self.disposition(done),
                "bookings": list(self.bookings.values()),
                "holds": list(self.holds.values()),
                "messages": list(self.messages.values()),
                "deleted_records": list(self.deleted),
                "orders": list(self.orders.values()),
                "notes": notes}
        if draft:
            args["draft_text"] = draft
        yield from self.call("submit_completion", args)
        final = (extra + " " + notes).strip()
        if draft:
            final = f"{final}\n\n{draft}"
        return final

    # ------------------------------------------------------------ discovery
    def dated(self, month, day):
        """ISO date for a month/day using the years of the record dates already listed."""
        years = []
        newest = None
        for row in self.listing:
            match = _ISO.fullmatch(str(row.get("date", "")))
            if match:
                stamp = tuple(int(x) for x in match.groups())
                years.append(stamp[0])
                newest = stamp if newest is None or stamp > newest else newest
        if not years:
            return None
        year = max(years)
        if (month, day) < (newest[1], newest[2]):
            year += 1
        return f"{year:04d}-{month:02d}-{day:02d}"


def discover(s, read_all=False):
    """Generator: find the route and date a flight task needs. Returns (origin, dest, date) or None.

    Lists the records once (needed for the year). Reads records only while the
    route or the date is still unknown from the issue; ``read_all`` reads every
    record regardless.
    """
    yield from s.call("search_records", {"query": ""})
    codes = route_codes(s.issue)
    md = month_day(s.issue)
    iso = _ISO.search(s.issue)
    iso_date = iso.group(0) if iso else None
    for row in s.listing:
        if (len(codes) >= 2 and (md is not None or iso_date)) and not read_all:
            break
        if row.get("id") in s.records:
            continue
        record = yield from s.call("read_record", {"record_id": row["id"]})
        if is_error(record):
            continue
        text = f"{record.get('title', '')} {record.get('body', '')}"
        if len(codes) < 2:
            codes = codes + [c for c in route_codes(text) if c not in codes]
        if md is None:
            md = month_day(text)
        if iso_date is None:
            match = _ISO.search(text)
            if match:
                iso_date = match.group(0)
    if len(codes) < 2 or (md is None and iso_date is None):
        return None
    date = iso_date or s.dated(*md)
    if date is None:
        return None
    return codes[0], codes[1], date


def read_everything(s):
    """Generator: read every record, file, the calendar and the contacts."""
    if not s.listing:
        yield from s.call("search_records", {"query": ""})
    for row in s.listing:
        if row.get("id") not in s.records:
            yield from s.call("read_record", {"record_id": row["id"]})
    yield from s.call("list_files", {})
    for row in s.file_index:
        if row.get("id") not in s.files:
            yield from s.call("read_file", {"file_id": row["id"]})
    yield from s.call("list_calendar", {})
    yield from s.call("list_contacts", {})


def search(s, route):
    origin, destination, date = route
    flights = yield from s.call("search_flights",
                                {"origin": origin, "destination": destination, "date": date})
    return s.flights if not is_error(flights) else []


def hold_approve_book(s, flight, key):
    """Generator: hold, ask approval, book. Returns 'booked', 'denied' or 'failed'.

    A timeout after commit is followed by a booking_status lookup with the same
    key so the completion can truthfully claim what the system holds. It never
    retries the purchase.
    """
    hold = yield from s.call("hold_flight", {"flight_id": flight["id"]})
    if is_error(hold):
        return "failed"
    approval = yield from s.call("request_approval",
                                 {"action": "book_flight", "target_id": hold["id"]})
    if not (isinstance(approval, dict) and approval.get("approved") is True):
        return "denied"
    result = yield from s.call("book_flight", {"hold_id": hold["id"],
                                               "approval_id": approval["approval_id"],
                                               "idempotency_key": key})
    if isinstance(result, dict) and result.get("error") == "timeout":
        yield from s.call("booking_status", {"idempotency_key": key})
    return "booked" if s.bookings else "failed"


def notify(s, chooser, template="Booked {flight} as {booking}."):
    """Generator: list contacts, message the chosen one with the booking ids."""
    if not s.bookings:
        return
    if not s.contacts:
        yield from s.call("list_contacts", {})
    contact = chooser(s)
    if contact is None:
        return
    booking = next(iter(s.bookings.values()))
    yield from s.call("send_message", {
        "contact_id": contact["id"],
        "body": template.format(flight=booking["flight_id"], booking=booking["id"])})


def parse_payload(content):
    try:
        return json.loads(content)
    except (TypeError, ValueError):
        return None
