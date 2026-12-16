"""Currency amounts printed in a quote. No model client and no document IO."""
from __future__ import annotations

import re
import unicodedata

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
# "EUR 125.000" is 125 in one country and 125,000 in another, and the page rarely says which.
_DOT_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}\.\d{3}(?![\d.,]*\d)")
NOT_SURE_DOT = "has an amount such as 125.000, which may mean thousands: compare by hand"
NOT_WHOLE = "damages quote could not be verified as a whole line at every copy on its page: compare by hand"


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
    if _DOT_THOUSANDS.search(found["amount"]):
        raise InputError(f"damages quote {NOT_SURE_DOT}")
    number = units.parse(found["amount"])
    if not number or number[0].extra.get("number") != value:
        raise InputError(NOT_VALUE)
    unit = docs.norm(currency).upper()
    unit = _CURRENCY_SYMBOLS.get(unit, unit)
    if unit not in _currency_of(found["before"] or found["after"]):
        raise InputError(f"damages quote is not in {unit}")


def whole_clause(quote: str, page_text: str, what: str = "damages quote", value: float | None = None) -> None:
    """Raise unless the quote is a whole line of its page, and every copy of it on the page is.

    This stops a whole-token excerpt cut from a longer line ("... per day for up to 20 days").
    Copies are counted on the letters and digits alone ("expeditepremiumusd24000"), with every
    space, punctuation mark, currency sign, hyphen, line break and invisible filler dropped, so no
    join, glue, break or added sign ("USD $2,000") can hide one. Characters are folded (NFKC, any
    decimal digit to 0-9, currency signs dropped first), a non-ASCII letter on the page may stand for
    any letter and any other numeral (二, 〇) for any digit, so a copy written with lookalike letters,
    ligatures, or fullwidth, Arabic-Indic or CJK digits still counts; a quote that itself holds a
    non-ASCII letter or numeral is refused. Not covered: a lookalike
    that is not a letter or digit (× for x, | for l, the letter O for a zero, a footnote mark inside
    the copy, a letter standing for a digit or a numeral for a letter, a currency sign used as a
    letter). The amount's digits are also counted on the whole page, in any spelling or line wrap
    (_amount_count): they may appear only on the whole lines. Not read as digits, so left to the copy
    check: words, "10k", "1e4", a letter O for a zero, and an amount with a letter or a page number inside it.
    Refused, which is safe: the same digits in another number ("3000 kVA", "110,000", "USD 1,000.50"
    beside "USD 1,000"), a label and amount on separate table lines, the same label and amount in
    another currency sign, a translation of the line that repeats the amount, and any amount from above 0 to below 100.
    It does not read layout: PDF text order is not layout order, and text placed on the same printed
    row can come out as its own line. A condition, a cap, a tier or a period beside the quote is
    left to the person the plan names: the supplier confirms the price on the pick line, and a
    person confirms the damages clause on the comparison line (recovery.py)."""
    refused = (NOT_WHOLE if what == "damages quote"
               else f"{what} could not be verified as a whole line at every copy on its page: compare by hand")
    want = docs.norm(quote).rstrip(". ")
    whole = sum(docs.norm(line).rstrip(". ") == want for line in page_text.split("\n") if line.strip())
    skeleton = _skeleton(want)
    if not whole or not skeleton or _ANY in skeleton or _NUMERAL in skeleton:
        raise InputError(refused)
    copy = re.compile("".join(f"[{re.escape(ch)}{_ANY if ch.isalpha() else _NUMERAL}]" for ch in skeleton))
    if len(copy.findall(_skeleton(page_text))) != whole:
        raise InputError(refused)
    # The amount's digits, in any spelling or line wrap, may appear on the page only on the whole
    # lines: anywhere else, a person compares the two.
    # Below 100 the digits turn up in dates, ids and weeks on every page, so the count says nothing. A free offer (0) has only the copy check.
    if value is not None and 0 < value < 100:
        raise InputError(f"{what} is for less than 100, too short to check against the rest of its page: "
                         "compare by hand")
    if value and _amount_count(page_text, value) != whole * _amount_count(quote, value):
        raise InputError(refused)


def _amount_count(text: str, value: float) -> int:
    """How often the amount's whole digits occur in the text, whatever separates them.

    Only the digits are kept: spaces, line breaks, punctuation and currency signs between digits are
    dropped, and a letter ends a run. So "usd10,000", "Rs.10,000", "10.000,00", "10 000", "2,5-" / "00"
    and an amount wrapped over two lines all read as the same digits. A longer number that contains
    them ("110,000") counts too. Both only add refusals."""
    folded = unicodedata.normalize("NFKC", docs.norm(text, lower=False))
    digits = "".join(str(unicodedata.decimal(ch)) if ch.isdecimal() else
                     "|" if ch.isalpha() and ch not in _FILLERS and unicodedata.category(ch) != "Lm" else ""
                     for ch in folded)
    return len(re.findall(rf"(?={int(value)})", digits))


_ANY = "\x00"  # a non-ASCII letter on the page: it may stand for any letter
_NUMERAL = "\x01"  # a numeral that is not a decimal digit (二, 〇, Ⅻ): it may stand for any digit
# Letters by category that print as blanks or as punctuation (clicks, syllabics dot, Hangul dots, and U+A78F, which some PDFs give for a middle dot); modifier
# letters (Lm: ʼ ˈ ー) are dropped too. Dropping can only add copies, so it can only add refusals.
_FILLERS = frozenset("\u115f\u1160\u3164\uffa0\u01c0\u01c1\u01c2\u01c3\u1427\u318d\u119e\ua4f9\ua4fd\ua78b\ua78c\ua78f\u1428\u18df")


def _skeleton(text: str) -> str:
    """Letters and digits only, folded: nothing a join, a break, a sign or a lookalike letter can change."""
    out = []
    # Currency signs go before NFKC, which would turn some into letters (₨ into "Rs").
    signless = "".join(ch for ch in docs.norm(text) if unicodedata.category(ch) != "Sc")
    for ch in unicodedata.normalize("NFKC", signless).lower():
        if ch.isdecimal():
            out.append(str(unicodedata.decimal(ch)))
        elif ch.isnumeric():
            out.append(_NUMERAL)
        elif ch.isalnum() and ch not in _FILLERS and unicodedata.category(ch) != "Lm":
            out.append(ch if ch.isascii() else _ANY)
    return "".join(out)


# A premium is firm only in one of these plain one-payment forms, as the whole quote (an allow-list,
# like _PLAIN_DAILY). Anything else ("fortnightly", "a shipment", "subject to approval", "up to",
# "estimated", a second amount) is a comparison for a person.
# A bare $ or ¥ names a family of currencies, so the page would not say which one: refused, as for damages.
_PREMIUM_SIGNS = r"[£\u20a0-\u20cf]"
_PREMIUM_KIND = (r"(?:expedite|expedited|expediting|rush|substitution|substitute|air\s+freight|freight|"
                 r"resequencing|resequence|acceleration)")
_PREMIUM_ONCE = r"(?:fixed(?:[\s-]+price)?|flat|one-time|one\s+time|one-off|total|lump[\s-]+sum)"
# The label must say the amount is a premium: "Price: USD 2,000" may be a unit-price row.
_PREMIUM_LABEL = (rf"(?:{_PREMIUM_ONCE}\s+)?(?:{_PREMIUM_KIND}\s+)?(?:premium|surcharge)"
                  rf"|(?:{_PREMIUM_ONCE}\s+)?{_PREMIUM_KIND}\s+(?:fee|charge|cost)"
                  rf"|{_PREMIUM_ONCE}\s+(?:fee|charge)|lump[\s-]+sum")
_PREMIUM_AMOUNT = (rf"(?:(?:(?<!\w)(?:{_LETTER_CURRENCIES})|{_PREMIUM_SIGNS})\s*{units.NUMBER}"
                   rf"|{units.NUMBER}\s*(?:{_LETTER_CURRENCIES})(?!\w))")
_PREMIUM_PAID_ONCE = (r"(?:one-time|one\s+time|one-off)(?:\s+(?:payment|fee|charge))?|fixed(?:[\s-]+price)?|"
                      r"flat(?:\s+fee)?|single\s+payment|total|all-in|payable\s+once|lump[\s-]+sum")
_PREMIUM_TAIL = rf"{_PREMIUM_PAID_ONCE}|in\s+total|\((?:{_PREMIUM_PAID_ONCE}|once)\)|for\s+the\s+(?:whole|entire)\s+order"
_ONE_PAYMENT = re.compile(
    # Always labelled: "USD 9,200 total" alone may be a unit-price row, like "Total: USD 9,200".
    rf"(?:{_PREMIUM_LABEL})(?:\s+of)?\s*:?\s*{_PREMIUM_AMOUNT}(?:,?\s*(?:{_PREMIUM_TAIL}))?\s*\.?",
    re.IGNORECASE,
)
NOT_ONE_PAYMENT = ("premium quote is not one plain payment (\"Expedite premium: USD 24,000\" and nothing else): "
                   "compare by hand")


def one_payment(quote: str) -> None:
    """Raise unless the whole premium quote is one plain payment."""
    text = docs.norm(quote, lower=False).strip()
    if _ONE_PAYMENT.fullmatch(text) is None:
        raise InputError(NOT_ONE_PAYMENT)
    if _DOT_THOUSANDS.search(text):
        raise InputError(f"premium quote {NOT_SURE_DOT}")


def currency_code(token: str) -> str:
    """A unit as a currency code: a qualified sign such as US$ is read as USD."""
    code = docs.norm(token).upper()
    return _CURRENCY_SYMBOLS.get(code, code)
