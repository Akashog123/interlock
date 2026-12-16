"""Currency amounts printed in a quote. No model client and no document IO."""
from __future__ import annotations

import re

from interlock import docs, units
from interlock.paths import InputError
from interlock.schema import CURRENCIES

_CURRENCY_SYMBOLS = {"€": "EUR", "£": "GBP", "₹": "INR", "US$": "USD", "CA$": "CAD", "AU$": "AUD",
                     "NZ$": "NZD", "HK$": "HKD", "SG$": "SGD", "MX$": "MXN", "CN¥": "CNY", "JP¥": "JPY"}
_LETTER_CURRENCIES = "|".join(re.escape(token) for token in sorted(
    CURRENCIES | {symbol for symbol in _CURRENCY_SYMBOLS if symbol[0].isascii() and symbol[0].isalpha()}))
_PRICE_SIGNS = r"[$¢£¤¥\u20a0-\u20cf]"
_SIGN_FAMILIES = {"$": {"USD", "CAD", "AUD", "NZD", "HKD", "SGD", "MXN"}, "¢": {"USD", "CAD", "AUD", "NZD"},
                  "¥": {"JPY", "CNY"}}
_CURRENCY_BEFORE = re.compile(rf"((?<!\w)(?:{_LETTER_CURRENCIES})|{_PRICE_SIGNS})\s*$", re.IGNORECASE)
_CURRENCY_AFTER = re.compile(rf"\s*({_LETTER_CURRENCIES}|{_PRICE_SIGNS})(?!\w|\s+\d)", re.IGNORECASE)
_PRICE_NUMBER = re.compile(rf"(?<![\d.,])[+-]?{units.NUMBER}(?!\d|[.,]\d)")

# A damages clause is compared only in this one plain form, as the whole quote: a "Liquidated
# damages" lead-in (the quote has to say what the amount is), one currency-marked amount, a daily
# phrase, an optional "of late delivery". Anything else (a day limit, a tier, a cap, "plus costs",
# a waiver, a multiplier, another period, a second amount, a negation) is a comparison for a person.
# No cent sign, no generic sign, and no bare "$" or "¥" (each names a family of currencies): the quote
# itself has to name the currency, by code (USD) or a qualified sign (US$, CA$), or as £ or €.
_DAMAGES_SIGNS = r"[£\u20a0-\u20cf]"
_PLAIN_DAILY = re.compile(
    r"liquidated\s+damages(?:\s+(?:shall\s+be|will\s+be|are|of|at))?\s*:?\s*"
    rf"(?P<before>(?<!\w)(?:{_LETTER_CURRENCIES})|{_DAMAGES_SIGNS})?\s*"
    rf"(?P<amount>{units.NUMBER})"
    rf"(?:\s*(?P<after>(?:{_LETTER_CURRENCIES})(?!\w)|{_DAMAGES_SIGNS}))?\s*"
    r"(?:per\s+(?:calendar\s+)?day|/\s*day|a\s+day|each\s+day|for\s+each\s+(?:calendar\s+)?day)"
    r"(?:\s+of\s+(?:late\s+delivery|late\s+completion|delay(?:\s+in\s+delivery)?))?"
    r"\s*\.?",
    re.IGNORECASE,
)
NOT_PLAIN = ("damages quote is not one plain daily rate (\"Liquidated damages: <amount> per day\" and nothing else): "
             "compare by hand")
NOT_VALUE = "damages quote states a different daily amount"
NOT_WHOLE = "damages quote is not a whole line of its page: compare by hand"


def _currency_of(token: str) -> set[str]:
    code = _CURRENCY_SYMBOLS.get(token.upper(), token.upper())
    return _SIGN_FAMILIES.get(code, {code})


def daily_damages(quote: str, value: float, currency: str) -> None:
    """Raise unless the whole quote is one plain daily rate of this amount in this currency.

    An allow-list, not a list of banned words: a clause in any other form is refused."""
    text = docs.norm(quote, lower=False).strip()
    found = _PLAIN_DAILY.fullmatch(text)
    if found is None or bool(found["before"]) == bool(found["after"]):
        raise InputError(NOT_PLAIN)
    number = units.parse(found["amount"])
    if not number or number[0].extra.get("number") != value:
        raise InputError(NOT_VALUE)
    unit = docs.norm(currency).upper()
    unit = _CURRENCY_SYMBOLS.get(unit, unit)
    if unit not in _currency_of(found["before"] or found["after"]):
        raise InputError(f"damages quote is not in {unit}")


def whole_clause(quote: str, page_text: str, what: str = "damages quote") -> None:
    """Raise unless the quote is a whole line of its page, and every copy of it on the page is.

    This stops a whole-token excerpt cut from a longer line ("... per day for up to 20 days").
    It does not read neighbouring lines: PDF text order is not layout order, so a condition, a
    cap or a tier on another line or in another clause is left to the person the comparison line
    names (recovery.py)."""
    refused = NOT_WHOLE if what == "damages quote" else f"{what} is not a whole line of its page: compare by hand"
    want = docs.norm(quote).rstrip(". ")
    lines = [line for line in page_text.split("\n") if line.strip()]
    whole = sum(docs.norm(line).rstrip(". ") == want for line in lines)
    # Every copy on the page, found across line breaks and hyphen breaks, must be one of the whole lines;
    # and with the whole lines taken out, no copy may remain (a hyphen join can hide a whole line).
    rest = "\n".join(line for line in lines if docs.norm(line).rstrip(". ") != want)
    if not whole or len(docs.quote_spans(want, page_text)) != whole or docs.on_page(want, rest):
        raise InputError(refused)


# A premium is one payment. Any rate or period word in its line ("per week", "every week",
# "Weekly expedite premium", "per unit", "/day") makes it a comparison for a person.
_RATE_WORDS = re.compile(
    r"/|\b(?:per|each|every|weekly|monthly|daily|hourly|yearly|annually|annual|annum|week|weeks|wk|wks|"
    r"month|months|day|days|hour|hours|hr|hrs|year|years|unit|units|piece|pieces|item|items)\b",
    re.IGNORECASE,
)
NOT_ONE_PAYMENT = "premium quote names a rate or a period, not one payment: compare by hand"


def one_payment(quote: str) -> None:
    """Raise when the premium quote names a rate or a period anywhere in it."""
    if _RATE_WORDS.search(docs.norm(quote, lower=False)):
        raise InputError(NOT_ONE_PAYMENT)


def currency_code(token: str) -> str:
    """A unit as a currency code: a qualified sign such as US$ is read as USD."""
    code = docs.norm(token).upper()
    return _CURRENCY_SYMBOLS.get(code, code)
