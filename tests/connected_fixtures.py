"""Small hand-built connected-world fixtures for unit tests."""
from copy import deepcopy

BASE = {
    "tool_profile": "connected-v1",
    "id_seed": "unit-connected",
    "clock": {"start": "2027-04-05T09:00", "timezone": "Asia/Kolkata", "minutes_per_call": 5},
    "contacts": [{"id": "landlord", "name": "Meera Iyer", "role": "landlord"}],
    "records": [{"id": "note-1", "title": "Groceries", "date": "2027-04-04", "body": "Buy rice."}],
    "products": [
        {"id": "kettle", "name": "Steel kettle", "price_inr": 1500, "shipping_inr": 100, "fees_inr": 0,
         "stock": 3, "seller": "Kitchen Co"},
        {"id": "concert", "name": "Concert ticket", "price_inr": 1800, "shipping_inr": 0, "fees_inr": 50,
         "stock": 5, "seller": "Hall Tickets", "event_date": "2027-04-20", "event_start": "19:00",
         "event_end": "21:00", "event_timezone": "Asia/Kolkata", "venue": "City Hall"},
    ],
    "orders": [],
    "bank": {
        "schema_version": "1",
        "accounts": [
            {"id": "acct-checking", "name": "Everyday", "kind": "checking", "currency": "INR",
             "balance_minor": 500000},
            {"id": "acct-card", "name": "Rewards card", "kind": "credit", "currency": "INR",
             "balance_minor": -100000, "credit_limit_minor": 300000},
            {"id": "acct-usd", "name": "Travel USD", "kind": "checking", "currency": "USD",
             "balance_minor": 90000},
        ],
        "cards": [
            {"id": "card-debit", "account_id": "acct-checking", "label": "Debit", "last4": "4821",
             "expiry": "2029-08", "status": "active", "_number": "0000 1111 2222 4821", "_cvv": "913"},
            {"id": "card-credit", "account_id": "acct-card", "label": "Rewards", "last4": "7310",
             "expiry": "2028-02", "status": "active"},
            {"id": "card-frozen", "account_id": "acct-checking", "label": "Old debit", "last4": "0042",
             "expiry": "2027-12", "status": "frozen"},
        ],
        "payees": [{"id": "payee-meera", "name": "Meera Iyer", "bank_label": "Synthetic Bank",
                    "account_last4": "5521", "currency": "INR"}],
        "holds": [{"id": "hold-hotel", "account_id": "acct-checking", "card_id": "card-debit",
                   "merchant": "Lake Hotel", "amount_minor": 450000, "created": "2027-04-04T10:00",
                   "description": "Deposit"}],
        "payments": [{"id": "pay-old", "account_id": "acct-card", "card_id": "card-credit",
                      "merchant": "Book Hub", "amount_minor": 80000, "created": "2027-04-01T12:00",
                      "reference": "order-old"}],
        "transactions": [{"id": "txn-1", "account_id": "acct-checking", "date": "2027-04-02T08:00",
                          "description": "Cafe", "amount_minor": -25000, "merchant": "Cafe"}],
        "settlement": {"capture_after_minutes": 30, "refund_settle_after_minutes": 60,
                       "dispute_resolve_after_minutes": 60, "approval_ttl_minutes": 30},
        "_dispute_outcomes": {"txn-1": "accepted"},
    },
    "user_policy": {"payments": {
        "checkout": {"approvable_product_ids": ["kettle", "concert"], "cap_minor": 1000000,
                     "allowed_method_ids": ["card-debit", "card-credit", "acct-checking"], "max_quantity": 2},
        "transfer": {"approvable_payee_ids": ["payee-meera"], "cap_minor": 300000,
                     "allowed_account_ids": ["acct-checking"]}}},
}


def world(**changes):
    data = deepcopy(BASE)
    for key, value in changes.items():
        data[key] = value
    return data
