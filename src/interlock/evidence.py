"""Verify proposed quotes and numeric values on their source pages.

Verify page quotes and their numeric evidence before a value can be used."""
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
    ocr: bool = False  # the page text came from OCR; a person confirms it on the page image


def numbers(q: units.Quantity) -> list[float]:
    """Only explicitly printed numbers count; a range does not prove its interior."""
    return [v for v in (q.value, q.low, q.high,
                        q.extra.get("line_neutral_v"), *q.extra.get("hz_set", []))
            if v is not None]


def _printed_units(text: str) -> list[str]:
    """Unit tokens printed in the text, in order. A list marker ("A.", "B.") and the word "in"
    are not units; "in." is inches."""
    found = []
    for token in re.findall(r"[A-Za-z°%]+(?:/[A-Za-z]+)?\.?", text):
        bare = token.rstrip(".")
        if bare.lower() == "in" and not token.endswith("."):
            continue  # the preposition, not inches
        if len(bare) == 1 and bare.isupper() and token.endswith("."):
            continue  # a list marker such as "A." is not amperes
        if units.canonical_unit(bare) is not None:
            found.append(bare)
    return found


def _same_unit(printed: str, unit: str) -> bool:
    factor = units.convert(1, printed, unit)
    return factor is not None and math.isclose(factor, 1, rel_tol=1e-9)


_PAREN_UNIT = re.compile(r"\(\s*([A-Za-z°%µ][A-Za-z°%µ/.²³]{0,7})\s*\)")


def _unit_like(text: str) -> list[str]:
    """Units printed as units: anything in parentheses like a unit ("(kVA)", "(kg)", "(psia)", known
    to our parser or not), a unit right after a number on the same line ("65 kA"), and known unit
    words of two or more letters ("Suction mm"). A single letter counts only in those first two
    places, because "A", "C", "V" and "W" are also list markers and words; "in" needs its dot."""
    found = [m[1].rstrip(".") for m in _PAREN_UNIT.finditer(text)]
    found += [m[1] for m in re.finditer(r"\d[ \t]*([A-Za-z°%µ][A-Za-z°%µ/²³]{0,7})\b", text)
              if units.canonical_unit(m[1]) is not None or len(m[1]) <= 4]
    found += [p for p in _printed_units(text) if len(p) > 1]
    return found


def _bound_unit(unit: str, before: str | None, page_text: str | None) -> bool:
    """Is a bare number (a table cell) printed in this unit? On its own line, only the label right
    before it can give its unit: "Capacity (kVA): 3000" is kVA, "Weight (kg) 75" is kg and never the
    "mm" printed earlier on the line, and "Weight 75" after another unit is ambiguous. With no unit on
    its line, the page decides, only when every unit it prints measures the same thing."""
    if before is not None:
        label = re.search(r"([A-Za-z°%µ][A-Za-z°%µ/.²³]*)\)?\s*[:=]?\s*$", before)
        last = label[1].rstrip(".") if label else ""
        if last and (units.canonical_unit(last) is not None or _PAREN_UNIT.search(before[label.start() - 1:] if label else "")):
            return _same_unit(last, unit)
        if _unit_like(before):
            return False  # a unit earlier on the line belongs to another cell
    printed = _unit_like(page_text or "")
    return (any(_same_unit(p, unit) for p in printed)
            and all(units.canonical_unit(p) is not None and units.convert(1, p, unit) is not None for p in printed))


def _contains(quote: str, value: str, unit: str | None, page_text: str | None = None,
              prefix: str | None = None, bind: bool = True) -> bool:
    """Compare complete numeric tokens, with compatible units when supplied. A bare number in the
    quote (a table cell) takes the claimed unit only when that unit is bound to it: see _bound_unit.
    `prefix` is the text of the quote's own line before the quote, when known."""
    wanted = units.parse(value)
    if len(wanted) != 1:
        return False
    target = wanted[0]
    target_unit = target.unit or unit
    target_numbers = numbers(target)
    if not target_numbers and "number" in target.extra:
        target_numbers = [target.extra["number"]]
    if len(target_numbers) != 1 or target.reason not in (None, "unit is missing"):
        return False
    if target.unit and unit and units.convert(1, target.unit, unit) is None:
        return False
    expected = target_numbers[0]
    if target.unit is None and target_unit:
        canonical = units.to_canonical(expected, target_unit)
        if canonical is None:
            return False
        expected = canonical[0]
    if target_unit and units.canonical_unit(target_unit) is None:
        return False
    quantities = units.parse(quote)
    if target_unit is None:
        if any(q.reason and not numbers(q) and q.reason != "unit is missing"
               for q in quantities):
            return False
        tokens = re.findall(r"(?<![\w.,])[+-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?!\d|[.,]\d)", docs.norm(quote))
        return any(math.isclose(units.parse(token)[0].extra["number"], expected,
                                rel_tol=1e-6, abs_tol=0) for token in tokens)
    conflicting = any(q.unit and units.convert(1, q.unit, target_unit) is None
                      for q in quantities)
    for q in quantities:
        if q.unit is None and q.reason == "unit is missing":
            # A bare value is usable only when no other printed unit conflicts and its unit is bound to it.
            offset = quote.find(q.text)
            before = None if prefix is None else prefix + quote[:max(offset, 0)]
            if conflicting or (bind and not _bound_unit(target_unit, before, page_text if page_text is not None else quote)):
                continue
            actual = units.to_canonical(q.extra["number"], target_unit)  # None for "1,2,3" (no finite number)
            if actual is not None and math.isclose(actual[0], expected, rel_tol=1e-6, abs_tol=0):
                return True
        elif q.reason is None or q.low is not None or q.extra.get("hz_set"):
            assert q.unit is not None
            if units.convert(1, q.unit, target_unit) is None:
                continue
            if any(math.isclose(n, expected, rel_tol=1e-6, abs_tol=0) for n in numbers(q)):
                return True
    return False


OCR_PAGE = "page was read by OCR: confirm the quote and number on the page image"


def check_cite(cite: Cite, pages: list[str], value: str | None = None,
               unit: str | None = None, section: tuple[int, int] | None = None,
               ocr: bool = False) -> CiteCheck:
    """Verify quote, page, value and section in that order, without guessing.

    A quote on a page read by OCR is checked the same way and then goes to a person: OCR can drop
    a "not" or read a 6 as an 8. Only a caller that hands every such result to a person passes
    ocr=True, and then gets ok with `ocr` set."""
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
        hits = [n for n, text in enumerate(pages, 1) if docs.on_page(cite.quote, text)]
        if len(hits) > 1:
            return reject("quote is ambiguous across pages")
        if not hits:
            return reject(f"quote not found on page {cite.page}")
        page, corrected = hits[0], True
        if page in empty:
            return reject("page has no text layer", page)
    if value is not None:
        # Every place the quote occurs (as whole tokens) must print the value in the claimed unit,
        # each read with the text before it on its own line, so a table cell binds to its own unit.
        text = pages[page - 1]
        printed = docs.norm(text, lower=False)
        lines = docs.line_starts(text)
        size = len(docs.norm(cite.quote))
        for start in docs.quote_spans(cite.quote, text):
            quote = printed[start:start + size]
            prefix = printed[max(s for s in lines if s <= start):start]
            if not _contains(quote, value, unit, text, prefix):
                if _contains(quote, value, unit, text, prefix, bind=False):
                    return reject("the number is printed without a unit tied to it (a table with several kinds "
                                  "of unit): check which column it belongs to", page)
                return reject("quote does not contain the value", page)
            for number in re.finditer(r"(?<![\w.,])[+-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?!\d|[.,]\d)", quote):
                quantity = units.parse(quote[number.start():])[0]
                if (_contains(quantity.text, value, unit, text, prefix + quote[:number.start()])
                        and docs.negated(text, start + number.start())):
                    return reject("value is negated in its sentence on the page", page)
    if section is not None and not section[0] <= page <= section[1]:
        return reject("outside the section for this package", page)
    read_by_ocr = page in docs.ocr_pages(cite.doc)
    if read_by_ocr and not ocr:
        return reject(OCR_PAGE, page)
    return CiteCheck(True, page, "page_corrected: quote found on another page" if corrected
                     else "quote verified", page_corrected=corrected, ocr=read_by_ocr)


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

# Compatibility for existing callers and tests.
_numbers = numbers
