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
    Copies are counted from any token start, with and without hyphen joins, so a copy glued to the
    word above ("Option B-" + newline), broken inside a word ("dam-" + newline + "ages") or glued to
    the word after ("10,000per week") still counts.
    It does not read layout: PDF text order is not layout order, and text placed on the same printed
    row can come out as its own line. A condition, a cap, a tier or a period beside the quote is
    left to the person the plan names: the supplier confirms the price on the pick line, and a
    person confirms the damages clause on the comparison line (recovery.py)."""
    refused = NOT_WHOLE if what == "damages quote" else f"{what} is not a whole line of its page: compare by hand"
    want = docs.norm(quote).rstrip(". ")
    lines = [line for line in page_text.split("\n") if line.strip()]
    whole = sum(docs.norm(line).rstrip(". ") == want for line in lines)
    # A line ending in a hyphen keeps it, with a "|" after, so docs.norm cannot join it to the next line.
    kept = [line + " |" if docs.norm(line, lower=False).rstrip().endswith("-") else line for line in lines]
    prefix = re.compile(r"(?<![\w.,])" + r"\s+".join(re.escape(token) for token in want.split()))
    # Count twice: with no joins (a copy glued to the word above) and with docs.norm's joins (a copy
    # broken inside a word, "dam-" + newline + "ages"). Both must find only the whole lines.
    unjoined = len(prefix.findall(docs.norm("\n".join(kept))))
    joined = len(prefix.findall(docs.norm(page_text)))
    if not whole or unjoined != whole or joined != whole:
        raise InputError(refused)


# A premium is firm only in one of these plain one-payment forms, as the whole quote (an allow-list,
# like _PLAIN_DAILY). Anything else ("fortnightly", "a shipment", "subject to approval", "up to",
# "estimated", a second amount) is a comparison for a person.
# A bare $ or ¥ names a family of currencies, so the page would not say which one: refused, as for damages.
_PREMIUM_SIGNS = r"[£\u20a0-\u20cf]"
_PREMIUM_KIND = (r"(?:expedite|expedited|expediting|substitution|substitute|air\s+freight|freight|"
                 r"resequencing|resequence|acceleration)")
_PREMIUM_ONCE = r"(?:fixed|one-time|one\s+time|one-off|total|lump[\s-]+sum)"
# The label must say the amount is a premium: "Price: USD 2,000" may be a unit-price row.
_PREMIUM_LABEL = (rf"(?:{_PREMIUM_ONCE}\s+)?(?:{_PREMIUM_KIND}\s+)?(?:premium|surcharge)"
                  rf"|(?:{_PREMIUM_ONCE}\s+)?{_PREMIUM_KIND}\s+(?:fee|charge|cost)"
                  rf"|{_PREMIUM_ONCE}\s+(?:fee|charge)|lump[\s-]+sum")
_PREMIUM_AMOUNT = (rf"(?:(?:(?<!\w)(?:{_LETTER_CURRENCIES})|{_PREMIUM_SIGNS})\s*{units.NUMBER}"
                   rf"|{units.NUMBER}\s*(?:{_LETTER_CURRENCIES})(?!\w))")
_PREMIUM_TAIL = (r"lump[\s-]+sum|in\s+total|total|one-time|one\s+time|one-off|fixed|flat|payable\s+once|"
                 r"\((?:one-time|one\s+time|one-off|fixed|flat|total|single\s+payment|lump[\s-]+sum)\)|"
                 r"for\s+the\s+whole\s+order")
_ONE_PAYMENT = re.compile(
    # Always labelled: "USD 9,200 total" alone may be a unit-price row, like "Total: USD 9,200".
    rf"(?:{_PREMIUM_LABEL})(?:\s+of)?\s*:?\s*{_PREMIUM_AMOUNT}(?:,?\s*(?:{_PREMIUM_TAIL}))?\s*\.?",
    re.IGNORECASE,
)
NOT_ONE_PAYMENT = ("premium quote is not one plain payment (\"Expedite premium: USD 24,000\" and nothing else): "
                   "compare by hand")


def one_payment(quote: str) -> None:
    """Raise unless the whole premium quote is one plain payment."""
    if _ONE_PAYMENT.fullmatch(docs.norm(quote, lower=False).strip()) is None:
        raise InputError(NOT_ONE_PAYMENT)


def currency_code(token: str) -> str:
    """A unit as a currency code: a qualified sign such as US$ is read as USD."""
    code = docs.norm(token).upper()
    return _CURRENCY_SYMBOLS.get(code, code)
