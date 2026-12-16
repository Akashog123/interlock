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

# Another period, a cap or a limit. "day" alone is not here: a daily rate has to say it.
_DAMAGES_OTHER = re.compile(
    r"\b(?:weekly|weeks|week|wks|wk|monthly|months|month|yearly|years|year|annually|annual|annum|"
    r"hourly|hours|hour|lump|capped|caps|cap|ceiling|maximum|max|limited|limits|limit|"
    r"exceeding|exceeds|exceed|interest|percent)\b"
    r"|\b(?:working|business)\s+days?\b"
    r"|%",
    re.IGNORECASE,
)
# The amount, then an optional trailing currency token, then one of these phrases.
_DAILY_FOLLOW = re.compile(
    r"\s*(?:per\s+calendar\s+day|for\s+each\s+calendar\s+day|for\s+each\s+day|per\s+day|"
    r"each\s+day|a\s+day|/day)\b",
    re.IGNORECASE,
)
# Or one of these phrases, then an optional leading currency token, then the amount.
_DAILY_PRECEDE = re.compile(
    r"\b(?:daily\s+rate\s+of|daily\s+sum\s+of|daily\s+amount\s+of|daily\s+charge\s+of|"
    r"per-day\s+rate\s+of)\s*$",
    re.IGNORECASE,
)


def _currency_amounts(quote: str) -> list[re.Match[str]]:
    """Currency-marked amounts, using the same before/after tokens as price_cite."""
    found = []
    for amount in _PRICE_NUMBER.finditer(quote):
        before = _CURRENCY_BEFORE.search(quote, 0, amount.start())
        after = _CURRENCY_AFTER.match(quote, amount.end())
        if before or after:
            found.append(amount)
    return found


def _bound_daily(quote: str, amount: re.Match[str]) -> bool:
    """The amount sits directly against a daily phrase, with at most one currency token between."""
    after = _CURRENCY_AFTER.match(quote, amount.end())
    if _DAILY_FOLLOW.match(quote, after.end() if after else amount.end()):
        return True
    before = _CURRENCY_BEFORE.search(quote, 0, amount.start())
    head = quote[:before.start() if before else amount.start()]
    return _DAILY_PRECEDE.search(head) is not None


def daily_damages(quote: str, value: float) -> None:
    """Raise unless the quote states this amount as its one daily rate.

    Checked on docs.norm(quote, lower=False). Another period, a cap, a limit, or a second
    amount is a comparison for a person."""
    text = docs.norm(quote, lower=False)
    if _DAMAGES_OTHER.search(text):
        raise InputError("damages quote names another period, a cap or a limit: compare by hand")
    amounts = _currency_amounts(text)
    if len(amounts) > 1:
        raise InputError("damages quote prints more than one amount: compare by hand")
    if (len(amounts) == 1 and _bound_daily(text, amounts[0])
            and units.parse(amounts[0][0])[0].extra.get("number") == value):
        return
    raise InputError("damages quote does not state this amount as a daily rate")
