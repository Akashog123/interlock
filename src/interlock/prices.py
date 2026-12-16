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

# A damages clause is compared only in this one plain form, as the whole quote: an optional
# "Liquidated damages:" lead-in, one currency-marked amount, a daily phrase, an optional
# "of late delivery". Anything else (a day limit, a tier, a cap, "plus costs", a waiver, a
# multiplier, another period, a second amount, a negation) is a comparison for a person.
_PLAIN_DAILY = re.compile(
    rf"(?:(?:liquidated\s+)?damages(?:\s+(?:shall\s+be|will\s+be|are|of|at))?\s*:?\s*)?"
    rf"(?P<before>(?<!\w)(?:{_LETTER_CURRENCIES})|{_PRICE_SIGNS})?\s*"
    rf"(?P<amount>{units.NUMBER})"
    rf"(?:\s*(?P<after>(?:{_LETTER_CURRENCIES})(?!\w)|{_PRICE_SIGNS}))?\s*"
    r"(?:per\s+(?:calendar\s+)?day|/\s*day|a\s+day|each\s+day|for\s+each\s+(?:calendar\s+)?day)"
    r"(?:\s+of\s+(?:late\s+delivery|late\s+completion|delay(?:\s+in\s+delivery)?))?"
    r"\s*\.?",
    re.IGNORECASE,
)
NOT_PLAIN = "damages quote is not one plain daily rate (an amount per day and nothing else): compare by hand"
NOT_WHOLE = "damages quote is not the whole clause on its page: compare by hand"
# The line above the clause must close a sentence or be a heading; anything else may carry a
# condition into it ("Unless waived in writing," / "Payable only where the Buyer elects").
_CLOSED = re.compile(r"[.:]\s*$")
_HEADING = re.compile(r"^\s*(?:article|clause|section|schedule|annex|part|\d+(?:\.\d+)*[.)]?\s)", re.IGNORECASE)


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
        raise InputError(NOT_PLAIN)
    if docs.norm(currency).upper() not in _currency_of(found["before"] or found["after"]):
        raise InputError(f"damages quote is not in {docs.norm(currency).upper()}")


def whole_clause(quote: str, page_text: str) -> None:
    """Raise unless the quote is a whole line of its page and the clause does not run on.

    A cite may be a whole-token excerpt of a longer line ("... per day for up to 20 days"), so
    the line is compared, and a clause carried over from or into a neighbouring line is refused.
    A cap or condition in a separate sentence or article is not read here."""
    want = docs.norm(quote).rstrip(". ")
    lines = [line for line in page_text.split("\n") if line.strip()]
    for i, line in enumerate(lines):
        if docs.norm(line).rstrip(". ") != want:
            continue
        before = lines[i - 1] if i else ""
        after = lines[i + 1].strip() if i + 1 < len(lines) else ""
        ends = line.rstrip().endswith(".")
        if before and not (_CLOSED.search(before) or _HEADING.match(before)):
            continue
        if after and not ends and not (after[0].isupper() or after[0].isdigit()):
            continue
        return
    raise InputError(NOT_WHOLE)
