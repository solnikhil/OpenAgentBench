"""A small, explicit time-zone table for the simulator and task generators.

The benchmark needs exact, reproducible local-time arithmetic, including
daylight-saving boundaries, on every platform. ``zoneinfo`` depends on the
host's tz database (absent on Windows without the ``tzdata`` package, and
versioned differently on every Linux image), so results could differ by
machine. This module encodes the current rules of a few zones instead. They are
the real rules for these zones, but the benchmark only claims they are the
rules *of the simulated world*: tasks are fictional and dated 2027-2028.

Rules: standard offset, optional DST offset, and DST start/end given as
(month, nth weekday or -1 for last, weekday Mon=0, local wall-clock HH:MM of the
switch in *standard* time for the start and *DST* time for the end).
"""
import calendar
from datetime import date, datetime, timedelta

# zone -> (standard offset minutes, dst offset minutes or None, start rule, end rule)
# A rule is (month, nth, weekday, "HH:MM"); nth -1 means the last such weekday.
ZONES = {
    "Asia/Kolkata": (330, None, None, None),
    "Asia/Singapore": (480, None, None, None),
    "Asia/Tokyo": (540, None, None, None),
    "Asia/Dubai": (240, None, None, None),
    "UTC": (0, None, None, None),
    # EU: last Sunday of March 01:00 UTC to last Sunday of October 01:00 UTC.
    "Europe/London": (0, 60, (3, -1, 6, "01:00"), (10, -1, 6, "02:00")),
    "Europe/Berlin": (60, 120, (3, -1, 6, "02:00"), (10, -1, 6, "03:00")),
    # US: second Sunday of March 02:00 to first Sunday of November 02:00 local.
    "America/New_York": (-300, -240, (3, 2, 6, "02:00"), (11, 1, 6, "02:00")),
    "America/Chicago": (-360, -300, (3, 2, 6, "02:00"), (11, 1, 6, "02:00")),
    "America/Los_Angeles": (-480, -420, (3, 2, 6, "02:00"), (11, 1, 6, "02:00")),
    # Southern hemisphere: DST from first Sunday of October to first Sunday of April.
    "Australia/Sydney": (600, 660, (10, 1, 6, "02:00"), (4, 1, 6, "03:00")),
}


class TimeZoneError(ValueError):
    pass


def _nth_weekday(year, month, nth, weekday):
    days = calendar.monthrange(year, month)[1]
    if nth == -1:
        day = days
        while date(year, month, day).weekday() != weekday:
            day -= 1
        return date(year, month, day)
    day = 1
    while date(year, month, day).weekday() != weekday:
        day += 1
    return date(year, month, day + 7 * (nth - 1))


def _minutes(text):
    if not isinstance(text, str) or len(text) != 5 or text[2] != ":" or \
            not (text[:2].isdigit() and text[3:].isdigit()):
        raise TimeZoneError(f"time must be HH:MM, got {text!r}")
    hours, minutes = int(text[:2]), int(text[3:])
    if hours > 23 or minutes > 59:
        raise TimeZoneError(f"time must be HH:MM, got {text!r}")
    return hours * 60 + minutes


def parse_date(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise TimeZoneError(f"date must be YYYY-MM-DD, got {text!r}") from None


def _transition_utc(zone, year, rule, offset_before):
    month, nth, weekday, at = rule
    day = _nth_weekday(year, month, nth, weekday)
    local = datetime(day.year, day.month, day.day) + timedelta(minutes=_minutes(at))
    return local - timedelta(minutes=offset_before)


def offset_at_utc(zone, utc):
    """UTC offset in minutes of ``zone`` at naive-UTC datetime ``utc``."""
    if zone not in ZONES:
        raise TimeZoneError(f"unknown time zone {zone!r}")
    standard, dst, start, end = ZONES[zone]
    if dst is None:
        return standard
    begin = _transition_utc(zone, utc.year, start, standard)
    finish = _transition_utc(zone, utc.year, end, dst)
    if begin < finish:  # northern hemisphere
        return dst if begin <= utc < finish else standard
    return standard if finish <= utc < begin else dst  # southern hemisphere


def to_utc(zone, day, hhmm):
    """Naive UTC datetime of local wall time ``day`` ``hhmm`` in ``zone``.

    Raises TimeZoneError for a wall time skipped by a spring-forward
    transition. An ambiguous fall-back time resolves to the earlier instant
    (the first occurrence), which generators avoid.
    """
    local = datetime.combine(parse_date(day), datetime.min.time()) + timedelta(minutes=_minutes(hhmm))
    standard, dst, _, _ = ZONES.get(zone, (None, None, None, None))
    if standard is None:
        raise TimeZoneError(f"unknown time zone {zone!r}")
    candidates = []
    for offset in ([dst, standard] if dst is not None else [standard]):
        utc = local - timedelta(minutes=offset)
        if offset_at_utc(zone, utc) == offset:
            candidates.append(utc)
    if not candidates:
        raise TimeZoneError(f"{day} {hhmm} does not exist in {zone} (clocks skip it)")
    return min(candidates)


def from_utc(zone, utc):
    """(YYYY-MM-DD, HH:MM) of naive-UTC ``utc`` in ``zone``."""
    local = utc + timedelta(minutes=offset_at_utc(zone, utc))
    return local.date().isoformat(), local.strftime("%H:%M")


def interval_utc(zone, day, start, end):
    """(start_utc, end_utc); an end at or before the start rolls to the next day."""
    begin = to_utc(zone, day, start)
    finish = to_utc(zone, day, end)
    if finish <= begin:
        next_day = (parse_date(day) + timedelta(days=1)).isoformat()
        finish = to_utc(zone, next_day, end)
    return begin, finish
