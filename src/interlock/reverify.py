"""Independently re-find saved citations; no model or network is used."""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from decimal import Decimal
from pathlib import Path

from interlock import docs, units
from interlock.schema import Cite


def read_json(path: Path) -> object:
    """Read UTF-8 JSON, rejecting non-finite numbers accepted by Python's decoder."""
    def invalid(value: str) -> None:
        raise ValueError(f"non-finite JSON number: {value}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=invalid)


def citations(value: object, location: str = "$", parent: dict | None = None
              ) -> Iterator[tuple[str, dict, dict]]:
    """Walk nested Cite/Evidence and Requirement objects, retaining numeric context."""
    if isinstance(value, dict):
        if "quote" in value and ("doc" in value or "page" in value):
            yield location, value, parent or {}
        for key, child in value.items():
            yield from citations(child, f"{location}.{key}", value)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from citations(child, f"{location}[{index}]", parent)


def pages_for(doc: str, gold: Path | None = None) -> list[str]:
    """Use docs.load, with an optional set-local synthetic page fixture."""
    path = docs.doc_path(doc)
    local = gold / f"{path}.json" if gold is not None else None
    pages = docs.load(local if local is not None and local.is_file() else path)
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        raise ValueError("document must be a list of page strings")
    return pages


_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                 "eleven", "twelve")
_NUMBER = re.compile(r"(?<![\w.,])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+|(?=\.\d))(?:\.\d+)?(?:[eE][+-]?\d+)?(?!\d|[.,]\d)")


_BASES = {"v", "vac", "vdc", "a", "va", "w", "var", "hz"}
_PREFIXES = {"": Decimal(1), "k": Decimal(1000), "K": Decimal(1000), "M": Decimal(10) ** 6, "G": Decimal(10) ** 9,
             "m": Decimal(1) / Decimal(1000)}
# Unit names spelled out, as specs print them: "65,000 rms symmetrical amperes".
_SPELLED = {"ampere": "A", "amperes": "A", "amp": "A", "amps": "A", "volt": "V", "volts": "V",
            "watt": "W", "watts": "W", "hertz": "Hz"}


def _scale(unit: str | None) -> tuple[str, Decimal] | None:
    """("va", 1000) for "kVA": the electrical base unit and its SI prefix, or None for any other unit.
    Case matters for the prefix: "MVA" is mega, "mA" is milli."""
    if not unit:
        return None
    unit = unit.strip().rstrip(".")
    unit = _SPELLED.get(unit.lower(), unit)
    for prefix, factor in _PREFIXES.items():
        if unit.startswith(prefix) and unit[len(prefix):].lower() in _BASES and (prefix or unit.lower() in _BASES):
            return unit[len(prefix):].lower(), factor
    return None


def _scale_printed(token: str | None) -> tuple[str, Decimal] | None:
    """Scale the printed spelling, then a known alias. "kAIC" is kiloamperes, not the digits 65."""
    scaled = _scale(token)
    if scaled is not None or not token:
        return scaled
    alias = units.alias_of(token)
    return _scale(alias) if alias else None


def _printed_one(value: Decimal, unit: str | None, occ: units.Occurrence) -> bool:
    """Does this saved number match one printed occurrence, in the unit on that span?

    Prefix arithmetic stays here, so 1 ft is not 12 in. A recognised printed unit
    must share a dimension with the claim: 65 °C is not 65 degF or 65 A. A plain
    printed volt may still be read as VDC, and a printed VAC or VDC satisfies a
    claimed V. "480Y/277" is two voltages because the occurrence parser says so,
    not because 480 was looked up again."""
    token = occ.unit
    if not units.percent_agrees(unit, token) or not units.families_match(unit, occ.family or token):
        return False  # a percent claim needs a printed percent, and a phase count is not a wire count
    if (token is not None and unit is not None
            and not units.dimensions_compatible(unit, token)
            and not units.printed_voltage_satisfies(token, unit)):
        return False
    saved, shown = _scale(unit), _scale_printed(token)
    number = Decimal(str(occ.number))
    if saved and shown:
        # A plain "V" prints either kind of voltage. Printed VAC or VDC satisfies claimed V.
        # VAC and VDC never match each other.
        same = (saved[0] == shown[0]
                or (shown[0] == "v" and saved[0] in ("vac", "vdc"))
                or (saved[0] == "v" and shown[0] in ("vac", "vdc")))
        return bool(same and value * saved[1] == number * shown[1])
    if saved is not None and shown is None and token is not None and re.search(r"[A-Za-z]", token):
        return False  # an unrecognised word is not an electrical unit of the same number
    if saved is None and shown is not None:
        return False  # "65 kA" cannot be a saved 65 % or 65 phases
    if (token is not None and unit is not None and units.canonical_unit(token) is None
            and (units.canonical_unit(unit) is not None or not units.same_unknown_spelling(token, unit))):
        return False  # "(kg)" is not mm, "mVAR" is not "MVAR", and "ohm" matches only ohm
    if (token is not None and unit is not None and units.canonical_unit(unit) is None
            and units.canonical_unit(token) is not None
            and not units.same_unknown_spelling(token, unit)):
        return False  # printed "120 mm" is not a claim of 120 kg
    return value == number


def _printed_range(low: Decimal, high: Decimal, unit: str | None, occs: tuple[units.Occurrence, ...]) -> bool:
    """Both saved ends must be two different printed occurrences. 6-6 is not 5-6."""
    return any(i != j and _printed_one(low, unit, a) and _printed_one(high, unit, b)
               for i, a in enumerate(occs) for j, b in enumerate(occs))


def _whole_tokens(quote: str, text: str) -> bool:
    """The quote appears in the text without cutting a word or number: "5.75 %" is not in "15.75 %",
    "-5.75 %" or "25-65"-style ranges. Written separately from docs.quote_spans on purpose."""
    head = r"(?<![\w.,+-])" if quote[:1].isdigit() or quote[:1] == "." else r"(?<!\w)" if quote[:1].isalnum() else ""
    tail = r"(?!\w|[.,]\d)" if quote[-1:].isdigit() else r"(?!\w)" if quote[-1:].isalnum() else ""
    return re.search(head + re.escape(quote) + tail, text) is not None


def verify_citation(raw: dict, parent: dict, gold: Path | None = None) -> str | None:
    """Check printed text and numbers. Quote search stays separate; each number's unit is units.occurrences."""
    try:
        cite = Cite.model_validate(raw)
        pages = pages_for(cite.doc, gold)
        quote = docs.norm(cite.quote)
        if not quote:
            return "quote is empty"
        if "..." in quote or "\u2026" in quote:
            return "quote contains an ellipsis"
        if cite.page > len(pages):
            return "page is out of range"
        if cite.page in docs.empty_pages(pages):
            return "page has no text layer"
        if cite.page in docs.ocr_pages(cite.doc):
            return "page was read by OCR"  # OCR text never verifies a citation; a person reads the image
        if not _whole_tokens(quote, docs.norm(pages[cite.page - 1])):
            found = [n for n, text in enumerate(pages, 1) if _whole_tokens(quote, docs.norm(text))]
            if len(found) > 1:
                return "quote is ambiguous across pages"
            if found:
                return f"quote is on page {found[0]}, not saved page {cite.page}"
            return f"quote not found on page {cite.page}"
        context = raw if "value" in raw else parent
        if context.get("kind") != "words" and context.get("unit") != "bool":
            # Read a directly printed sign word independently; tolerance words retain their meaning.
            # Case is kept: an SI prefix depends on it ("MVA" is not "mVA").
            numeric_quote = re.sub(r"\b(plus\s+or\s+)?minus\s+(?=\d|\.\d)",
                                   lambda m: m[0] if m[1] else "-", docs.norm(cite.quote, lower=False),
                                   flags=re.IGNORECASE)
            # Number words ("one year", "two hours") are read here too, independently of units.
            numeric_quote = re.sub(rf"\b({'|'.join(_NUMBER_WORDS)})\b",
                                   lambda m: str(_NUMBER_WORDS.index(m[1].lower())), numeric_quote, flags=re.IGNORECASE)
            occs = units.occurrences(numeric_quote)
            unit = context.get("unit")
            ends: list[Decimal] = []
            for key in ("value", "value_max"):
                raw_value = context.get(key)
                if raw_value is None:
                    continue
                # A supplier's bound is saved as printed ("≤59"); the number is what must be on the page.
                shown = re.sub(r"^(?:[<>]=?|[≤≥~])\s*", "", docs.norm(str(raw_value)))
                if not _NUMBER.fullmatch(shown):
                    return "quote does not contain the value"
                ends.append(Decimal(shown.replace(",", "")))
            if len(ends) >= 2:
                if not _printed_range(ends[0], ends[1], unit, occs):
                    return "quote does not contain the value"
            elif len(ends) == 1 and not any(
                    _printed_one(ends[0], unit, occ) for occ in occs):
                return "quote does not contain the value"
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        # Decoder and validation errors can include full source paths and input values.
        return f"citation could not be checked ({type(exc).__name__})"
    return None


def reverify(pred: Path, gold: Path | None = None, *, files: Iterable[Path] | None = None) -> dict:
    """Audit saved quotes, optionally restricted to files produced by this run."""
    if files is None:
        files = [pred] if pred.is_file() else sorted(pred.rglob("*.json"))
    total, found = 0, 0
    problems = []
    for path in files:
        # Proof files and the run summary repeat quotes checked in the step outputs; counting them twice
        # would make a re-check after the run disagree with the one made during it.
        if path.suffix.lower() != ".json" or re.fullmatch(r"(?:reverify|scorecard|summary)(?:_\d+)?\.json", path.name):
            continue
        try:
            payload = read_json(path)
        except (OSError, ValueError) as exc:
            problems.append({"file": path.name, "location": "$", "doc": "", "page": None,
                             "reason": f"output could not be read ({type(exc).__name__})"})
            continue
        for location, raw, parent in citations(payload):
            total += 1
            reason = verify_citation(raw, parent, gold)
            if reason:
                problems.append({"file": path.name, "location": location,
                                 "doc": docs.doc_name(str(raw.get("doc") or "")),
                                 "page": raw.get("page"),
                                 "reason": reason})
            else:
                found += 1
    return {"total": total, "found": found, "failures": problems,
            "summary": f"{found} of {total} quotes re-found"}
