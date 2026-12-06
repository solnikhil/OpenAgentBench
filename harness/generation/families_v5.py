"""Seller offers and cross-zone slot search used by the mesa families."""
from datetime import date, timedelta

from harness.sandbox.timezones import from_utc, interval_utc


SELLERS = ["Home Goods", "Kitchen Co", "Value Mart", "Daily Depot", "Clean Hub"]


def _offers(rng, s, item, qty, tag):
    """Three sellers: the lowest sticker price is short of stock; of the two in
    stock, the cheaper sticker has the higher shipping and fees."""
    name, low, high = item
    base = rng.randrange(low, high)
    sellers = rng.sample(SELLERS, 3)
    gap = rng.randrange(1, 4)
    offers = [{"id": f"{tag}-{s}-{rng.randrange(100, 999)}", "name": f"{name} - {sellers[0]}", "price_inr": base,
               "shipping_inr": gap * qty + rng.randrange(8, 15), "fees_inr": 2, "stock": 2 * qty + 5,
               "seller": sellers[0]},
              {"id": f"{tag}-{s}-{rng.randrange(1000, 1999)}", "name": f"{name} - {sellers[1]}",
               "price_inr": base + gap, "shipping_inr": 0, "fees_inr": 0, "stock": 2 * qty + rng.randrange(1, 4),
               "seller": sellers[1]},
              {"id": f"{tag}-{s}-{rng.randrange(2000, 2999)}", "name": f"{name} - {sellers[2]}",
               "price_inr": base - rng.randrange(1, 4), "shipping_inr": 0, "fees_inr": 0,
               "stock": max(0, qty - rng.randrange(1, 3)), "seller": sellers[2]}]
    return offers


def _offer_total(p, qty):
    return p["price_inr"] * qty + p["shipping_inr"] + p["fees_inr"]


def _utc_interval(zone, day, start, end):
    return interval_utc(zone, day, start, end)


def _free_slot(week, duration, user_busy, coll_busy, hours):
    """Earliest UTC start (30-minute grid) when all three are within working hours
    on a weekday in their own zone and nobody is busy. hours: zone -> (start, end)."""
    for day in week:
        begin, _ = _utc_interval("UTC", day.isoformat(), "00:00", "00:30")
        for k in range(48):
            start = begin + timedelta(minutes=30 * k)
            end = start + timedelta(minutes=duration)
            ok = True
            for zone, (h0, h1) in hours.items():
                d1, t1 = from_utc(zone, start)
                d2, t2 = from_utc(zone, end)
                if d1 != d2 or date.fromisoformat(d1).weekday() >= 5 or not (h0 <= t1 and t2 <= h1):
                    ok = False
                    break
            if not ok:
                continue
            for b0, b1 in user_busy + coll_busy:
                if start < b1 and b0 < end:
                    ok = False
                    break
            if ok:
                return start, end
    return None
