"""Verify page quotes and their numeric evidence before a value can be used."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from interlock import docs, units
from interlock.schema import Cite


@dataclass
class CiteCheck:
    ok: bool
    page: int | None
    reason: str
    needs_human: bool = False
    page_corrected: bool = False


def _numbers(q: units.Quantity) -> list[float]:
    """Only explicitly printed numbers count; a range does not prove its interior."""
    return [v for v in (q.value, q.low, q.high,
                        q.extra.get("line_neutral_v"), *q.extra.get("hz_set", []))
            if v is not None]


def _unit_printed(unit: str, text: str) -> bool:
    """True when this exact unit (any spelling of it) is printed in the text, e.g. a column header."""
    for token in re.findall(r"[A-Za-z°%]+(?:/[A-Za-z]+)?\.?", text):
        bare = token.rstrip(".")
        if bare.lower() == "in" and not token.endswith("."):
            continue  # the preposition, not inches
        factor = units.convert(1, bare, unit)
        if factor is not None and math.isclose(factor, 1, rel_tol=1e-9):
            return True
    return False


def _contains(quote: str, value: str, unit: str | None, page_text: str | None = None) -> bool:
    """Compare complete numeric tokens, with compatible units when supplied. A bare number in the
    quote (a table cell) takes the claimed unit only if that unit is printed on the page."""
    wanted = units.parse(value)
    if len(wanted) != 1:
        return False
    target = wanted[0]
    target_unit = target.unit or unit
    numbers = _numbers(target)
    if not numbers and "number" in target.extra:
        numbers = [target.extra["number"]]
    if len(numbers) != 1 or target.reason not in (None, "unit is missing"):
        return False
    if target.unit and unit and units.convert(1, target.unit, unit) is None:
        return False
    expected = numbers[0]
    if target.unit is None and target_unit:
        canonical = units.to_canonical(expected, target_unit)
        if canonical is None:
            return False
        expected = canonical[0]
    if target_unit and units.canonical_unit(target_unit) is None:
        return False
    quantities = units.parse(quote)
    if target_unit is None:
        if any(q.reason and not _numbers(q) and q.reason != "unit is missing"
               for q in quantities):
            return False
        tokens = re.findall(r"(?<![\w.,])[+-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?!\d|[.,]\d)", docs.norm(quote))
        return any(math.isclose(units.parse_value(token).extra["number"], expected,
                                rel_tol=1e-6, abs_tol=0) for token in tokens)
    conflicting = any(q.unit and units.convert(1, q.unit, target_unit) is None
                      for q in quantities)
    for q in quantities:
        if q.unit is None and q.reason == "unit is missing":
            # A bare value is usable only when no other printed unit conflicts.
            if conflicting or not _unit_printed(target_unit, page_text if page_text is not None else quote):
                continue
            actual = units.to_canonical(q.extra["number"], target_unit)  # None for "1,2,3" (no finite number)
            if actual is not None and math.isclose(actual[0], expected, rel_tol=1e-6, abs_tol=0):
                return True
        elif q.reason is None or q.low is not None or q.extra.get("hz_set"):
            if units.convert(1, q.unit, target_unit) is None:
                continue
            if any(math.isclose(n, expected, rel_tol=1e-6, abs_tol=0) for n in _numbers(q)):
                return True
    return False


def check_cite(cite: Cite, pages: list[str], value: str | None = None,
               unit: str | None = None, section: tuple[int, int] | None = None) -> CiteCheck:
    """Verify quote, page, value and section in that order, without guessing."""
    def reject(reason: str, page: int | None = cite.page) -> CiteCheck:
        return CiteCheck(False, page, reason, needs_human=True)

    if not cite.quote.strip():
        return reject("quote is empty")
    if "..." in cite.quote or "…" in cite.quote:
        return reject("quote contains an ellipsis")
    if len(cite.quote) > 300:
        return reject("quote exceeds 300 characters")
    if not 1 <= cite.page <= len(pages):
        return reject("page is out of range", None)
    empty = docs.empty_pages(pages)
    if cite.page in empty:
        return reject("page has no text layer")
    page = cite.page
    corrected = False
    if not docs.on_page(cite.quote, pages[page - 1]):
        found = [n for n, text in enumerate(pages, 1) if docs.on_page(cite.quote, text)]
        if len(found) > 1:
            return reject("quote is ambiguous across pages")
        if not found:
            return reject(f"quote not found on page {cite.page}")
        page, corrected = found[0], True
        if page in empty:
            return reject("page has no text layer", page)
    if value is not None and not _contains(cite.quote, value, unit, pages[page - 1]):
        return reject("quote does not contain the value", page)
    if value is not None:
        text = pages[page - 1]
        printed = docs.norm(text, lower=False)
        for found in re.finditer(re.escape(docs.norm(cite.quote)), printed.lower()):
            quote = printed[found.start():found.end()]
            if not _contains(quote, value, unit, text):
                return reject("quote does not contain the value", page)
            for number in re.finditer(r"(?<![\w.,])[+-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?!\d|[.,]\d)", quote):
                quantity = units.parse(quote[number.start():])[0]
                if (_contains(quantity.text, value, unit, text)
                        and docs.negated(text, found.start() + number.start())):
                    return reject("value is negated in its sentence on the page", page)
    if section is not None and not section[0] <= page <= section[1]:
        return reject("outside the section for this package", page)
    return CiteCheck(True, page, "page_corrected: quote found on another page" if corrected
                     else "quote verified", page_corrected=corrected)


def verify(cite: Cite, pages: list[str], **kw) -> Cite:
    """Return a copy; verification never changes the caller's evidence object."""
    result = check_cite(cite, pages, **kw)
    return cite.model_copy(update={"verified": result.ok, "page": result.page or cite.page})


# CSI MasterFormat section numbers consist of three two-digit groups.
_SECTION = re.compile(r"^section\s+(\d{2})\s*(\d{2})\s*(\d{2})(?:\s*[-‐-―−�]\s*(.+))?$", re.IGNORECASE)


def section_ranges(pages: list[str]) -> list[tuple[str, str, int, int]]:
    """Read section headings and explicit ends, ignoring inline cross-references."""
    ranges = []
    active = None
    related = False
    for page, text in enumerate(pages, 1):
        for raw in text.splitlines():
            line = docs.norm(raw)
            heading = _SECTION.fullmatch(raw.strip())
            if re.search(r"\brelated sections:?$", line):
                related = True
            elif re.match(r"^(?:part\s+\d+\b|\d+\.\d+\b)", line):
                related = False
            if heading and related and heading[4]:
                continue  # A related-section list contains references, not new sections.
            if heading:
                number = " ".join(heading.group(1, 2, 3))
                if active and active[0] == number:
                    continue  # Repeated section header on a continuation page.
                if active:
                    ranges.append((*active, max(active[2], page - 1)))
                active = (number, heading[4] or "", page)
                related = False
            elif active and re.match(r"^end of section\b", line):
                ranges.append((*active, page))
                active = None
                related = False
            elif active and not active[1] and line:
                active = (active[0], raw.strip(), active[2])
    if active:
        ranges.append((*active, len(pages)))
    return ranges


def find_section(pages: list[str], keywords: list[str]) -> tuple[int, int] | None:
    """Select a section only when a title keyword identifies exactly one range."""
    matches = [(first, last) for _, title, first, last in section_ranges(pages)
               if any(docs.norm(word) and docs.norm(word) in docs.norm(title) for word in keywords)]
    return matches[0] if len(matches) == 1 else None
