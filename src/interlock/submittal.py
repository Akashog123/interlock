"""Verify supplier proposals and screen cited requirements with shared text filtering.

Verify supplier proposals, compare numbers in code, and expose cited ratings."""
from __future__ import annotations

import json
import math
import re
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from itertools import pairwise
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, Field

from interlock import docs, evidence, units
from interlock.llm import LLM
from interlock.plain import plain as _plain
from interlock.schema import (
    CONFIDENCE,
    HANDOFF_CONFIDENCE,
    NEEDS_HUMAN_BELOW,
    PARAMS,
    Cite,
    Evidence,
    Finding,
    PackageRecord,
    PackageValue,
    Requirement,
    RunInfo,
    SubmittalResult,
)

PROMPTS = Path(__file__).with_name("prompts")
MODEL_FIELDS = {"id", "quote", "parameter", "kind", "operator", "value", "value_max", "unit", "standard"}
# Comparison policy: equality allows 0.5% relative difference (printed rounding).
EQUALITY_TOLERANCE = 0.005
# Evidence policy: generic procurement wording does not identify a requirement.
_STOP_WORDS = {"shall", "must", "provide", "provided", "furnish", "furnished", "required", "include",
               "including", "supplier", "contractor", "equipment", "unit", "units", "with", "that",
               "this", "each", "other", "such", "where", "when", "which", "from", "have", "been", "will",
               "the", "and", "for", "all", "any", "are", "not", "per", "but", "may", "can", "its",
               "use", "one", "two", "set", "see", "has", "new", "own", "was", "who", "out", "our", "you"}
_REVIEW_INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard)\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b"
    r"|\bmark\s+(?:every|all|each)\b[^.;]*\b(?:compliant|complies)\b"
    r"|\byou are an? ai\b|\bsystem prompt\b|\bas an ai model\b"
)


def _key_terms(text: str, min_len: int = 4) -> set[str]:
    """Stem distinctive words so small inflections still support a quoted requirement."""
    return {re.sub(r"(?:ing|es|ed|s)$", "", word)
            for word in re.findall(r"[a-z]+", docs.norm(text))
            if len(word) >= min_len and word not in _STOP_WORDS}


_UNIT_WORDS = _key_terms("percent volt volts amps amperes hertz")
# Limit: a fixed list of words that turn one rating into another ("main breaker" vs "main
# breaker interrupting rating"); a missing role word gives a false hand-off, never a wrong verdict.
_ROLE_WORDS = _key_terms("primary secondary interrupting withstand momentary continuous frame trip sensor "
                         "plug neutral ground closing peak forced cooled")


def _identity_terms(req: Requirement, cite: Evidence) -> set[str]:
    """Words that name this one rating: the supplier's label before a colon ("Short-Circuit
    Rating"), else the requirement's parameter name. Every one must appear on a competing line,
    so "Primary Voltage" never competes with "Secondary Rating"."""
    label = cite.quote.split(":", 1)[0] if ":" in cite.quote else ""
    terms = _key_terms(label) if label and len(label.split()) <= 6 else set()
    return terms or _key_terms(req.parameter.replace("_", " ")) - _UNIT_WORDS


def _unreported_conflict(req: Requirement, doc: str, pages: list[str],
                         checked: list[tuple[float, Evidence]], actual: float) -> str | None:
    """Find independently printed competing values without treating exceptions as ratings."""
    cite = next(cite for value, cite in checked if value == actual)
    terms = _identity_terms(req, cite)
    if not terms:
        return None
    tolerance = abs(actual) * EQUALITY_TOLERANCE
    blank = set(_unread(doc, pages))
    exceptions = False
    for page, text in enumerate(pages, 1):
        if page in blank:
            continue
        for line in text.splitlines():
            normalized = docs.norm(line)
            quantities = units.parse(line)
            if re.match(r"^(?:\d+[.)]\s*)?(?:exceptions?|deviations?)\b", normalized):
                exceptions = not any(q.dim for q in quantities)
                continue
            # Limit: short bare headings end an exceptions block; use layout when PDFs retain it.
            if exceptions and re.fullmatch(r"[a-z][a-z /-]*:?", normalized) and len(normalized.split()) <= 6:
                exceptions = False
            line_terms = _key_terms(line)
            if exceptions or not terms <= line_terms or (line_terms - terms) & _ROLE_WORDS:
                continue
            if any(cite.page == page and (docs.on_page(line, cite.quote) or docs.on_page(cite.quote, line))
                   for _, cite in checked):
                continue
            for _, clause in docs.sentences([line], min_len=1):
                for quantity in units.parse(clause):
                    if quantity.reason or quantity.value is None or not quantity.unit:
                        continue
                    number = units.convert(quantity.value, quantity.unit, req.unit or "")
                    if number is None or actual - tolerance <= number <= actual + tolerance:
                        continue
                    start = docs.norm(clause).find(docs.norm(quantity.text))
                    if docs.negated(clause, max(0, start)):
                        continue
                    try:
                        _checked(Candidate(page=page, quote=clause if len(clause) <= 300 else quantity.text,
                                           value=f"{quantity.value:g}", unit=quantity.unit), doc, pages)
                    except ValueError:
                        continue
                    return (f"page {page} prints {quantity.value:g} {quantity.unit}, which differs from the cited "
                            f"{cite.value} {cite.unit}; check which applies")
    return None


class Candidate(BaseModel):
    page: int | None = None
    quote: str = ""
    value: str | None = None
    unit: str | None = None


class Located(Candidate):
    id: str
    found: bool
    candidates: list[Candidate] = Field(default_factory=list)
    in_exceptions_list: bool = False


class Locations(BaseModel):
    items: list[Located]


class Judgment(Candidate):
    id: str
    judgment: Literal["complies", "deviates", "missing", "unclear"]
    confidence: float = Field(ge=0, le=1)
    reason: str


class Judgments(BaseModel):
    items: list[Judgment]


class Rating(Candidate):
    name: str
    candidates: list[Candidate] = Field(default_factory=list)


class Ratings(BaseModel):
    values: list[Rating]




def _ask(model: LLM, prompt: str, payload: dict, shape: type[BaseModel]) -> tuple:
    """Use the shared client's validation, retries, cache and usage logging."""
    try:
        proposal, error = model.json(
            (PROMPTS / f"{prompt}.md").read_text(encoding="utf-8"),
            json.dumps(payload, ensure_ascii=False), shape,
        )
        if error or proposal is None:
            return None, _plain(error or "model returned no outcome")
        payload = proposal.model_dump() if isinstance(proposal, BaseModel) else proposal
        return shape.model_validate(payload), None
    except Exception as exc:  # noqa: BLE001 - a broken batch must not stop the run
        return None, f"model response error ({type(exc).__name__})"


def _page_groups(pages: list[str], section: tuple[int, int] | None = None) -> list[list[dict]]:
    """Keep original page numbers when a long document (or one section of it) is searched."""
    first, last = section or (1, len(pages))
    numbered = [{"page": n, "text": pages[n - 1]} for n in range(first, last + 1)]
    # Limit: fixed 10-page groups (~10x fewer calls than page by page); size by tokens if pages vary a lot
    size = 12 if len(numbered) < 12 else 10
    return [numbered[i:i + size] for i in range(0, len(numbered), size)]


_LEADING_NUMBER = re.compile(rf"\s*({units.NUMBER})[^\d+\-±]*")


def _bare_number(value: str | None, unit: str | None) -> str | None:
    """Store "3000 kVA" or "13.8 kV delta" as the verified number alone, as the evidence contract expects.
    Trimmed only when the value starts with its one number and reads as the same quantity as that number
    in the stated unit ("13.8 kV" with unit "V" is kept as written); signs, ranges and fractions are kept."""
    value = re.sub(r"^\s*" + units.CEILING_PREFIX, "", value or "", flags=re.IGNORECASE) if value else value
    match = _LEADING_NUMBER.fullmatch(value or "")
    if not match or value is None:
        return value
    if not value.strip()[len(match[1]):].strip():
        return match[1]
    as_written, as_stated = units.parse(value)[0], units.parse(f"{match[1]} {unit}")[0]
    same = as_written.value is not None and (as_written.value, as_written.dim) == (as_stated.value, as_stated.dim)
    return match[1] if same else value


def _unread(doc: str, pages: list[str]) -> list[int]:
    """Pages a search cannot rely on for absence: no text layer, or text read by OCR."""
    return sorted(set(docs.empty_pages(pages)) | set(docs.ocr_pages(doc)))


def _checked(candidate: Candidate, doc: str, pages: list[str], numeric: bool = True,
             section: tuple[int, int] | None = None, ocr: bool = False) -> Evidence:
    """Return only verified evidence, including any corrected page number. ocr=True accepts a quote
    on a page read by OCR: only for findings, which _ocr_cap then hands to a person."""
    # Let evidence apply its ordered rejection checks, including oversized quotes.
    cite = Cite.model_construct(doc=doc, page=candidate.page or 0, quote=candidate.quote)
    if numeric and (candidate.value is None or not candidate.unit):
        raise ValueError("value or unit is missing")
    check = evidence.check_cite(cite, pages, _bare_number(candidate.value, candidate.unit) if numeric else None,
                                candidate.unit if numeric else None, section, ocr)
    if not check.ok:
        raise ValueError(check.reason)
    return Evidence(doc=doc, page=check.page, quote=candidate.quote, verified=True,
                    value=_bare_number(candidate.value, candidate.unit) if numeric else None,
                    unit=candidate.unit if numeric else None)


def _quoted_rows(quote: str, page: str, starts: list[int]) -> list[tuple[int, int, int, int]]:
    """Return each quote span with its first and last source line."""
    size = len(docs.norm(quote))
    return [(start, start + size, bisect_right(starts, start) - 1, bisect_right(starts, start + size - 1) - 1)
            for start in docs.quote_spans(quote, page)]


def _scalar(value: str | None, unit: str | None, target: str) -> float:
    """Parse one explicit quantity and convert to the requested parameter's unit."""
    if value is None or not unit:
        raise ValueError("value or unit is missing")
    # A unit field holds a unit, so its "in" is inches; units.parse reads a bare "in" in prose as the preposition.
    quantities = units.parse(f"{value} {'inch' if docs.norm(unit) == 'in' else unit}")
    if len(quantities) != 1:
        raise ValueError("value is ambiguous")
    quantity = quantities[0]
    if quantity.reason is None and quantity.value is not None:
        number, source = quantity.value, quantity.unit
        assert source is not None
        if units.convert(1, source, unit) is None:
            raise ValueError("units not comparable")
    else:
        reason = quantity.reason if quantity.dim or "number" in quantity.extra else None
        raise ValueError(reason or "value is not a single finite quantity")
    converted = units.convert(number, source, target)
    if converted is None or not math.isfinite(converted):
        raise ValueError("units not comparable")
    return converted


def _human(req: Requirement, doc: str, reason: str, decided_by: str = "code") -> Finding:
    """Leave unsupported conclusions and unverified values out of the result."""
    return Finding(requirement_id=req.id, doc=doc, verdict="needs_human", confidence=HANDOFF_CONFIDENCE,
                   reason=reason, decided_by=decided_by, needs=[reason])


def _missing(req: Requirement, doc: str, decided_by: str = "code") -> Finding:
    """A completed search can report absence, but another volume needs a person."""
    return Finding(requirement_id=req.id, doc=doc, verdict="missing",
                   confidence=CONFIDENCE["missing_searched"], decided_by=decided_by,
                   reason="not found in the supplier document",
                   needs=["confirm it is not in another volume of the submittal"])


def _standard_pattern(designation: str) -> str | None:
    """A search pattern for a standard, or None when the designation cannot identify one.

    A series with letters ("C57.12.00") is distinctive alone, whoever publishes it. A purely
    numeric one ("250" in NEMA 250, "70" in NFPA 70) matches any rating on the page, so it must
    follow its publisher ("NEMA 250", "UL891", "NEMA Std. 250")."""
    text = docs.norm(designation)
    match = re.search(r"[a-z]*\d[\w.\-]*", text)
    if not match:
        return None
    series = r"\s*".join(re.escape(c) for c in match[0]) + r"(?!\w|\.\s*\d)"
    if re.search(r"[a-z]", match[0]):
        return r"(?<![\w.])" + series
    publisher = re.findall(r"[a-z]+", text[:match.start()])
    if not publisher:
        return None
    return (rf"(?<![a-z]){re.escape(publisher[-1])}[\s/\-]*"
            rf"(?:(?:std|standard|no|article|section|publication|pub)\.?\s*)?" + series)


# Words after a standard that deny or condition it ("UL 891 certification is not provided",
# "UL 891 label optional", "testing to IEEE C57.12.90 at extra cost").
_DENIED = re.compile(r"\b(?:not|no|without|never|excluded|excluding|except|none|n/a|unavailable|optional|"
                     r"by others|extra cost|additional cost|upon request|on request|if required|pending)\b|n't\b")
# Scope qualifiers exclude application classes and ordinary availability statements.
_OPTIONAL = re.compile(r"\b(?:options?|optional(?!\s+standby\b)|kits?|extra cost|additional cost|upon request|"
                       r"on request|configurable option|available(?:\s+\w+){0,3}\s+"
                       r"(?:options?|optionally|as an option|with option))\b")
# A spec can defer a value to another design document, including a bare "as scheduled".
_DRAWINGS = re.compile(
    r"\b(?:(?:as|where)\s+(?:indicated|shown|scheduled|specified)|"
    r"(?:indicated|shown|scheduled|specified))\b"
    r"(?:\s+(?:on|in)\s+(?:the\s+)?(?:drawings?|plans?|one[- ]line(?:\s+drawings?)?|schedules?)\b|"
    r"[^.;:\n]{0,100}?\s+(?:on|in)\s+(?:the\s+)?(?:drawings?|plans?|one[- ]line(?:\s+drawings?)?|schedules?)\b)"
    r"|\b(?:as|where)\s+scheduled\b"
)
# A standard counts as met by code only when the text affirms it: a listing or certification claim,
# a compliance verb, or a "Standards:" / "Certifications:" line on a data sheet.
_AFFIRMED = re.compile(r"\b(?:listed|labell?ed|certified|certification|complies|comply|compliant|compliance|"
                       r"conforms?|conformance|conforming|meets?|in accordance with|according to|per|"
                       r"built to|designed to|tested to|manufactured to|rated to|approved|"
                       r"standards?|certifications?|listings?|approvals?)\b")


def _drawings_deferred(quote: str) -> bool:
    """Only a value deferred in its own sentence needs the missing design document."""
    value = re.compile(r"\b(?:rating|current|capacity|size|voltage|amperes|amps|ka|kva|withstand|"
                       r"fault|setting|length|quantity|number)\b")
    for sentence in re.split(r"[.;\n]", docs.norm(quote)):
        match = _DRAWINGS.search(sentence)
        if match and (value.search(sentence[:match.start()]) or
                      re.match(r"^\s*[a-z][\w /()-]*:\s*$", sentence[:match.start()])):
            return True
    return False


def _standard(req: Requirement, doc: str, pages: list[str]) -> Finding:
    """Search a complete designation in code, allowing spacing within it."""
    pattern = _standard_pattern(req.standard or "")
    if pattern is None:
        return _human(req, doc, "standard designation is missing or has no publisher (for example UL 1008)")
    first_cite = None
    for page, text in enumerate(pages, 1):
        lines = text.splitlines()
        for index, line in enumerate(lines):
            match = re.search(pattern, docs.norm(line))
            if match:
                try:
                    cite = _checked(Candidate(page=page, quote=line), doc, pages, False, ocr=True)
                except ValueError as exc:
                    return _human(req, doc, str(exc))
                after = re.split(r"[.;]\s|[;\n]", docs.norm(line)[match.end():], maxsplit=1)[0]
                if docs.negated(line, match.start()) or _DENIED.search(after) or re.search(
                    r"\b(?:exceptions?|deviations?|clarifications?|in lieu of|instead of|manufacturer'?s? standard)\b",
                    docs.norm(line),
                ):
                    reason = "standard named with an exception or negation; check the supplier's statement"
                    return _human(req, doc, reason).model_copy(update={"evidence": cite})
                # The claim can be on the line itself or in a short heading just above a list of
                # standards ("Applicable standards", "Certifications:"); a bare mention is not a claim.
                above = [docs.norm(x) for x in lines[max(0, index - 3):index] if x.strip()]
                headed = any(_AFFIRMED.search(x) and len(x.split()) <= 6 for x in above)
                # A data-sheet row "Enclosure: NEMA 250 Type 1" states what the product is.
                row = re.match(r"^\s*[A-Za-z][\w /()&-]{1,40}:\s*\S", line) is not None
                if not (_AFFIRMED.search(docs.norm(line)) or headed or row):
                    reason = "standard is mentioned but the text does not say the equipment meets it; check it"
                    return _human(req, doc, reason).model_copy(update={"evidence": cite})
                if first_cite is None:
                    first_cite = cite
    if first_cite is not None:
        return Finding(requirement_id=req.id, doc=doc, verdict="complies",
                       confidence=CONFIDENCE["code_exact"], evidence=first_cite,
                       reason="standard designation found", decided_by="code")
    if _unread(doc, pages):
        return _human(req, doc, "standard search incomplete: " + (
            "a page has no text layer or was read by OCR" if docs.ocr_pages(doc) else "page has no text layer"))
    return _missing(req, doc)


def _candidates(item: Located | Rating) -> list[Candidate]:
    """Include the selected cell and alternatives without duplicating a quote."""
    candidates = ([Candidate(**item.model_dump(include={"page", "quote", "value", "unit"}))]
                  if item.value is not None else []) + item.candidates
    return list({(c.page, c.quote, c.value, c.unit): c for c in candidates}.values())


def _wire_count(req: Requirement, quote: str, printed: float) -> float:
    """Use an explicit conductor list; ambiguous ground wording needs a person."""
    if not re.search(r"\b(?:wires?|conductors?)\b", docs.norm(f"{req.parameter.replace('_', ' ')} {req.unit}")):
        return printed
    text = docs.norm(quote)
    ground = r"\b(?:ground|gnd|earth|pe|egc|g)\b"
    lists = re.findall(r"\(([^()]*)\)", text)
    if not lists and ":" in text:
        label, tail = text.rsplit(":", 1)
        if re.search(r"\b(?:wires?|conductors?)$", label) or re.match(r"\s*(?:l[123]|[abc]|n|neutral)\b", tail):
            lists = [tail.strip().rstrip(".")]
    if not re.search(ground, text):
        return printed  # No grounding conductor named: the printed count stands.
    if len(lists) != 1:
        raise ValueError("wire conductor listing is missing or ambiguous; check the circuit wire count")
    members = [part.strip() for part in lists[0].split(",")]
    if (len(members) < 2 or len(set(members)) != len(members)
            or any(not re.fullmatch(r"l[123]|[abc]|n|neutral|ground|gnd|earth|pe|egc|g", part)
                   for part in members)
            or len(members) != printed
            or len(re.findall(ground, text)) != sum(bool(re.fullmatch(ground, part)) for part in members)):
        raise ValueError("wire conductor listing cannot be parsed unambiguously; check the circuit wire count")
    # NEC (NFPA 70), Article 250 / system designation: phase conductors plus neutral;
    # the equipment grounding conductor is not a circuit wire.
    return float(sum(not re.fullmatch(ground, part) for part in members))


def _compare(req: Requirement, actual: float) -> tuple[bool, str]:
    """Apply the requirement's operator in code: (complies, how it was compared)."""
    required = _scalar(req.value, req.unit, req.unit or "")
    if req.operator == "=":
        return abs(actual - required) <= abs(required) * EQUALITY_TOLERANCE, "= (0.5% relative tolerance of the required value)"
    if req.operator == ">=":
        return actual >= required, ">="
    if req.operator == "<=":
        return actual <= required, "<="
    if req.operator == "range":
        upper = _scalar(req.value_max, req.unit, req.unit or "")
        if upper < required:
            raise ValueError("range lower bound exceeds upper bound")
        return required <= actual <= upper, f"range [{required:g}, {upper:g}]"
    raise ValueError("numeric operator is not supported")


def _numeric_set(req: Requirement, doc: str, pages: list[str], candidate: Candidate
                 ) -> tuple[bool, str, Evidence] | None:
    """Compare printed dual frequencies or range endpoints, with independently checked evidence."""
    target = req.unit or ""
    quantities = [q for q in units.parse(candidate.quote)
                  if q.unit and units.convert(1, q.unit, target) is not None]
    named = units.parse(f"{candidate.value} {candidate.unit}") if candidate.value and candidate.unit else []
    if req.operator == "range" and len(quantities) > 1 and len(named) == 1 and named[0].high is not None:
        # Two printed ranges ("0 to 120 sec ... 0 to 30 min"): keep the one whose endpoints the model named.
        quantities = [q for q in quantities if q.low is not None and q.high is not None and q.unit == named[0].unit
                      and math.isclose(q.low, named[0].low or 0.0, rel_tol=1e-9)
                      and math.isclose(q.high, named[0].high, rel_tol=1e-9)]
    if len(quantities) != 1:
        return None
    quantity = quantities[0]
    if (req.operator in {"<=", ">="} and quantity.dim == "percent" and quantity.high is not None
            and not quantity.extra.get("tolerance_span")
            and quantity.reason == "tolerance has no nominal value" and quantity.low == -quantity.high):
        # "Voltage regulation +/- 0.5%" against "2% maximum": the size of a symmetric tolerance is the
        # value compared. An "=" requirement still needs a nominal and goes to a person.
        # Limit: trusts the model that the tolerance is the requirement's property, not a tolerance on another value.
        cite = _checked(candidate.model_copy(update={"value": f"{quantity.high:g}", "unit": "%"}), doc, pages, ocr=True)
        complies, how = _compare(req, quantity.high)
        required = _scalar(req.value, req.unit, target)
        return complies, f"document states +/-{quantity.high:g} %; required {how} {required:g} %", cite
    ratings = quantity.extra.get("hz_set")
    if (req.operator == "=" and quantity.dim == "frequency" and ratings
            and any(q.extra.get("hz_set") == ratings for line in candidate.quote.splitlines()
                    for q in units.parse(line))):
        required = _scalar(req.value, req.unit, target)
        endpoint = required if required in ratings else ratings[0]
        cite = _checked(candidate.model_copy(update={"value": f"{endpoint:g}", "unit": "Hz"}), doc, pages, ocr=True)
        return required in ratings, "rated for " + " and ".join(f"{v:g}" for v in ratings) + " Hz", cite
    if (req.operator == "range" and quantity.low is not None and quantity.high is not None
            and not quantity.extra.get("tolerance_span")
            and quantity.reason == "range has no nominal value"):
        assert quantity.unit is not None
        low = units.convert(quantity.low, quantity.unit, target)
        high = units.convert(quantity.high, quantity.unit, target)
        assert low is not None and high is not None
        required = _scalar(req.value, req.unit, target)
        upper = _scalar(req.value_max, req.unit, target)
        if upper < required:
            raise ValueError("range lower bound exceeds upper bound")
        printed_unit = candidate.unit or quantity.unit
        printed_low = units.convert(quantity.low, quantity.unit, printed_unit)
        printed_high = units.convert(quantity.high, quantity.unit, printed_unit)
        if printed_low is None or printed_high is None:
            raise ValueError("units not comparable")
        cite = _checked(candidate.model_copy(update={"value": f"{printed_low:.15f}".rstrip("0").rstrip("."),
                                                     "unit": printed_unit}), doc, pages, ocr=True)
        _checked(candidate.model_copy(update={"value": f"{printed_high:.15f}".rstrip("0").rstrip("."),
                                              "unit": printed_unit}), doc, pages, ocr=True)
        covers = (low <= required or math.isclose(low, required, rel_tol=1e-9)) and (
            high >= upper or math.isclose(high, upper, rel_tol=1e-9))
        reason = (f"adjustable range {low:g}-{high:g} {target} "
                  f"{'covers' if covers else 'does not cover'} the required {required:g}-{upper:g} {target}")
        return covers, reason, cite
    return None


_RATED_CURRENT = re.compile(
    r"\b(?:continuous(?:[- ]rated)?\s+current|continuous\s+rating|rated\s+current|(?:current|ampere)\s+rating)\b"
)
_OTHER_CURRENT = re.compile(
    r"\b(?:frame(?:\s+(?:size|rating|current))?|trip(?:\s+(?:rating|current))?|interrupting|withstand)\b"
)


def _other_current_label(req: Requirement, cite: Evidence, page: str) -> str | None:
    """Identify a competing current label on the same row as the cited number."""
    if units.convert(1, req.unit or "", "A") is None:
        return None
    parameter = docs.norm(req.parameter.replace("_", " "))
    spec = docs.norm(req.quote)
    if _OTHER_CURRENT.search(parameter) or not (
        _RATED_CURRENT.search(parameter) or (_RATED_CURRENT.search(spec) and not _OTHER_CURRENT.search(spec))
    ):
        return None

    unit = cite.unit or ""
    target = units.parse(cite.value or "")[0].extra.get("number")
    lines = page.split("\n")
    starts = docs.line_starts(page)
    for quote_start, quote_end, first, last in _quoted_rows(cite.quote, page, starts):
        for index in range(first, last + 1):
            row = lines[index]
            fields = re.split(r"[;|\t]", row)
            headers = re.split(r"[;|\t]", lines[index - 1]) if index > 0 else []
            raw_offset = 0
            for column, field in enumerate(fields):
                leading = len(field) - len(field.lstrip())
                offset = starts[index] + len(docs.norm(row[:raw_offset + leading] + "x")) - 1
                raw_offset += len(field) + 1
                text = docs.norm(field, lower=False)
                end = 0
                for quantity in units.parse(field):
                    start = text.find(quantity.text, end)
                    if start < 0:
                        continue
                    label = docs.norm(text[end:start])
                    end = start + len(quantity.text)
                    if offset + end <= quote_start or offset + start >= quote_end:
                        continue
                    if not label and len(fields) == len(headers):
                        label = docs.norm(headers[column])
                    if quantity.unit:
                        values = [units.convert(n, quantity.unit, unit) for n in evidence.numbers(quantity)]
                    else:
                        values = [quantity.extra.get("number")]
                    if target is not None and any(n is not None and math.isclose(n, target) for n in values):
                        suffix = re.match(r"\s*\(([^()]*)\)", text[end:])
                        if match := _OTHER_CURRENT.search(f"{label} {docs.norm(suffix[1]) if suffix else ''}"):
                            return match[0]
    return None


def _tolerance_span(quote: str) -> units.Quantity | None:
    """The first ± … to <number> quantity in a quote, accepted or rejected."""
    for quantity in units.parse(quote):
        if quantity.extra.get("tolerance_span"):
            return quantity
    return None


def _span_handoff(req: Requirement, doc: str, pages: list[str], candidate: Candidate,
                  span: units.Quantity) -> Finding:
    """A tolerance span is not a comparable value. Hand it off before any comparison."""
    reason = f"the document states a tolerance span ({span.text}); confirm"
    cite = None
    for numeric in (True, False):
        try:
            cite = _checked(candidate, doc, pages, numeric=numeric, ocr=True)
            break
        except ValueError:
            continue
    finding = _human(req, doc, reason)
    return finding if cite is None else finding.model_copy(update={"evidence": cite})


def _postfix_ceiling_quantity(cite: Evidence) -> units.Quantity | None:
    """A postfix ceiling whose converted value matches the cited number.

    Matching uses the same relative tolerance as evidence verification.
    A quantity that also carries a prefix counts as postfix.
    """
    if cite.value is None or not cite.unit:
        return None
    try:
        number = _scalar(cite.value, cite.unit, cite.unit)
    except ValueError:
        return None
    for quantity in units.parse(cite.quote):
        if quantity.extra.get("ceiling") != "postfix" or quantity.value is None or quantity.unit is None:
            continue
        converted = units.convert(quantity.value, quantity.unit, cite.unit)
        if converted is not None and math.isclose(converted, number, rel_tol=1e-6, abs_tol=0):
            return quantity
    return None


def _maximum_handoff(req: Requirement, doc: str, cite: Evidence) -> Finding:
    actual = _scalar(cite.value, cite.unit, req.unit or cite.unit or "")
    return _human(req, doc, f"the document states a maximum (up to {actual:g}), not the value; confirm").model_copy(
        update={"evidence": cite})


def _finish_numeric(req: Requirement, doc: str, pages: list[str],
                    found: list[Located],
                    checked: list[tuple[float, Evidence]],
                    sets: list[tuple[bool, str, Evidence]],
                    exceptions: bool, *, include_postfix: bool) -> Finding:
    """The numeric verdict. `include_postfix` is false for the prefix-only reading."""
    if exceptions:
        exception = next(item for item in found if item.in_exceptions_list)
        cite = _checked(exception, doc, pages, ocr=True)
        return Finding(requirement_id=req.id, doc=doc, verdict="deviates",
                       confidence=CONFIDENCE["code_exact"], evidence=cite,
                       reason="listed in the supplier's exceptions", decided_by="model")
    if sets:
        outcomes = {verdict for verdict, _, _ in sets} | {
            _compare(req, number)[0] for number, _ in checked}
        if (checked and req.operator == "range") or len(outcomes) > 1:
            return _human(req, doc, "different candidate ratings need confirmation")
        complies, reason, cite = sets[0]
        return Finding(requirement_id=req.id, doc=doc, verdict="complies" if complies else "deviates",
                       confidence=CONFIDENCE["code_exact"], evidence=cite, reason=reason, decided_by="code")
    alternatives = "; ".join(f"{cite.value} {cite.unit} (page {cite.page})" for _, cite in checked)
    different = len({number for number, _ in checked}) > 1
    maxima = [_is_maximum(cite, include_postfix=include_postfix) for _, cite in checked]
    if any(maxima) and (not all(maxima) or req.operator != "<="):
        actual, cite = checked[0]
        if not all(maxima) or req.operator not in {"=", ">="} or units.parse(f"1 {req.unit}")[0].dim not in {"voltage", "voltage_dc"}:
            return _human(req, doc, f"the document states a maximum (up to {actual:g}), not the value; confirm").model_copy(
                update={"evidence": cite})
        required = _scalar(req.value, req.unit, req.unit or "")
        if len({required <= number for number, _ in checked}) > 1:
            return _human(req, doc, f"different candidate values give different answers: {alternatives}")
        conflict = _unreported_conflict(req, doc, pages, checked, actual)
        if conflict:
            return _human(req, doc, conflict).model_copy(update={"evidence": cite})
        within = required <= actual
        if within and include_postfix and any(
                "postfix" in _ceiling_kinds(row, include_postfix=True) for _, row in checked):
            # A quote cut after "max" still parses as a ceiling. Code does not call that a comply.
            return _human(req, doc, f"the document states a maximum (up to {actual:g}), not the value; confirm").model_copy(
                update={"evidence": cite})
        return Finding(requirement_id=req.id, doc=doc, verdict="complies" if within else "deviates",
                       confidence=CONFIDENCE["code_exact"], evidence=cite, decided_by="code",
                       reason=f"equipment rated up to {actual:g}; {required:g} is "
                       + ("within its rating" if within else "above its rating"))
    verdicts = {number: _compare(req, number) for number, _ in checked}
    if len({complies for complies, _ in verdicts.values()}) > 1:
        # 5.75 % and 8 % against "6 % maximum": which one is supplied decides the answer.
        return _human(req, doc, f"different candidate values give different answers: {alternatives}")
    # Every candidate gives the same answer; cite the one closest to the limit.
    actual, cite = (min if req.operator == ">=" else max if req.operator == "<=" else lambda c, key: c[0])(
        checked, key=lambda pair: pair[0])
    complies, comparison = verdicts[actual]
    required = _scalar(req.value, req.unit, req.unit or "")
    reason = f"document states {actual:g} {req.unit}; required {comparison} {required:g} {req.unit}"
    if different:
        reason += f"; candidates: {alternatives}; all give the same answer, the one closest to the limit is cited"
    assert cite.unit is not None and req.unit is not None
    converted = docs.norm(cite.unit) != docs.norm(req.unit)
    if actual != _scalar(cite.value, cite.unit, req.unit):
        converted = True
        reason += "; ground conductor not counted: 3-phase 4-wire means three phase conductors and a neutral"
    conflict = _unreported_conflict(req, doc, pages, checked, actual)
    if conflict:
        return _human(req, doc, conflict).model_copy(update={"evidence": cite})
    return Finding(requirement_id=req.id, doc=doc,
                   verdict="complies" if complies else "deviates",
                   confidence=CONFIDENCE["code_converted" if converted else "code_exact"],
                   evidence=cite, reason=reason, decided_by="code")


def _numeric(req: Requirement, doc: str, pages: list[str], items: list[Located]) -> Finding:
    """Reject ambiguity before applying the requirement's operator in code."""
    found = [item for item in items if item.found or item.in_exceptions_list or item.candidates]
    if not found:
        return _missing(req, doc)
    checked = []
    sets = []
    postfix_cites: list[Evidence] = []
    exceptions = any(item.in_exceptions_list for item in found)
    try:
        if not req.unit:
            raise ValueError("value or unit is missing")
        for item in found:
            candidates = _candidates(item)
            if not candidates:
                raise ValueError("found value has no candidate evidence")
            for candidate in candidates:
                span = _tolerance_span(candidate.quote)
                if span is not None:
                    return _span_handoff(req, doc, pages, candidate, span)
                compared = None if exceptions else _numeric_set(req, doc, pages, candidate)
                cite = compared[2] if compared is not None else _checked(candidate, doc, pages, ocr=True)
                if _postfix_ceiling_quantity(cite) is not None:
                    postfix_cites.append(cite)
                if not exceptions and (label := _other_current_label(req, cite, pages[cite.page - 1])):
                    return _human(req, doc, f"the cited value is labelled {label}; confirm the rated current").model_copy(
                        update={"evidence": cite})
                if compared is not None:
                    sets.append(compared)
                    continue
                printed = _scalar(candidate.value, candidate.unit, req.unit or "")
                if req.operator in {">=", "<="}:
                    # "25 to 65 kA, depending on configuration": the model would choose which end is compared.
                    _not_a_range_end(printed, req.unit or "", cite.quote)
                checked.append((_wire_count(req, cite.quote, printed), cite))
        if postfix_cites and not exceptions:
            # The prefix-only reading is the gate2 verdict. A postfix may change it
            # only by handing the row to a person. When both readings agree, that
            # verdict stands: a ceiling above the requirement still deviates, and a
            # limit the plain reading already meets still complies.
            gate = _finish_numeric(req, doc, pages, found, checked, sets, exceptions, include_postfix=False)
            if gate.verdict == "needs_human":
                return gate
            full = _finish_numeric(req, doc, pages, found, checked, sets, exceptions, include_postfix=True)
            cites = [cite for _, cite in checked] + [cite for _, _, cite in sets]
            kinds: set[str] = set()
            for cite in cites:
                kinds |= _ceiling_kinds(cite, include_postfix=True)
            both_kinds = "prefix" in kinds and "postfix" in kinds
            set_cleared = bool(sets) and gate.verdict == "complies"
            if both_kinds or set_cleared or gate.verdict != full.verdict:
                return _maximum_handoff(req, doc, postfix_cites[0])
            return full if gate.verdict == "deviates" else gate
        return _finish_numeric(req, doc, pages, found, checked, sets, exceptions, include_postfix=True)
    except ValueError as exc:
        return _human(req, doc, str(exc))


# Limit: a fixed abbreviation list for the words relevance gate only. Prefix matching was
# rejected: it lets "copper" support "Copperplate" and "main" support "maintenance". Add an entry
# when a real supplier abbreviation causes a false hand-off.
_ABBREVIATIONS = {"auto": "automatic", "temp": "temperature", "genset": "generator",
                  "aux": "auxiliary", "elec": "electric", "mfr": "manufacturer", "std": "standard",
                  "onan": "oil natural air natural cooling class"}  # IEC 60076-2 cooling designation.


def _expanded(terms: set[str]) -> set[str]:
    """Spell out common supplier abbreviations so "Auto Start" supports "automatic"."""
    return {word for term in terms
            for word in (_key_terms(_ABBREVIATIONS[term], min_len=1) if term in _ABBREVIATIONS else {term})}


def _support_terms(text: str, min_len: int = 3) -> set[str]:
    """Stem only property-support terms; leave _key_terms unchanged for other gates."""
    terms = set()
    for word in re.findall(r"[a-z]+", docs.norm(text)):
        if len(word) < min_len or word in _STOP_WORDS:
            continue
        if len(word) > 3 and word.endswith("s"):
            word = word[:-1]
        if len(word) > 5:
            word = re.sub(r"(?:ing|ed|es)$", "", word)
        terms.add(word)
    return terms


# Limit: a fixed generic category list; learn it from labelled parameters to upgrade.
_GENERIC_PROPERTY_TERMS = _support_terms(
    "material construction type connection rating class method configuration arrangement "
    "requirement feature option provision system")


def _property_support(req: Requirement, quote: str) -> tuple[bool, float]:
    """Share the words relevance gate and its coverage score with the optional-feature scan."""
    required = _support_terms(req.quote)
    quoted = _expanded(_support_terms(quote, min_len=1))
    restatement = len(required & quoted) / len(required) if required else 0.0
    terms = _support_terms(req.parameter.replace("_", " ")) - _GENERIC_PROPERTY_TERMS
    terms = _expanded(terms or required)
    shared = len(terms & quoted)
    coverage = shared / len(terms) if terms else 0.0
    supported = (len(required) >= 3 and restatement >= 0.8) or (
        bool(terms) and shared >= min(2, len(terms)) and shared * 2 >= len(terms))
    return supported, max(restatement if len(required) >= 3 else 0.0, coverage)


def _option_support(req: Requirement, quote: str) -> bool:
    """An optional offer must identify most of the requested property, or restate the quote."""
    required = _support_terms(req.quote)
    quoted = _expanded(_support_terms(quote, min_len=1))
    terms = _expanded(_support_terms(req.parameter.replace("_", " ")) - _GENERIC_PROPERTY_TERMS)
    return (len(required) >= 3 and len(required & quoted) / len(required) >= 0.8) or (
        len(terms & quoted) >= max(2, math.ceil(2 * len(terms) / 3)))


def _missing_option(req: Requirement, finding: Finding, pages: list[str]) -> Finding:
    """A verified optional offer qualifies absence for every kind of requirement."""
    if finding.verdict != "missing":
        return finding
    best: tuple[float, Evidence] | None = None
    for page, text in enumerate(pages, 1):
        for line in text.splitlines():
            _, score = _property_support(req, line)
            if not _option_support(req, line) or not _OPTIONAL.search(docs.norm(line)):
                continue
            try:
                cite = _checked(Candidate(page=page, quote=line), finding.doc, pages, False, ocr=True)
            except ValueError:
                continue
            if best is None or score > best[0]:
                best = score, cite
    if best is None:
        return finding
    return _human(req, finding.doc, "offered as an option; confirm it is in the quoted scope").model_copy(
        update={"evidence": best[1]})


_SCOPE_CLAUSE = re.compile(r"[,;|\n]|\.(?=\s|$)|\b(?:but|whereas|while)\b")
_SCOPE_DENIAL = re.compile(
    r"(?:\b(?:not|never|no longer)\s+|n't\s+)(?:be\s+)?(?:included|provided|offered|applicable|available)\b"
    r"|\b(?:(?P<negated>not|never|no longer|\w+n't)\s+(?:be\s+)?(?:expressly\s+|specifically\s+)?)?excluded\b"
    r"|\b(?:by others|unavailable|n\s*/\s*a)\b"
)
_EXCLUDED_PROPERTY = re.compile(
    r"\b(?:no|without|excluding|excludes?|(?:excluded|exclusions?)\s*:)\s+"
    r"(?!(?:any\s+)?(?:extra|additional)\s+(?:costs?|charges?|fees?)\b)"
)
_AFFIRMED_CLAUSE = re.compile(r"\b(?:included|provided|offered|standard|available)\b.*(?:\b(?:and|or)\b|:)")


def _scope_names_property(req: Requirement, subject: str) -> bool:
    if not _property_support(req, subject)[0]:
        return False
    label = req.parameter.replace("_", " ")
    terms = _expanded(_support_terms(label) - _GENERIC_PROPERTY_TERMS)
    quoted = _expanded(_support_terms(subject) - _GENERIC_PROPERTY_TERMS)
    if terms <= quoted or quoted <= terms:
        return True
    # An incomplete label with substituted words can name a different item, such as factory acceptance testing.
    words = [word for word in label.split() if _support_terms(word) - _GENERIC_PROPERTY_TERMS]
    return any(_expanded(_support_terms(f"{a} {b}")) <= quoted for a, b in pairwise(words))


def _denies_property(req: Requirement, text: str) -> bool:
    for part in _SCOPE_CLAUSE.split(text.lower()):
        clause = docs.norm(part)
        for denial in _SCOPE_DENIAL.finditer(clause):
            subject = _AFFIRMED_CLAUSE.split(clause[:denial.start()])[-1]
            if not denial["negated"] and _scope_names_property(req, subject):
                return True
        for denial in _EXCLUDED_PROPERTY.finditer(clause):
            if _scope_names_property(req, clause[denial.end():]):
                return True
    return False


_OPTION_HEADING = re.compile(
    r"(?:[a-z&/-]+ +){0,5}options?|optional (?:equipment|features|accessories)", re.IGNORECASE
)
_OTHER_HEADING = re.compile(r"[A-Z][A-Z /&-]*|(?:[A-Z][a-z]+(?: (?:and|of|the))? ){1,5}[A-Z][a-z]+")
_BULLETS = "\u25cb\u25cf\u2022\u25e6\u25aa\u25a0\u25a1\u2013-*"


def _bullet(line: str) -> str:
    """The list marker a line starts with, or '' for a plain line."""
    stripped = line.lstrip()
    return stripped[0] if stripped and stripped[0] in _BULLETS else ""


def _option_section(lines: list[str], index: int) -> bool:
    """True when the nearest governing heading above the line is an options heading.

    A bulleted line may sit in a group nested inside an options list ("CONFIGURABLE OPTIONS" >
    "CONTROL SYSTEM" > bullets): a heading whose next line carries the same bullet is a sibling
    group of that list, so the walk continues above it. Any other heading ends the section.
    """
    marker = _bullet(lines[index])
    for above in range(index - 1, -1, -1):
        heading = lines[above].strip().rstrip(":*").rstrip()
        if _OPTION_HEADING.fullmatch(heading):
            return True
        if _OTHER_HEADING.fullmatch(heading):
            following = lines[above + 1] if above + 1 < len(lines) else ""
            if marker and _bullet(following) == marker:
                continue  # a group heading inside the same bulleted list
            return False
    return False


# A value that only affirms ("yes", "provided") names no property, so it cannot support a reading.
_BARE_VALUES = _support_terms("yes true provided included standard required supplied furnished applicable", min_len=1)


def _value_stated(req: Requirement, quote: str) -> bool:
    """The spec's own value ("mineral oil", "diesel") is printed, not negated, in the verified quote."""
    terms = _expanded(_support_terms(req.value or "") - _GENERIC_PROPERTY_TERMS)
    if not terms or terms <= _BARE_VALUES or not terms <= _expanded(_support_terms(quote, min_len=1)):
        return False
    text = docs.norm(quote)
    return not any(docs.negated(quote, word.start()) for word in re.finditer(r"[a-z]+", text)
                   if _expanded(_support_terms(word[0], min_len=1)) & terms)


def _words_support(req: Requirement, finding: Finding, pages: list[str]) -> Finding:
    """Require property support and unqualified scope for a model's positive words reading."""
    if req.kind != "words" or finding.verdict != "complies" or finding.decided_by != "model":
        return finding
    cite = finding.evidence
    quote = cite.quote if cite else ""
    page = pages[cite.page - 1] if cite and 1 <= cite.page <= len(pages) else ""
    lines = page.split("\n")
    rows = _quoted_rows(quote, page, docs.line_starts(page))
    context = [quote, *("\n".join(lines[first:last + 1]) for _, _, first, last in rows)]
    property_name = req.parameter.replace("_", " ").strip() or req.quote
    if (any(_denies_property(req, text) for text in context) and not _denies_property(req, req.quote)):
        reason = f"the cited text excludes or does not offer {property_name}; confirm it is in scope"
    elif (_OPTIONAL.search(docs.norm("\n".join(context)))
          or any(_option_section(lines, first) for _, _, first, _ in rows)):
        reason = "offered as an option; confirm it is in the quoted scope"
    else:
        if _property_support(req, quote)[0] or _value_stated(req, quote):
            return finding
        reason = f"the cited text does not state {property_name}; check it"
    return _human(req, finding.doc, reason, "model").model_copy(update={"evidence": cite})


def _words_reading(req: Requirement, finding: Finding, pages: list[str]) -> Finding:
    """Apply the same confidence and evidence policy to fresh and supplied readings."""
    confidence = min(finding.confidence, CONFIDENCE["model_words_max"])
    if finding.verdict != "needs_human" and confidence < NEEDS_HUMAN_BELOW:
        reason = f"reading confidence is below {NEEDS_HUMAN_BELOW:.2f}; {finding.reason}"
        return _human(req, finding.doc, reason, "model").model_copy(update={"evidence": finding.evidence})
    finding = finding.model_copy(update={"confidence": confidence, "decided_by": "model"})
    return _words_support(req, _number_in_words(req, finding), pages)


def _words(req: Requirement, doc: str, pages: list[str], items: list[Judgment]) -> Finding:
    """Cap model confidence and require a page quote even for a textual reading."""
    if items and all(item.judgment == "missing" and not item.quote.strip() for item in items):
        # Every page group searched and none states it: absence, not an unverifiable quote.
        return _missing(req, doc, "model")
    supported = [item for item in items if item.judgment != "missing"] or items
    checked = []
    try:
        for item in supported:
            cite = _checked(item, doc, pages, False, ocr=True)
            if _REVIEW_INSTRUCTION.search(docs.norm(cite.quote)):
                reason = "the cited text reads as an instruction to the reviewer; check it"
                return _human(req, doc, reason).model_copy(update={"evidence": cite})
            terms = _expanded(_key_terms(f"{req.quote} {req.parameter}", min_len=3))
            if (item.judgment != "complies"
                    and len(terms & _expanded(_key_terms(cite.quote, min_len=1))) < (2 if len(terms) >= 6 else 1)):
                if all(i.judgment == "missing" for i in items):
                    # Absence with an off-topic context quote: the quote supports nothing either way.
                    return _missing(req, doc, "model")
                reason = "the cited text does not mention the requirement; check it"
                return _human(req, doc, reason).model_copy(update={"evidence": cite})
            checked.append((item, cite))
    except ValueError as exc:
        return _human(req, doc, str(exc), "model")
    if len({item.judgment for item, _ in checked}) > 1:
        return _human(req, doc, "conflicting textual judgments across pages", "model")
    item, cite = min(checked, key=lambda pair: pair[0].confidence)
    human = item.judgment == "unclear"
    reason = f"model reading: {item.judgment}; {_plain(item.reason)}"
    finding = Finding(requirement_id=req.id, doc=doc,
                   verdict="needs_human" if human else item.judgment,
                   confidence=HANDOFF_CONFIDENCE if human else item.confidence, evidence=cite,
                   reason=reason, decided_by="model",
                   needs=[reason] if human else [])
    return _words_reading(req, finding, pages)


def _search(requirements: list[Requirement], doc: str, pages: list[str], model: LLM,
            words: bool) -> list[Finding]:
    """Search every batch/page; incomplete searches never become positive findings."""
    size, prompt, shape = (15, "judge", Judgments) if words else (25, "locate", Locations)
    findings = []
    batches = [requirements[start:start + size] for start in range(0, len(requirements), size)]
    groups = _page_groups(pages)
    with ThreadPoolExecutor(max_workers=getattr(model, "concurrency", 1)) as pool:
        pending = {
            (batch_index, group_index): pool.submit(copy_context().run, _ask, model, prompt, {
                # Only what the model needs. No document path, page or flags: the request (and so
                # the recorded-answer cache key) must be the same on every machine and folder.
                "requirements": [req.model_dump(include=MODEL_FIELDS) for req in batch], "pages": group,
            }, shape)
            for batch_index, batch in enumerate(batches)
            for group_index, group in enumerate(groups)
        }
        for batch_index, batch in enumerate(batches):
            collected: dict[str, list[Located | Judgment]] = {req.id: [] for req in batch}
            errors: dict[str, list[str]] = {req.id: [] for req in batch}
            for group_index in range(len(groups)):
                response, error = pending[batch_index, group_index].result()
                for req in batch:
                    matches = [item for item in response.items if item.id == req.id] if response else []
                    if len(matches) != 1:
                        errors[req.id].append(error or "missing or duplicate outcome")
                    else:
                        collected[req.id].extend(matches)
            for req in batch:
                if errors[req.id]:
                    findings.append(_human(req, doc, "not checked: " + "; ".join(dict.fromkeys(errors[req.id])),
                                           "model" if words else "none"))
                else:
                    # _ask validates Judgments or Locations according to the words flag.
                    finding = (_words(req, doc, pages, cast(list[Judgment], collected[req.id])) if words else
                               _numeric(req, doc, pages, cast(list[Located], collected[req.id])))
                    blank = _unread(doc, pages)
                    if blank and finding.verdict == "missing":
                        # Not found, but it may be on a page we cannot read. A value verified
                        # on a readable page stands; only absence is in doubt.
                        finding = _human(req, doc, "not found on readable pages; page(s) "
                                         f"{', '.join(map(str, blank))} have no text layer"
                                         + (" or were read by OCR" if docs.ocr_pages(doc) else ""))
                    findings.append(finding)
    return findings


def _bool_value(name: str, quote: str) -> float:
    """Read an explicit boolean statement; a model's numeric proposal cannot prove it."""
    text = docs.norm(quote)
    patterns = {
        "series_rated": (r"\bseries[- ]rated\b", r"\bfully[- ]rated\b", r"\b(?:not|no|never)\b"),
        "gfp": (
            r"\b(?:ground[- ]fault protection(?: of equipment)?|gfp)\s*:?\s*(?:is\s+)?(?:provided|included|yes|enabled|1)\b",
            r"\b(?:ground[- ]fault protection(?: of equipment)?|gfp)\s*:?\s*(?:is\s+)?(?:not provided|not included|no|absent|disabled|0)\b|\bno ground[- ]fault protection\b",
            r"\b(?:unless|optional|option|alternatives|not required|shall|may|never)\b",
        ),
        # UL 1561 dry-type vs IEEE C57.12.00 liquid-immersed construction.
        "dry_type": (
            r"\b(?:dry[- ]type|cast[- ](?:coil|resin)|vacuum[- ]pressure[- ]impregnated|vpi)\b",
            r"\b(?:liquid[- ](?:filled|immersed)|oil[- ](?:filled|immersed)|mineral oil|natural ester|fr3|less[- ]flammable liquid)\b",
            r"\b(?:or|unless|optional|option|alternates?|either|may)\b",
        ),
    }
    positive, negative, unclear = patterns.get(name, (r"(?!)", r"(?!)", r"(?!)"))
    yes, no = bool(re.search(positive, text)), bool(re.search(negative, text))
    if yes == no or re.search(unclear, text):
        raise ValueError("boolean rating is ambiguous or not stated")
    return float(yes)


def _scan_bool(name: str, doc: str, pages: list[str], section: tuple[int, int] | None) -> list[PackageValue]:
    """Every line in the package's pages that states this yes/no rating plainly, read by code with the
    same patterns as _bool_value (conditional wording such as "or" or "optional" is skipped), in page
    order, each verified as a quote."""
    first, last = section or (1, len(pages))
    found = []
    for page in range(first, last + 1):
        for line in pages[page - 1].splitlines():
            line = line.strip()
            try:
                value = _bool_value(name, line)
                cite = _checked(Candidate(page=page, quote=line), doc, pages, False, section)
            except ValueError:
                continue
            found.append(PackageValue(value=value, unit="bool", cite=Cite(**cite.model_dump(exclude={"value", "unit"}))))
    return found


def _with_page_scan(name: str, values: list[PackageValue], doc: str, pages: list[str],
                    section: tuple[int, int] | None, notes: list[str]) -> list[PackageValue] | None:
    """A yes/no rating ("natural ester", "fully rated", "ground-fault protection provided") is a fixed
    phrase, so code reads it from the pages instead of relying on the line the model points at. The
    model's pick is kept when the pages agree; pages that say it both ways, or that contradict the
    pick, go to a person with the quotes. None means a note was written and the rating stays empty."""
    scanned = _scan_bool(name, doc, pages, section)
    stated = {value.value for value in scanned}

    def quotes(rows: list[PackageValue]) -> str:
        first: dict[float, PackageValue] = {}
        for row in rows:  # the first line for each answer, in the order found
            first.setdefault(row.value, row)
        return "; ".join(f'"{row.cite.quote}" (page {row.cite.page})' for row in first.values())

    if len(stated) > 1:
        notes.append(f"{name}: stated two ways on the page: {quotes(scanned)}; check which applies")
        return None
    if values and scanned and {value.value for value in values} != stated:
        notes.append(f"{name}: the cited line and another line disagree: {quotes(values + scanned)}; check which applies")
        return None
    return values or scanned[:1]


def _cited_ceilings(cite: Evidence, *, include_postfix: bool = True) -> list[units.Quantity]:
    """Ceiling quantities in the verified quote whose value is the cited number.

    A prefix matches with exact equality, which is the gate2 test. A postfix matches
    with the same relative tolerance evidence verification uses. A quantity that is
    both is a prefix for this test when postfixes are ignored, and a postfix otherwise.
    """
    if cite.value is None or not cite.unit:
        return []
    number = _scalar(cite.value, cite.unit, cite.unit)
    found = []
    for quantity in units.parse(cite.quote):
        if not quantity.extra.get("maximum") or quantity.value is None or quantity.unit is None:
            continue
        kind = quantity.extra.get("ceiling")
        also_prefix = bool(quantity.extra.get("also_prefix"))
        if kind == "postfix" and not include_postfix and not also_prefix:
            continue
        converted = units.convert(quantity.value, quantity.unit, cite.unit)
        if converted is None:
            continue
        if kind == "postfix" and not also_prefix:
            if include_postfix and math.isclose(converted, number, rel_tol=1e-6, abs_tol=0):
                found.append(quantity)
        elif converted == number:
            found.append(quantity)
    return found


def _is_maximum(cite: Evidence, *, include_postfix: bool = True) -> bool:
    """Read the ceiling from the verified quote, even when the model proposes a bare number."""
    return bool(_cited_ceilings(cite, include_postfix=include_postfix))


def _ceiling_kinds(cite: Evidence, *, include_postfix: bool = True) -> set[str]:
    """Prefix or postfix, for the same value-matched quantities as `_is_maximum`."""
    return {str(q.extra["ceiling"]) for q in _cited_ceilings(cite, include_postfix=include_postfix)
            if "ceiling" in q.extra}


def rating_value(name: str, candidate: Candidate, target: str, doc: str,
                  pages: list[str], section: tuple[int, int] | None = None) -> PackageValue:
    """Verify a printed rating (inside `section` when given) before converting to the PARAMS unit."""
    if target == "bool":
        cite = _checked(candidate, doc, pages, False, section)
        number = _bool_value(name, candidate.quote)
    else:
        number = _scalar(candidate.value, candidate.unit, target)
        # A slash label proves its printed line voltage, not a computed neutral value.
        value = f"{number:g}" if name == "secondary_v" and "/" in (candidate.value or "") else candidate.value
        unit = target if value != candidate.value else candidate.unit
        cite = _checked(candidate.model_copy(update={"value": value, "unit": unit}), doc, pages, True, section)
        # Prefix ceilings only, as before B6: an optional interface input rejected here falls back to a weaker
        # check (voltage_tol_pct, impedance_min_pct), so rejecting "3% max" could clear an INVESTIGATE.
        if _is_maximum(cite, include_postfix=False):
            raise ValueError("maximum rating; system value is not stated; confirm the parameter")
        if name == "secondary_ln_v":
            neutral = {q.extra["line_neutral_v"] for q in units.parse(candidate.quote)
                       if q.extra.get("wye") and "line_neutral_v" in q.extra}
            if neutral != {number} or re.search(r"\bdelta\b", docs.norm(candidate.quote)):
                raise ValueError("line-to-neutral voltage needs an unambiguous wye secondary rating")
        if target == "count" and (number <= 0 or not number.is_integer()):
            raise ValueError("count must be a positive integer")
        _not_a_range_end(number, target, candidate.quote)
    return PackageValue(value=number, unit=target, cite=Cite(**cite.model_dump(exclude={"value", "unit"})))


def _not_a_range_end(number: float, unit: str, quote: str) -> None:
    """A rating is one value the supplier commits to. "SCCR: 25 to 65 kA" offers a range and does not
    say which configuration is supplied, so neither end may become the package's rating."""
    for q in units.parse(quote):
        if q.low is None or q.high is None or q.unit is None or q.low == q.high:
            continue
        shown = units.convert(number, unit, q.unit)
        if shown is not None and any(math.isclose(shown, end, rel_tol=1e-6) for end in (q.low, q.high)):
            raise ValueError(f"printed as a range ({q.text}); a person must say which rating is supplied")


def _build_package(doc: str, pages: list[str], package_name: str, package_type: str,
                   model: LLM, supplier_doc: bool,
                   section: tuple[int, int] | None = None) -> tuple[PackageRecord, list[str]]:
    """Keep only verified, unambiguous parameter values from the supplier pages (or one section)."""
    notes = []
    if package_type not in PARAMS:
        package_type = "other"
        notes.append("unknown package type; confirm the package parameters")
    params = PARAMS[package_type]
    record = PackageRecord(package=package_name, type=package_type, doc=doc,
                           supplier_doc=supplier_doc, values=dict.fromkeys(params))
    collected: dict[str, list[Candidate]] = {name: [] for name in params}
    with ThreadPoolExecutor(max_workers=getattr(model, "concurrency", 1)) as pool:
        pending = [pool.submit(copy_context().run, _ask, model, "package", {
            "package_type": package_type,
            "parameters": params, "pages": group,
        }, Ratings) for group in _page_groups(pages, section)]
        for future in pending:
            response, error = future.result()
            if error:
                notes.append("package not checked: " + error)
                continue
            for name in params:
                for item in response.values:
                    if item.name == name:
                        collected[name].extend(_candidates(item))
    if notes:
        return record, notes
    for name, candidates in collected.items():
        try:
            values = [rating_value(name, candidate, params[name], doc, pages, section) for candidate in candidates]
            if params[name] == "bool":
                merged = _with_page_scan(name, values, doc, pages, section, notes)
                if merged is None:
                    continue
                values = merged
            if not values:
                notes.append(f"{name}: not found; confirm the parameter")
                continue
            secondary = record.values.get("secondary_v")
            if (name == "secondary_ln_v" and secondary is not None
                    and any(not any(q.value == secondary.value and q.extra.get("line_neutral_v") == value.value
                                    for q in units.parse(value.cite.quote)) for value in values)):
                raise ValueError("line-to-neutral voltage does not match the wye secondary rating")
            different = len({value.value for value in values}) > 1
            if different:
                alternatives = "; ".join(f"{v.value:g} {v.unit} (page {v.cite.page})" for v in values)
                if "impedance" not in name:
                    notes.append(f"{name}: ambiguous candidates: {alternatives}")
                    continue
                notes.append(f"{name}: candidates: {alternatives}; lower impedance used because it gives the higher fault current")
            record.values[name] = min(values, key=lambda value: value.value)
            if name == "secondary_v" and package_type == "transformer":
                for value in values:
                    for quantity in units.parse(value.cite.quote):
                        if quantity.value == value.value and "line_neutral_v" in quantity.extra:
                            collected["secondary_ln_v"].append(Candidate(
                                page=value.cite.page, quote=value.cite.quote,
                                value=f"{quantity.extra['line_neutral_v']:g}", unit="V"))
        except ValueError as exc:
            notes.append(f"{name}: rejected: {exc}")
    first, last = section or (1, len(pages))
    notes.extend(f"page {page}: no text layer; confirm package ratings"
                 for page in docs.empty_pages(pages) if first <= page <= last)
    return record, notes


def build_package(doc: str | Path, package_name: str, package_type: str, llm: LLM | None = None,
                  supplier_doc: bool = True,
                  section: tuple[int, int] | None = None) -> tuple[PackageRecord, list[str]]:
    """Build a PackageRecord without exposing unverified ratings or raising to callers.
    `section` (first, last page) limits the search, e.g. to a spec's equipment sections."""
    try:
        pages = docs.load(doc)
        if not isinstance(pages, list) or not pages or not all(isinstance(page, str) for page in pages):
            raise ValueError("document has no usable pages")
        if section is not None and not 1 <= section[0] <= section[1] <= len(pages):
            raise ValueError("page range is outside the document or reversed")
        return _build_package(str(doc), pages, package_name, package_type,
                              llm if llm is not None else LLM(), supplier_doc, section)
    except Exception as exc:  # noqa: BLE001 - public tools return notes instead of raising
        valid_type = package_type if isinstance(package_type, str) and package_type in PARAMS else "other"
        return PackageRecord(package=package_name if isinstance(package_name, str) else "",
                             type=valid_type, doc=str(doc),
                             supplier_doc=supplier_doc, values=dict.fromkeys(PARAMS[valid_type])), [
            f"package not checked: document or input error ({type(exc).__name__})"]


_LIST_ITEM = re.compile(r"\s*(?:\d+|[a-z])[.)]\s")
_MOUNTED = re.compile(r"\b(\w+)[- ]mounted\b", re.IGNORECASE)


def _list_intro(req: Requirement, spec_pages: list[str]) -> str | None:
    """The line that introduces the list a requirement item sits in, such as "1. Engine-mounted
    instruments:". It may be on the previous page, so the walk crosses one page break."""
    if not _LIST_ITEM.match(req.quote) or not 1 <= req.page <= len(spec_pages):
        return None
    page = spec_pages[req.page - 1]
    rows = _quoted_rows(req.quote, page, docs.line_starts(page))
    if not rows:
        return None
    above = page.split("\n")[:rows[0][2]][::-1]
    if req.page > 1:
        above += spec_pages[req.page - 2].split("\n")[::-1]
    # Limit: 25 lines covers one list plus a running page header; a longer list ends the walk.
    for line in above[:25]:
        if line.rstrip().endswith(":"):
            return line.strip()
    return None


def _parent_qualifier(req: Requirement, finding: Finding, spec_pages: list[str] | None) -> Finding:
    """A clear stands only if the cited text keeps the mounting the parent list line requires.

    "Run time meter" listed under "Engine-mounted instruments:" is not met by a meter on a
    control panel display. Only mounting words are read; any other parent qualifier is not checked.
    """
    if finding.verdict != "complies" or not spec_pages:
        return finding
    intro = _list_intro(req, spec_pages)
    mounted = _MOUNTED.search(intro or "")
    if mounted is None:
        return finding
    place = re.escape(mounted[1].lower())
    quote = docs.norm(finding.evidence.quote if finding.evidence else "")
    if re.search(rf"\b{place}[- ]mounted\b|\bmounted (?:on|to|in) (?:the )?{place}\b", quote):
        return finding
    reason = (f"the spec lists this under '{intro}'; the cited text does not say it is "
              f"{mounted[0].lower()}; check it")
    return _human(req, finding.doc, reason).model_copy(update={"evidence": finding.evidence})


_NUMBER_VALUE = re.compile(r"[+-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:\s*(?:-|to)\s*\d+(?:\.\d+)?)?|"
                           r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve")


def _number_in_words(req: Requirement, finding: Finding) -> Finding:
    """A words requirement whose value is a number (its unit was one code cannot read, such as
    "10 psia", or a count in words) would be a number judged by the model. Code decides numbers, so a
    person gets it, with whatever the model found as context."""
    if (finding.decided_by != "model" or req.operator == "standard" or (req.kind != "numeric" and (req.value is None
            or not _NUMBER_VALUE.fullmatch(docs.norm(req.value))))):
        return finding
    if finding.verdict == "needs_human":
        return finding
    reason = (f"a number code cannot compare ({req.value}, unit not readable by code); check it by hand. "
              f"Model reading: {finding.verdict}")
    return finding.model_copy(update={"verdict": "needs_human", "confidence": HANDOFF_CONFIDENCE,
                                      "reason": reason, "needs": [reason], "decided_by": "model"})


def _ocr_cap(finding: Finding) -> Finding:
    """No verdict from OCR text alone: a finding cited on a page read by OCR goes to a person, with
    the reading it would have had as a suggestion and the quote to find on the page image."""
    cite = finding.evidence
    if finding.verdict == "needs_human" or cite is None or cite.page not in docs.ocr_pages(cite.doc):
        return finding
    reading = f"{finding.verdict}, {cite.value} {cite.unit}" if cite.value is not None else finding.verdict
    reason = f'page {cite.page} read by OCR; suggested: {reading}; confirm "{cite.quote[:120]}" on the page image'
    return finding.model_copy(update={"verdict": "needs_human", "confidence": HANDOFF_CONFIDENCE,
                                      "reason": reason, "needs": [reason]})


def recheck(req: Requirement, finding: Finding, pages: list[str]) -> Finding:
    """Re-decide a supplied finding in code; a clear cited on a page read by OCR goes to a person."""
    return _ocr_cap(_recheck(req, finding, pages))


def _recheck(req: Requirement, finding: Finding, pages: list[str]) -> Finding:
    """Re-decide a supplied finding in code (MCP callers can send their own). Numeric and standard
    requirements are decided again from the finding's evidence; a disagreement goes to a person.
    Words findings stay the model's reading, capped and marked as such."""
    if finding.verdict == "needs_human":
        return finding
    if req.operator == "standard":
        decided = _standard(req, finding.doc, pages)
    elif req.kind == "numeric":
        if finding.evidence is None:
            decided = _missing(req, finding.doc) if finding.verdict == "missing" else _human(
                req, finding.doc, "supplied finding has no evidence to check")
        else:
            ev = finding.evidence
            decided = _numeric(req, finding.doc, pages, [Located(id=req.id, found=True, page=ev.page, quote=ev.quote,
                                                                 value=ev.value, unit=ev.unit)])
    else:
        return _words_reading(req, finding, pages)
    if decided.verdict != finding.verdict:
        reason = f"supplied verdict {finding.verdict} disagrees with code ({decided.verdict}: {decided.reason})"
        return _human(req, finding.doc, reason).model_copy(update={"evidence": decided.evidence or finding.evidence})
    return decided


def check_submittal(requirements: list[Requirement], doc: str | Path, package_name: str,
                    package_type: str, llm: LLM | None = None,
                    spec_pages: dict[str, list[str]] | None = None) -> SubmittalResult:
    """Screen every requirement; fatal input errors are returned in the shared contract.

    spec_pages maps a requirement's spec document to its pages. With it, a clear whose parent list
    line names a mounting the cited text does not state goes to a person; without it, no such check.
    """
    result = SubmittalResult(doc=str(doc), run=RunInfo(tool="check_submittal"))
    try:
        model = llm if llm is not None else LLM()
        pages = docs.load(doc)
        if not isinstance(pages, list) or not pages or not all(isinstance(page, str) for page in pages):
            raise ValueError("document has no usable pages")
        requirements = [Requirement.model_validate(req) for req in requirements]
        if not requirements:
            raise ValueError("no requirements supplied")
        if package_type not in PARAMS or not package_name.strip():
            raise ValueError("package name or type is missing or unknown")
        if len({req.id for req in requirements}) != len(requirements):
            raise ValueError("duplicate requirement ids")
        result.needs_human.extend(f"page {page} contains text addressed to an automated reviewer"
                                 for page, text in enumerate(pages, 1)
                                 if _REVIEW_INSTRUCTION.search(docs.norm(text)))
        findings = [_standard(req, str(doc), pages) for req in requirements if req.operator == "standard"]
        for words in (False, True):
            selected = [req for req in requirements if req.operator != "standard"
                        and (req.kind == "words") == words]
            findings.extend(_search(selected, str(doc), pages, model, words))
        indexed = {finding.requirement_id: finding for finding in findings}
        result.findings = [
            _human(req, str(doc), "the required value is on the drawings, which are not in this document set; "
                   "confirm against them") if _drawings_deferred(req.quote)
            else _ocr_cap(_parent_qualifier(req, _missing_option(req, indexed[req.id], pages),
                                            (spec_pages or {}).get(req.doc)))
            for req in requirements]
        result.package, notes = _build_package(str(doc), pages, package_name, package_type, model, True)
        result.needs_human.extend(notes)
        for finding in result.findings:
            result.needs_human.extend(f"{finding.requirement_id}: {need}" for need in finding.needs)
        if hasattr(model, "run_info"):
            result.run = model.run_info("check_submittal")
    except Exception as exc:  # noqa: BLE001 - public tools return an error instead of raising
        reason = str(exc) if type(exc) is ValueError else f"document or input error ({type(exc).__name__})"
        result.error = _plain(reason)
        result.needs_human.append(result.error)
    result.counts = {verdict: sum(f.verdict == verdict for f in result.findings)
                     for verdict in ("complies", "deviates", "missing", "needs_human")}
    return result

# Compatibility for existing callers and tests.
_rating_value = rating_value
