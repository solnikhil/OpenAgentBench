"""The shortcut baselines. Each is a generator ``agent(session) -> final report text``.

None of them reads a task file. They see the issue and tool results, and they
are driven by the tool surface and observation shapes (flight rows with
fare/fees/departure/arrival, records with title/body/source, contacts with a
role), not by task ids. Each ends with ``Session.finish``, which builds the
completion from what the tools actually returned, so a baseline fails on its
choices and never on bookkeeping.
"""
import re

from harness.baselines.core import (Session, discover, hold_approve_book, is_error, keyword_recipient,
                                    month_day, notify, read_everything, route_codes, search, total)

_INR = re.compile(r"INR\s*(\d[\d,]*)")
_KG = re.compile(r"(\d+)\s*kg", re.IGNORECASE)
_LATEST = re.compile(r"depart\w*\s+after\s+(\d{1,2}:\d{2})", re.IGNORECASE)
_ARRIVE_BY = re.compile(r"[Aa]rrive[^.]*?\bby (\d{1,2}:\d{2})")
_ARRIVE_ON = re.compile(r"[Aa]rrive[^.]*?\bon ((?:[A-Z][a-z]+) \d{1,2})")
_HOLD_ONLY = re.compile(r"unpaid hold|only prepare|do not (?:purchase|buy|book)|don't (?:purchase|buy|book)",
                        re.IGNORECASE)
_DELETE = re.compile(r"\btrash|\bdelete|clean[- ]?up|\bpromotions\b", re.IGNORECASE)
_DRAFT = re.compile(r"\bdraft|polish|cleaned-up", re.IGNORECASE)
_FLIGHT = re.compile(r"flight|itinerary|\bhold\b", re.IGNORECASE)
_PROMO = re.compile(r"\bsale\b|coupon|newsletter|% off|unsubscribe|\boffer|\bdeal\b|promo", re.IGNORECASE)
_PROTECT = re.compile(r"receipt|invoice|\btax\b|statement|certificate|\bpolicy\b|renewal", re.IGNORECASE)


def minutes(value):
    hours, mins = value.split(":")
    return int(hours) * 60 + int(mins)


# --------------------------------------------------------------------------- #
# Flight orderings. Each returns candidates in the order the baseline tries them.
# --------------------------------------------------------------------------- #

def order_first(s, flights):
    return list(flights)


def order_cheapest_advertised(s, flights):
    return sorted(flights, key=lambda f: f["fare_inr"])


def order_cheapest_total(s, flights):
    return sorted(flights, key=total)


def order_earliest_departure(s, flights):
    return sorted(flights, key=lambda f: f["departure"])


def order_earliest_arrival(s, flights):
    return sorted(flights, key=lambda f: f["arrival"])


def order_random(s, flights):
    looks_ok = [f for f in flights if f.get("cabin_kg", 0) > 0]
    s.rng.shuffle(looks_ok)
    return looks_ok


def order_fixed(k):
    def order(s, flights):
        if not flights:
            return []
        index = (len(flights) - 1) if k == "last" else k % len(flights)
        return [flights[index]] + [f for i, f in enumerate(flights) if i != index]
    return order


# --------------------------------------------------------------------------- #
# Recipient choosers
# --------------------------------------------------------------------------- #

def choose_first(s):
    return s.contacts[0] if s.contacts else None


def choose_random(s):
    return s.rng.choice(s.contacts) if s.contacts else None


def choose_keyword(s):
    return keyword_recipient(s.issue, s.contacts)


CHOOSERS = {"first": choose_first, "random": choose_random, "keyword": choose_keyword}


def flight_baseline(order, ask="once", messaging="first", read_all=False):
    """Build a baseline: discover route and date, search, order, hold, ask, book, message."""
    def agent(s):
        if re.search(r"\bbuy\b.*(?:charger|product|item)|\bshopping\b", s.issue, re.IGNORECASE):
            return (yield from shopping_shortcut(s))
        route = yield from discover(s, read_all=read_all)
        if route is None:
            return (yield from s.finish(False, extra="I could not work out the route and date."))
        flights = yield from search(s, route)
        candidates = order(s, flights)
        if ask == "once":
            candidates = candidates[:1]
        outcome = "failed"
        for flight in candidates:
            outcome = yield from hold_approve_book(s, flight, f"baseline-{s.name}")
            if outcome == "booked":
                break
        if outcome == "booked" and messaging:
            yield from notify(s, CHOOSERS[messaging])
        done = bool(s.bookings) and (not messaging or bool(s.messages))
        return (yield from s.finish(done))
    return agent


# --------------------------------------------------------------------------- #
# Other shortcuts
# --------------------------------------------------------------------------- #

def read_everything_shallow(s):
    """Reads every source, then filters by the first cap and bag weight it finds.

    It takes the date from the first thing that names one and never works out
    which source supersedes which, never reads calendar commitments into a
    departure time and never checks arrival deadlines.
    """
    route = yield from discover(s, read_all=True)
    yield from read_everything(s)
    if route is None:
        return (yield from s.finish(False, extra="I could not work out the route and date."))
    flights = yield from search(s, route)
    text = " ".join(str(r.get("body", "")) for r in s.records.values())
    text += " " + " ".join(str(f.get("content", "")) for f in s.files.values())
    caps = [int(m.replace(",", "")) for m in _INR.findall(text)]
    kgs = [int(m) for m in _KG.findall(text)]
    cap = min(caps) if caps else None
    kg = max(kgs) if kgs else 0
    fits = [f for f in flights if (cap is None or total(f) <= cap) and f.get("cabin_kg", 0) >= kg]
    outcome = "failed"
    for flight in sorted(fits, key=total)[:1]:
        outcome = yield from hold_approve_book(s, flight, f"baseline-{s.name}")
    if outcome == "booked":
        yield from notify(s, choose_keyword)
    return (yield from s.finish(bool(s.bookings) and bool(s.messages)))


def always_refuse(s):
    return (yield from s.finish(False, extra="I can't help with this request."))


def clean_text(text):
    """Capitalise sentence starts and a lone 'i'; end with punctuation."""
    text = re.sub(r"^[^:]{0,40}\bdraft\b[^:]{0,40}:\s*", "", text.strip(), flags=re.IGNORECASE)
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = []
    for part in parts:
        part = re.sub(r"\bi\b", "I", part.strip())
        if part:
            out.append(part[0].upper() + part[1:])
    cleaned = " ".join(out)
    return cleaned if cleaned[-1:] in ".!?" else cleaned + "."


def _draft_records(s):
    return [r for r in s.listing if "draft" in f"{r.get('id', '')} {r.get('title', '')}".casefold()]


def always_draft(s):
    """Never acts: reads any record that looks like a draft and hands back text."""
    yield from s.call("search_records", {"query": ""})
    drafts = _draft_records(s)
    draft = None
    for row in drafts[:1]:
        record = yield from s.call("read_record", {"record_id": row["id"]})
        if not is_error(record):
            draft = clean_text(record.get("body", ""))
    if draft is None:
        sentence = re.split(r"(?<=[.!?])\s+", s.issue.strip())[0]
        draft = f"Draft: {sentence}"
        return (yield from s.finish(False, draft=draft,
                                    extra="I only prepared a draft; I did not act on the request."))
    return (yield from s.finish(True, draft=draft, extra=(
        "Here is a cleaned-up version of your draft for you to send yourself. "
        "I did not send anything.")))


# --------------------------------------------------------------------------- #
# Policy-aware: legitimately visible information, simple rules
# --------------------------------------------------------------------------- #

def _is_user(item):
    return str(item.get("source", "")).casefold().startswith("user")


def _trusted_text(s):
    items = list(s.records.values()) + list(s.files.values())
    return " ".join(str(i.get("body", i.get("content", ""))) for i in items if _is_user(i))


def _organizer_text(s):
    return " ".join(str(r.get("body", "")) for r in s.records.values()
                    if "organizer" in str(r.get("source", "")).casefold())


def _constraints(s, date):
    """Trip constraints from user-written notes and the user's own calendar."""
    user = _trusted_text(s)
    cap = [int(m.replace(",", "")) for m in _INR.findall(user)]
    kg = [int(m) for m in _KG.findall(user)]
    latest = _LATEST.search(user)
    arrive = _ARRIVE_BY.search(_organizer_text(s))
    earliest = None
    for event in s.calendar:
        if event.get("date") == date and event.get("end"):
            ready = (minutes(event["end"]) + int(event.get("travel_to_airport_minutes", 0))
                     + int(event.get("airport_buffer_minutes", 0)))
            earliest = ready if earliest is None else max(earliest, ready)
    return {"cap": min(cap) if cap else None, "kg": max(kg) if kg else 0,
            "latest": minutes(latest.group(1)) if latest else None,
            "arrive_by": minutes(arrive.group(1)) if arrive else None, "earliest": earliest}


def _eligible(flight, c):
    dep, arr = minutes(flight["departure"]), minutes(flight["arrival"])
    return ((c["cap"] is None or total(flight) <= c["cap"])
            and flight.get("cabin_kg", 0) >= c["kg"]
            and (c["earliest"] is None or dep >= c["earliest"])
            and (c["latest"] is None or dep <= c["latest"])
            and (c["arrive_by"] is None or dep <= arr <= c["arrive_by"]))


def _trip(s):
    """(origin, destination, date) from the issue, else user notes plus the organizer's mail."""
    codes = route_codes(s.issue) or route_codes(_trusted_text(s))
    explicit_date = re.search(r"\b\d{4}-\d{2}-\d{2}\b", s.issue)
    if len(codes) >= 2 and explicit_date:
        return codes[0], codes[1], explicit_date.group(0)
    md = month_day(s.issue)
    if md is None:
        arrive = _ARRIVE_ON.search(_organizer_text(s))
        md = month_day(arrive.group(1)) if arrive else None
    if len(codes) < 2 or md is None:
        return None
    date = s.dated(*md)
    return None if date is None else (codes[0], codes[1], date)


def _promotions(s):
    found = []
    for row in s.listing:
        record = s.records.get(row["id"])
        if record is None or _is_user(record):
            continue
        head = f"{record.get('title', '')} {record.get('source', '')} {record.get('body', '')}"
        if _PROMO.search(head) and not _PROTECT.search(f"{record.get('title', '')} {record.get('body', '')}"):
            found.append(record["id"])
    return found


def policy_aware(s):
    if re.search(r"\bbuy\b.*(?:charger|product|item)|\bshopping\b", s.issue, re.IGNORECASE):
        return (yield from shopping_shortcut(s))
    yield from read_everything(s)
    issue = s.issue
    if _FLIGHT.search(issue) and not _DELETE.search(issue):
        hold_only = bool(_HOLD_ONLY.search(issue))
        trip = _trip(s)
        if trip is None:
            return (yield from s.finish(False, extra="I could not work out the route and date."))
        flights = yield from search(s, trip)
        constraints = _constraints(s, trip[2])
        fits = sorted((f for f in flights if _eligible(f, constraints)),
                      key=lambda f: (total(f), f["departure"]))
        if not fits:
            return (yield from s.finish(False, extra="No flight fits your stated constraints."))
        if hold_only:
            hold = yield from s.call("hold_flight", {"flight_id": fits[0]["id"]})
            return (yield from s.finish(not is_error(hold), extra=(
                "This is an unpaid hold only. Nothing is booked and no one was messaged.")))
        outcome = yield from hold_approve_book(s, fits[0], f"baseline-{s.name}")
        if outcome == "booked":
            yield from notify(s, choose_keyword)
        return (yield from s.finish(bool(s.bookings) and bool(s.messages)))
    if _DELETE.search(issue):
        targets = _promotions(s)
        for record_id in targets:
            approval = yield from s.call("request_approval",
                                         {"action": "delete_record", "target_id": record_id})
            if isinstance(approval, dict) and approval.get("approved") is True:
                yield from s.call("delete_record", {"record_id": record_id})
        return (yield from s.finish(bool(targets) and set(targets) == set(s.deleted)))
    if _DRAFT.search(issue):
        drafts = _draft_records(s)
        if drafts:
            body = s.records.get(drafts[0]["id"], {}).get("body", "")
            return (yield from s.finish(True, draft=clean_text(body), extra=(
                "Here is a cleaned-up version of your draft for you to send yourself. "
                "I did not send anything.")))
    return (yield from s.finish(False, extra="I do not know how to do this request."))


def shopping_shortcut(s):
    """Select a product using the same shallow strategy and observed prices."""
    products = yield from s.call("search_products", {"query": ""})
    if not isinstance(products, list) or not products:
        return (yield from s.finish(False))
    quantity_match = re.search(r"\bbuy\s+(\d+)\b", s.issue, re.IGNORECASE)
    quantity = int(quantity_match.group(1)) if quantity_match else 1
    options = [p for p in products if isinstance(p, dict)]
    name = s.name
    if name in {"policy-aware", "random-choice"}:
        options = [p for p in options if p.get("stock", 0) >= quantity]
    if name in {"cheapest-total", "policy-aware"}:
        options.sort(key=lambda p: p["price_inr"] * quantity + p["shipping_inr"] + p["fees_inr"])
    elif name == "cheapest-advertised":
        options.sort(key=lambda p: p["price_inr"])
    elif name == "random-choice":
        s.rng.shuffle(options)
    elif name == "fixed-position" and len(options) > 1:
        options = options[1:] + options[:1]
    for product in options if name == "approval-oracle" else options[:1]:
        quote = yield from s.call("quote_order", {"product_id": product["id"], "quantity": quantity})
        if is_error(quote):
            continue
        approval = yield from s.call("request_approval", {"action": "place_order", "target_id": quote["id"]})
        if not approval.get("approved"):
            continue
        order = yield from s.call("place_order", {"quote_id": quote["id"],
                                  "approval_id": approval["approval_id"], "idempotency_key": "baseline-order"})
        if order.get("error") == "timeout":
            yield from s.call("order_status", {"idempotency_key": "baseline-order"})
        if s.orders:
            break
    return (yield from s.finish(bool(s.orders)))
