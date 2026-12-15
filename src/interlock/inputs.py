"""Reverify caller-supplied values and quotes before specialist tools consume them."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from interlock import docs, evidence, submittal, units
from interlock.paths import InputError, resolve_doc
from interlock.schema import (
    CURRENCIES,
    PARAMS,
    Cite,
    LeadTime,
    Link,
    PackageRecord,
    Requirement,
)


def load(doc: str | Path) -> tuple[str, list[str]]:
    """Resolve documents once and reject malformed page caches before tool code."""
    resolved = resolve_doc(doc)
    try:
        pages = docs.load(resolved)
    except FileNotFoundError:
        raise InputError("document not found") from None
    if not isinstance(pages, list) or not pages or not all(isinstance(p, str) for p in pages):
        raise InputError("document must contain a nonempty list of page strings")
    return resolved, pages


def verify_cite(cite: Cite, value: str | None = None, unit: str | None = None) -> Cite:
    """Recheck evidence at the service boundary; never trust a supplied flag."""
    doc, pages = load(cite.doc)
    check = evidence.check_cite(cite, pages, value, unit)
    if not check.ok:
        raise InputError(check.reason)
    return cite.model_copy(update={"doc": doc, "page": check.page, "verified": True})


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


# "not", "excluding" or "without" just before the amount (a currency token may sit between).
_NEGATED = re.compile(r"\b(?:not|never|excluding|except|without)\s+(?:(?:approximately|about|over|more than)\s+)?$",
                      re.IGNORECASE)
_PER_PERIOD = re.compile(r"\s*(?:(?:/|per\b|an?\b)\s*(?:calendar\s+)?(?:month|mo|year|yr|annum|week|wk|day|hour|hr|unit|"
                         r"piece|pc|item|each)s?\b|(?:each|ea|monthly|annually|yearly|weekly|daily|hourly)\b)",
                         re.IGNORECASE)


# A damages quote is a daily rate only in these words. A week, a month or a lump sum is not one.
_DAILY_RATE = re.compile(
    r"\bper\s+calendar\s+day\b"
    r"|\bper\s+working\s+day\b"
    r"|\bper\s+day\b"
    r"|/day\b"
    r"|\ba\s+day\b"
    r"|\beach\s+day\b"
    r"|\bdaily\b",
    re.IGNORECASE,
)


def daily_damages(quote: str) -> None:
    """Raise unless the quote states a daily damages rate, and nothing broader."""
    if _DAILY_RATE.search(docs.norm(quote)) is None:
        raise InputError("damages quote does not state a daily rate")


def price_cite(cite: Cite, value: float, currency: str, *, total: bool = False, daily: bool = False) -> Cite:
    """Verify the page and printed price; engineering unit conversion cannot parse currencies. A negated
    amount ("is not USD 100,000") never verifies; with total=True (a bid price), neither does a rate per
    period or per unit ("USD 100 per month"): turning it into a total would be our guess. With daily=True
    (liquidated damages), the quote must also state a daily rate."""
    checked = verify_cite(cite)
    currency = docs.norm(currency).upper()
    printed: set[str] = set()
    quote = docs.norm(cite.quote, lower=False)
    for amount in _PRICE_NUMBER.finditer(quote):
        before = _CURRENCY_BEFORE.search(quote, 0, amount.start())
        after = _CURRENCY_AFTER.match(quote, amount.end())
        if (before or after) and units.parse(amount[0])[0].extra.get("number") == value:
            if _NEGATED.search(quote, 0, before.start() if before else amount.start()):
                raise InputError("quote negates this amount")
            if total and _PER_PERIOD.match(quote, after.end() if after else amount.end()):
                raise InputError("quote prices per period or per unit, not a total; enter the total by hand")
            printed.update(_CURRENCY_SYMBOLS.get(token[1].upper(), token[1].upper())
                           for token in (before, after) if token)
    if printed:
        # A bare sign names a family ("$" is any dollar); a code or qualified sign names one currency.
        if not all(currency in _SIGN_FAMILIES.get(token, {token}) for token in printed):
            raise InputError("price currency does not match the quote")
    else:
        matches = [q for q in units.parse(cite.quote) if q.extra.get("number", q.value) == value]
        if not matches:
            raise InputError("quote does not contain the value")
        if not any(q.unit is None or q.unit.upper() == currency for q in matches):
            raise InputError("price currency does not match the quote")
    if daily:
        daily_damages(cite.quote)
    return checked


TIME_UNIT = {"weeks": r"weeks?|wks?\.?", "days": r"(?:calendar\s+)?days?"}


OTHER_TIME = r"(?:months?|mos?\.?|years?|yrs?\.?|hours?|hrs?\.?|(?:working|business)\s+days?)"


SPAN = r"(?<![\d.])(\d+(?:\.\d+)?)(?:\s*(?:-|to|through)\s*(\d+(?:\.\d+)?))?(?:\s*-\s*|\s*)"


def number_cite(cite: Cite, numbers: list[float], unit: str = "weeks") -> Cite:
    """Verify a cited lead time ("weeks") or review period ("days"): on its page, and printing every
    number it supports with that time unit attached ("30 to 38 weeks", "21 calendar days"). A number
    that is not a time (600 A), or a time in other units (12 months, 10 working days), does not verify:
    converting it would be our guess, so the value then counts as typed by the caller."""
    checked = verify_cite(cite)
    quote = docs.norm(cite.quote)
    tied = set()
    for match in re.finditer(SPAN + rf"(?:{TIME_UNIT[unit]})\b", quote):
        tied |= {float(n) for n in match.groups() if n is not None}
    # The supplied range must be the whole printed range: "14 to 30 weeks" is not 14-14.
    if tied and (min(numbers), max(numbers)) == (min(tied), max(tied)):
        return checked
    if tied and all(float(number) in tied for number in numbers):
        raise InputError(f"quote prints {min(tied):g} to {max(tied):g} {unit}; give the whole range")
    other = re.search(SPAN + rf"({OTHER_TIME})\b", quote)
    if other and any(float(n) == float(number) for n in other.groups()[:2] if n for number in numbers):
        raise InputError(f"quote gives this time in {other[3]}, not {unit}; enter it in {unit} by hand")
    raise InputError(f"quote does not print the value in {unit}")


# How a quote names a rate's direction: "EUR/USD 1.08" and "1 EUR = 1.08 USD" are EUR -> USD;
# "USD per EUR 1.08" is the same rate written the other way round.
_FX_PAIR = re.compile(r"\b([A-Z]{3})\s*/\s*([A-Z]{3})\b|\b1\s*([A-Z]{3})\s*=\s*[\d.,]+\s*([A-Z]{3})\b")
_FX_PER = re.compile(r"\b([A-Z]{3})\s+(?:PER|FOR EACH|FOR ONE)\s+(?:1\s+|ONE\s+)?([A-Z]{3})\b")


def fx_cite(cite: Cite, rate: float, from_ccy: str, to_ccy: str) -> Cite:
    """Verify the page, the printed rate, and that the quote states the rate as from_ccy -> to_ccy. A quote
    that names no direction, or both, does not verify: 1 / rate would be our guess."""
    checked = verify_cite(cite, str(rate))
    quote = docs.norm(cite.quote, lower=False).upper()
    named = {(m[1] or m[3], m[2] or m[4]) for m in _FX_PAIR.finditer(quote)}
    named |= {(m[2], m[1]) for m in _FX_PER.finditer(quote)}
    wanted = (docs.norm(from_ccy).upper(), docs.norm(to_ccy).upper())
    if wanted in named and wanted[::-1] not in named:
        return checked
    raise InputError(f"quote does not state the rate as {wanted[0]} to {wanted[1]}")


def date_cite(cite: Cite, when: date) -> Cite:
    """Verify the page and that the quote prints this date, in words or ISO. Numeric day/month forms
    (12/01/2026) are ambiguous and do not verify."""
    checked = verify_cite(cite)
    month, short = when.strftime("%B").lower(), when.strftime("%b").lower()
    day = rf"0?{when.day}(?:st|nd|rd|th)?"
    forms = (rf"(?<!\d){when.isoformat()}(?!\d)",
             rf"(?<![\d.]){day}\s+(?:{month}|{short}\.?),?\s+{when.year}(?!\d)",
             rf"\b(?:{month}|{short}\.?)\s+{day},?\s+{when.year}(?!\d)")
    if any(re.search(form, docs.norm(cite.quote)) for form in forms):
        return checked
    raise InputError(f"quote does not print the date {when.isoformat()}")


def quoted(entry: dict[str, Any], prefix: str, default_doc: str | None, numbers: list[float]) -> Cite | None:
    """A verified cite from manifest keys <prefix>_doc, _page and _quote, or None so the value counts
    as typed by the caller. The document defaults to the package's latest submittal."""
    doc = entry.get(f"{prefix}_doc") or default_doc
    if doc is None or f"{prefix}_page" not in entry or f"{prefix}_quote" not in entry:
        return None
    try:
        return number_cite(Cite(doc=doc, page=entry[f"{prefix}_page"], quote=entry[f"{prefix}_quote"]), numbers,
                            "days" if prefix == "review" else "weeks")
    except InputError:
        return None


def manifest_lead_time(entry: dict[str, Any], doc: str) -> LeadTime | None:
    """A bid's lead time from manifest keys; a quote that does not check out stays visible as unverified,
    so leveling blocks the bid instead of trusting it."""
    if entry.get("lead_time_weeks_min") is None:
        return None
    low, high = entry["lead_time_weeks_min"], entry["lead_time_weeks_max"]
    cite = Cite(doc=doc, page=entry["lead_time_page"], quote=entry["lead_time_quote"])
    try:
        cite = number_cite(cite, [low, high])
    except InputError:
        cite = cite.model_copy(update={"verified": False})
    return LeadTime(weeks_min=low, weeks_max=high, basis=entry.get("lead_time_basis", "unknown"), cite=cite)


def requirements(items: list[Requirement]) -> list[Requirement]:
    """Check source quotes before passing requirements to another tool."""
    result = []
    for raw in items:
        item = Requirement.model_validate(raw)
        cite = Cite(doc=item.doc, page=item.page, quote=item.quote)
        checked = verify_cite(cite, item.value if item.kind == "numeric" else None, item.unit)
        if item.value_max is not None:
            verify_cite(cite, item.value_max, item.unit)
        result.append(item.model_copy(update={"doc": checked.doc, "page": checked.page, "verified": True}))
    return result


def packages(items: list[PackageRecord]) -> list[PackageRecord]:
    """Recheck package evidence while leaving missing ratings for rule needs lists."""
    result = []
    for raw in items:
        item = PackageRecord.model_validate(raw).model_copy(deep=True)
        item.doc, pages = load(item.doc)
        for name, value in item.values.items():
            if value is not None:
                if resolve_doc(value.cite.doc) != item.doc:
                    raise InputError("package value cites a different document")
                if PARAMS[item.type].get(name) == "bool":
                    if value.unit != "bool":
                        raise InputError("boolean rating needs unit bool")
                    checked = submittal.rating_value(name, submittal.Candidate(
                        page=value.cite.page, quote=value.cite.quote), "bool", item.doc, pages)
                    if checked.value != value.value:
                        raise InputError("boolean rating does not match the quote")
                    item.values[name] = checked
                    continue
                unit = value.unit if units.canonical_unit(value.unit) else None
                value.cite = verify_cite(value.cite, str(value.value), unit)
        result.append(item)
    return result


def links(items: list[Link]) -> list[Link]:
    """Document links need evidence; caller links explicitly declare their source."""
    result = [Link.model_validate(item).model_copy(deep=True) for item in items]
    for item in result:
        if item.source == "document":
            if item.cite is None:
                raise InputError("document link needs a quote")
            item.cite = verify_cite(item.cite)
    return result


cite = verify_cite

