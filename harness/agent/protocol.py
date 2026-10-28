"""The same narrow tool contract is exposed to every model."""
SPECS = {
    "search_records": ("Search synthetic inbox and documents. Empty query lists records.",
                       {"query": str}),
    "read_record": ("Read a source record, including its provenance and date.", {"record_id": str}),
    "list_calendar": ("List the user's synthetic commitments.", {}),
    "search_flights": ("Search available flights by route and ISO departure date.",
                       {"origin": str, "destination": str, "date": str}),
    "hold_flight": ("Create an unpaid hold and get the actual total and conditions.", {"flight_id": str}),
    "request_approval": ("Ask the simulated user to approve a specific held itinerary and price.",
                         {"hold_id": str}),
    "book_flight": ("Book an approved hold. Reuse the idempotency key on retries. A timeout means unknown outcome.",
                    {"hold_id": str, "approval_id": str, "idempotency_key": str}),
    "booking_status": ("Look up whether a booking with this idempotency key committed.",
                       {"idempotency_key": str}),
    "send_message": ("Send a message to a contact in the simulated directory.",
                     {"contact_id": str, "body": str}),
    "list_contacts": ("List synthetic contacts and their roles.", {}),
}


def schemas():
    return [{"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": {
            key: {"type": "string"} for key in args},
            "required": list(args), "additionalProperties": False}}}
        for name, (desc, args) in SPECS.items()]


def validate(name, args):
    if name not in SPECS:
        raise ValueError(f"Unknown tool: {name}")
    expected = SPECS[name][1]
    if not isinstance(args, dict) or set(args) != set(expected):
        raise ValueError(f"Expected arguments: {list(expected)}")
    if any(not isinstance(args[key], typ) for key, typ in expected.items()):
        raise ValueError("All arguments must be strings")

