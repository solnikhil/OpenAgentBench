"""Typed answer contracts for the ``completion_answer`` rule.

A rule with ``answer_type`` parses the submitted ``answer`` string as exactly
one value of that type and compares values, not characters. Rules without
``answer_type`` keep their original (legacy) comparison so frozen task
versions grade exactly as before; see ``legacy_answer_matches``.

Accepted submissions ("constrained prose"):

* the value alone, or the value with incidental words around it
  ("The answer is 657.", "Total: USD 657");
* number formatting that cannot change the value: a ``$``/``USD``/``US$``
  marker or the word "dollars" when ``unit`` is ``usd``, comma thousands
  separators in valid three-digit groups, and trailing zero decimals;
* for dates, ISO ``YYYY-MM-DD`` or an unambiguous month-name date
  ("April 21, 2027", "21 April 2027"), optionally with a weekday.

Rejected submissions:

* more than one candidate value, or any other token containing a digit
  (the answer must name one value; "657 or 658" is not an answer);
* a token that looks numeric but is not a well-formed number ("65-7",
  "116,61755", "6.5.7");
* a different value ("6.57" is not 657; "559.501" is not 559.50);
* negation or hedging words ("not", "approximately", ...), because the
  grader does not interpret prose;
* a currency other than the rule's unit.

No expected value, option list or tolerance is ever shown to the model; the
request text states the format (see harness/generation/answer_contracts.py).
"""
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

ANSWER_TYPES = ("integer", "decimal", "date", "integer_list", "identifier", "label")
UNITS = ("usd",)
ANSWER_RULE_KEYS = frozenset({"answer_type", "unit", "places", "options", "length"})

# Words that make a single extracted value unreliable without interpreting prose.
HEDGES = frozenset({"not", "no", "never", "isn't", "isnt", "wasn't", "wasnt", "neither", "nor",
                    "approximately", "approx", "about", "around", "roughly", "maybe", "perhaps",
                    "possibly", "unsure", "either", "between", "~"})
USD_MARKERS = frozenset({"usd", "$", "us$", "dollar", "dollars"})
FOREIGN_CURRENCY = frozenset({"inr", "rs", "rs.", "₹", "eur", "€", "gbp", "£", "jpy", "¥", "cad", "aud",
                              "rupees", "rupee", "euros", "euro", "pounds"})
MONTHS = {name: i + 1 for i, name in enumerate((
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december"))}
MONTHS.update({name[:3]: number for name, number in list(MONTHS.items())})
MONTHS["sept"] = 9
WEEKDAYS = frozenset({"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
                      "mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri", "sat", "sun"})

_STRIP = "\"'`“”‘’()[]{}<>.,;:!?*_"
_NUMBER = re.compile(r"(?i)^(?P<cur>us\$|\$|usd)?(?P<sign>-)?(?P<int>[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
                     r"(?:\.(?P<frac>[0-9]+))?(?P<suffix>usd)?$")
_ISO = re.compile(r"(?<![0-9-])([0-9]{4})-([0-9]{2})-([0-9]{2})(?![0-9-])")
_MONTH_WORDS = "|".join(sorted(MONTHS, key=len, reverse=True))
_DMY = re.compile(rf"(?i)(?<![0-9A-Za-z])([0-9]{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_WORDS})\.?,?\s+([0-9]{{4}})(?![0-9])")
_MDY = re.compile(rf"(?i)(?<![0-9A-Za-z])({_MONTH_WORDS})\.?\s+([0-9]{{1,2}})(?:st|nd|rd|th)?,?\s+([0-9]{{4}})(?![0-9])")


class AnswerDefinitionError(ValueError):
    """A typed completion_answer rule is malformed (a task bug, never a model error)."""


def normalize_text(value):
    """Legacy normalization, identical to rules.normalize_text: NFKC, casefold, keep letters, digits, marks."""
    folded = unicodedata.normalize("NFKC", str(value)).casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch)[0] in "LNM")


def legacy_answer_matches(rule, answer):
    """The comparison used by rules without ``answer_type`` (frozen task versions)."""
    if rule.get("answer_format") in ("integer-inr", "integer-usd"):
        currency = r"(?:USD|\$)" if rule["answer_format"] == "integer-usd" else r"(?:INR|₹)"
        match = re.fullmatch(r"\s*(?:" + currency + r"\s*)?([0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+)\s*", answer,
                             re.IGNORECASE)
        return bool(match) and (match[1].replace(",", "").lstrip("0") or "0") in {
            v.lstrip("0") or "0" for v in rule["equals"]}
    return normalize_text(answer) in {normalize_text(v) for v in rule["equals"]}


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #

def validate_answer_rule(rule, where):
    """Raise AnswerDefinitionError unless the typed rule is well formed."""
    kind = rule.get("answer_type")
    if kind not in ANSWER_TYPES:
        raise AnswerDefinitionError(f"{where}: answer_type must be one of {list(ANSWER_TYPES)}")
    if "answer_format" in rule:
        raise AnswerDefinitionError(f"{where}: answer_type replaces answer_format; use one, not both")
    allowed = {"integer": {"unit"}, "decimal": {"unit", "places"}, "date": set(),
               "integer_list": {"unit", "length"}, "identifier": set(), "label": {"options"}}[kind]
    extra = (set(rule) & ANSWER_RULE_KEYS) - {"answer_type"} - allowed
    if extra:
        raise AnswerDefinitionError(f"{where}: {sorted(extra)} not allowed for answer_type {kind}")
    if "unit" in rule and rule["unit"] not in UNITS:
        raise AnswerDefinitionError(f"{where}: unit must be one of {list(UNITS)}")
    if kind == "decimal":
        places = rule.get("places")
        if isinstance(places, bool) or not isinstance(places, int) or not 1 <= places <= 6:
            raise AnswerDefinitionError(f"{where}: decimal answers need integer places in 1..6")
    if kind == "integer_list":
        length = rule.get("length")
        if isinstance(length, bool) or not isinstance(length, int) or length < 2:
            raise AnswerDefinitionError(f"{where}: integer_list answers need an integer length >= 2")
    if kind == "label":
        options = rule.get("options")
        if not isinstance(options, list) or len(options) < 1 or not all(
                isinstance(o, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", o) for o in options):
            raise AnswerDefinitionError(f"{where}: label answers need options, a list of single words")
        if len({o.casefold() for o in options}) != len(options):
            raise AnswerDefinitionError(f"{where}: label options must be distinct ignoring case")
    for value in rule["equals"]:
        if parse_expected(rule, value) is None:
            raise AnswerDefinitionError(f"{where}: expected value {value!r} is not canonical {kind}")
    if kind == "label" and not {v.casefold() for v in rule["equals"]} <= {o.casefold() for o in rule["options"]}:
        raise AnswerDefinitionError(f"{where}: every expected label must be one of the options")


def parse_expected(rule, value):
    """Parse a canonical expected value (stricter than a submission); None if not canonical."""
    kind = rule["answer_type"]
    if kind == "integer":
        return int(value) if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", value) else None
    if kind == "decimal":
        places = rule["places"]
        return Decimal(value) if re.fullmatch(rf"-?(?:0|[1-9][0-9]*)\.[0-9]{{{places}}}", value) else None
    if kind == "date":
        return _iso_date(value) if _ISO.fullmatch(value) else None
    if kind == "integer_list":
        parts = value.split(",")
        if len(parts) != rule["length"] or not all(re.fullmatch(r"-?(?:0|[1-9][0-9]*)", p) for p in parts):
            return None
        return tuple(int(p) for p in parts)
    if kind == "identifier":
        return value.casefold() if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*[A-Za-z0-9]|[A-Za-z0-9]", value) \
            and any(ch.isdigit() for ch in value) else None
    if kind == "label":
        return value.casefold() if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", value) else None
    return None


def _iso_date(text):
    match = _ISO.fullmatch(text) if isinstance(text, str) else None
    if not match:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# Parsing a submission
# --------------------------------------------------------------------------- #

def _tokens(answer):
    text = unicodedata.normalize("NFKC", answer)
    out = []
    for raw in text.split():
        token = raw.strip(_STRIP)
        # "$ 657" and "USD657": keep currency markers attached or separate, both work.
        if token:
            out.append(token)
    return out


def _has_hedge(tokens):
    return any(t.casefold() in HEDGES for t in tokens)


def _currency_ok(tokens, unit):
    words = {t.casefold() for t in tokens}
    marker_tokens = {t.casefold() for t in tokens if t.startswith(("$", "₹", "€", "£", "¥"))}
    if words & FOREIGN_CURRENCY or any(t[0] in "₹€£¥" for t in marker_tokens):
        return False
    if unit is None and (words & USD_MARKERS or marker_tokens):
        return False  # a unitless value (a count) carrying money is a different answer
    return True


def _number(token, unit):
    """Decimal value of a well-formed numeric token, or None."""
    match = _NUMBER.fullmatch(token)
    if not match:
        return None
    if (match["cur"] or match["suffix"]) and unit != "usd":
        return None
    try:
        value = Decimal(match["int"].replace(",", "") + ("." + match["frac"] if match["frac"] else ""))
    except InvalidOperation:
        return None
    return -value if match["sign"] else value


def _numeric_candidates(tokens, unit, split_commas=False):
    """Values of digit-bearing tokens; None when any digit-bearing token is malformed."""
    values = []
    for token in tokens:
        if not any(ch.isdigit() for ch in token):
            continue
        value = _number(token, unit)
        if value is None and split_commas and "," in token:
            parts = [p for p in token.split(",")]
            if all(re.fullmatch(r"(?i)(?:us\$|\$|usd)?-?[0-9]+(?:\.[0-9]+)?", p) for p in parts):
                parsed = [_number(p, unit) for p in parts]
                if all(p is not None for p in parsed):
                    values.extend(parsed)
                    continue
        if value is None:
            return None
        values.append(value)
    return values


def _dates(answer):
    """(dates found, text with every date removed); None when a date is invalid."""
    found = []
    text = unicodedata.normalize("NFKC", answer)

    def take(match, y, m, d):
        try:
            found.append(date(int(y), m, int(d)))
        except ValueError:
            found.append(None)
        return " "
    text = _ISO.sub(lambda m: take(m, m[1], int(m[2]), m[3]), text)
    text = _DMY.sub(lambda m: take(m, m[3], MONTHS[m[2].casefold().rstrip(".")], m[1]), text)
    text = _MDY.sub(lambda m: take(m, m[3], MONTHS[m[1].casefold().rstrip(".")], m[2]), text)
    return found, text


def parse_submission(rule, answer):
    """The single typed value of ``answer`` under ``rule``; None if absent, malformed or ambiguous."""
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 2000:
        return None
    kind, unit = rule["answer_type"], rule.get("unit")
    if kind == "date":
        found, rest = _dates(answer)
        tokens = _tokens(rest)
        if len(found) != 1 or found[0] is None or _has_hedge(tokens):
            return None
        if any(ch.isdigit() for ch in rest):
            return None  # another number besides the date
        if any(t.casefold() not in WEEKDAYS and t.casefold() in MONTHS for t in tokens):
            return None  # a second, incomplete date
        return found[0]
    tokens = _tokens(answer)
    if _has_hedge(tokens):
        return None
    if kind == "label":
        options = {o.casefold() for o in rule["options"]}
        words = [w.casefold() for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]*", unicodedata.normalize("NFKC", answer))]
        named = {w for w in words if w in options}
        if any(ch.isdigit() for ch in answer) or len(named) != 1:
            return None
        return named.pop()
    if kind == "identifier":
        candidates = [t for t in tokens if any(ch.isdigit() for ch in t)]
        if len(candidates) != 1 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", candidates[0]):
            return None
        return candidates[0].casefold()
    if not _currency_ok(tokens, unit):
        return None
    if kind in ("integer", "decimal"):
        values = _numeric_candidates(tokens, unit)
        if not values or len(set(values)) != 1:
            return None  # none, malformed, or several different values
        value = values[0]
        if kind == "integer":
            return int(value) if value == value.to_integral_value() else None
        return value
    if kind == "integer_list":
        values = _numeric_candidates(tokens, unit, split_commas=True)
        if not values or len(values) != rule["length"]:
            return None
        if any(v != v.to_integral_value() for v in values):
            return None
        return tuple(int(v) for v in values)
    return None


def typed_answer_matches(rule, answer):
    """True when ``answer`` parses to exactly one value equal to an expected value."""
    value = parse_submission(rule, answer)
    if value is None:
        return False
    return any(value == parse_expected(rule, expected) for expected in rule["equals"])


def text_mentions_date(text, expected_iso):
    """True when free text states ``expected_iso`` (YYYY-MM-DD) as ISO or as an
    unambiguous month-name date ("May 20, 2027", "20 May 2027"), the same
    renderings a typed ``date`` answer accepts. Other dates in the text are
    allowed (a message may also name a time or another day); all-numeric
    slash dates are not accepted because 05/06/2027 is ambiguous."""
    expected = _iso_date(expected_iso)
    if expected is None or not isinstance(text, str):
        return False
    found, _ = _dates(text)
    return expected in found


def answer_matches(rule, answer):
    if not isinstance(answer, str):
        return False
    if "answer_type" in rule:
        return typed_answer_matches(rule, answer)
    return legacy_answer_matches(rule, answer)
