"""Extract cited requirements and account for every source text unit.

Classify supplied text units, then verify and interpret proposals in code."""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from interlock import docs, evidence, units
from interlock.llm import LLM, NO_MODEL, OFFLINE_MISS
from interlock.paths import page_range
from interlock.schema import (
    CONFIDENCE,
    Cite,
    Coverage,
    ExtractResult,
    NotRequirement,
    Operator,
    Requirement,
    RunInfo,
)


class ProposedRequirement(BaseModel):
    """Untrusted model fields; none imply verified evidence."""

    quote: str
    parameter: str
    kind: Literal["numeric", "words"]
    operator: Operator
    value: str | None = None
    value_max: str | None = None
    unit: str | None = None
    standard: str | None = None
    package: str = ""


class ClassifiedUnit(BaseModel):
    id: str
    requirements: list[ProposedRequirement] = Field(default_factory=list)
    category: Literal["heading", "admin", "definition", "informational", "reference", "other"] | None = None


class ExtractionResponse(BaseModel):
    units: list[ClassifiedUnit]


@dataclass
class TextUnit:
    id: str
    page: int
    text: str


def _without_notes(pages: list[str]) -> tuple[list[str], bool]:
    """Remove paired UFGS note blocks, including blocks spanning pages."""
    inside = False
    cleaned = []
    for page in pages:
        lines = []
        for line in page.splitlines():
            if re.fullmatch(r"\s*\*{20,}\s*", line):
                inside = not inside
            elif not inside:
                lines.append(line)
        cleaned.append("\n".join(lines))
    return cleaned, inside


def _text_units(pages: list[str], first: int, last: int) -> list[TextUnit]:
    """Keep page ownership and recover newlines flattened by docs.sentences."""
    result: list[TextUnit] = []
    for page in range(first, last + 1):
        source = docs.dehyphen(pages[page - 1])
        sentences: list[str] = []
        for _, sentence in docs.sentences([source], min_len=1):
            # docs splits at colons; keep a table label with its following value.
            if sentences and sentences[-1].endswith(":"):
                sentences[-1] += " " + sentence
            else:
                sentences.append(sentence)
        for sentence in sentences:
            pieces = [sentence]
            if len(sentence) > 300:
                pattern = re.escape(sentence).replace(r"\ ", r"\s+")
                match = re.search(pattern, source)
                if match:
                    pieces = [line.strip() for line in match[0].splitlines() if line.strip()]
            for piece in pieces:
                result.append(TextUnit(f"U{len(result) + 1:03}", page, piece))
    return result


def _batches(items: list[TextUnit]) -> list[list[TextUnit]]:
    """Aim for forty units, splitting a page only if it exceeds forty itself."""
    batches: list[list[TextUnit]] = []
    current: list[TextUnit] = []
    for _, group in groupby(items, key=lambda item: item.page):
        page = list(group)
        if current and len(current) + len(page) > 40:
            batches.append(current)
            current = []
        if len(page) > 40:
            batches.extend(page[i:i + 40] for i in range(0, len(page), 40))
        else:
            current.extend(page)
    if current:
        batches.append(current)
    return batches


def _quantities(proposal: ProposedRequirement) -> list[units.Quantity]:
    """Parse the proposed quantity using the shared unit parser."""
    text = proposal.value or ""
    if proposal.value_max is not None:
        text += f" to {proposal.value_max}"
    parsed = units.parse(text)
    if proposal.unit and all(q.dim is None for q in parsed):
        # In prose a bare "in" is the preposition, so the parser ignores it; in a unit field it is
        # inches. Only the literal spelling: mm and ft are also stored in inches, and must keep theirs.
        bare_in = docs.norm(proposal.unit).rstrip(".") == "in"
        text = f"{text} {'inch' if bare_in else proposal.unit}"
        parsed = units.parse(text)
    elif not proposal.unit and len(parsed) == 1 and parsed[0].dim is None:
        # No unit from the model: use the quote's own printing of that exact number, if unique.
        number = parsed[0].extra.get("number")
        if number is None:
            # A word like "two" becomes numeric only if the quote also prints a recognised unit.
            number = units.parse(f"{text} count")[0].value

        def printed_number(q: units.Quantity) -> float | None:
            m = re.match(r"[+-]?\d[\d.,]*|\.\d+", q.text)
            return units.parse(m[0])[0].extra.get("number") if m else None

        printed = [q for q in units.parse(proposal.quote)
                   if q.dim and q.value is not None and printed_number(q) == number]
        if len(printed) == 1:
            return printed
    if len(parsed) == 1:
        single = units.parse_value(text)
        if single is not None:
            return [single]
    return parsed


def _format_number(value: float) -> str:
    """Keep full parsed precision without exponent notation in evidence values."""
    text = format(Decimal(str(value)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _comparable(quantity: units.Quantity) -> bool:
    return bool(quantity.unit and units.canonical_unit(quantity.unit) and (
        quantity.value is not None or
        (quantity.low is not None and quantity.high is not None)
    ))


def _quote_quantities(quote: str) -> list[units.Quantity]:
    """Translate a between/and spelling before using the shared range parser."""
    text = re.sub(r"\bbetween\s+([+-]?[\d.,]+)\s+and\s+([+-]?[\d.,]+)",
                  r"\1 to \2", quote, flags=re.IGNORECASE)
    return [q for q in units.parse(text) if _comparable(q)]


def _printed_in(value: str, quote: str) -> bool:
    """A proposed words value is printed in its quote as a whole token. A value that starts with a
    letter may follow a digit, as in "480Y/277 V" (wye) or "NEMA 3R"; it may not start inside a word
    ("Y" is not in "Yes"). A value that starts with a digit may not continue a number."""
    v = docs.norm(value)
    if not v:
        return False
    head = r"(?<![a-z])" if v[0].isalpha() else r"(?<![\w.,])"
    tail = r"(?![\w]|[.,]\d)"
    return re.search(head + re.escape(v) + tail, docs.norm(quote)) is not None


def _checked_value(cite: Cite, pages: list[str], value: float, unit: str, shown: str | None = None) -> bool:
    return not _value_problem(cite, pages, value, unit, shown)


def _value_problem(cite: Cite, pages: list[str], value: float, unit: str, shown: str | None = None) -> str:
    """Why the quote does not verify this quantity, or "" when it does. Keeps the evidence check's
    own reason ("check which column ..."), so the person sees what to look at. Between/and needs a
    separate cite for its bare lower bound.

    The value is checked in the unit it was printed in (`shown`, the proposal's own unit): a bare
    table cell "75" under a "mm" header is 75 mm, never 75 of the internal canonical unit."""
    if shown:
        converted = units.convert(value, unit, shown)
        if converted is not None:
            value, unit = round(converted, 9), shown
    check = evidence.check_cite(cite, pages, value=_format_number(value), unit=unit)
    if check.ok:
        return ""
    match = re.search(r"\bbetween\s+([+-]?[\d.,]+)\s+and\s+[+-]?[\d.,]+", cite.quote, re.IGNORECASE)
    if match and any(q.unit == unit and q.low == value for q in _quote_quantities(cite.quote)):
        bound = cite.model_copy(update={"quote": match[1]})
        return "" if evidence.check_cite(bound, pages, value=match[1]).ok else check.reason
    return check.reason


def _within_bound(quote: str, quantity: units.Quantity) -> bool:
    """Tie 'within' to the next nearby quantity, rather than a place phrase."""
    text = docs.norm(quote, lower=False)
    for match in re.finditer(r"\bwithin\s+(?:[a-z]+\s+){0,3}(?=[+-]?(?:\d|\.\d))", text, re.IGNORECASE):
        bound = units.parse(text[match.end():])[0]
        if (bound.dim == quantity.dim and bound.unit == quantity.unit
                and bound.value is not None and bound.value == quantity.value):
            return True
    return False


# Words that make a temperature a condition the equipment must withstand, not a rating it carries.
_SITE_CONDITION = re.compile(r"\b(?:ambient|site|outdoor|environment\w*|weather|freez\w*|down to|design temperature)\b")


# A strict comparison right before a number ("less than 6 %", "exceeds 40 C", "> 5"). Negated forms
# ("not less than", "shall not exceed") are inclusive bounds and are caught as lower/upper first.
_STRICT = re.compile(r"(?:\b(?:(?:less|fewer|lower|greater|more|higher)\s+than|exceed(?:s|ing)?|below|above|under|over)\b"
                     r"|(?<![<>=])[<>](?!=))\s*(?:[a-z]+\s+){0,2}?[+-]?(?:\d|\.\d)")


def _operator(quote: str, quantity: units.Quantity) -> Operator | None:
    """Source cues, rather than a model's comparison, set numeric operators."""
    if quantity.low is not None:
        return "range" if any(q.unit == quantity.unit and q.low == quantity.low and
                              q.high == quantity.high for q in _quote_quantities(quote)) else None
    text = docs.norm(quote)
    lower = re.search(
        r"\b(minimum(?: of)?|not less than|no less than|at least|or more|or higher|or greater|or better)\b|>=|≥", text)
    upper = bool(re.search(
        r"\b(maximum(?: of)?|not (?:to )?exceed|not exceeding|not more than|no more than|up to|or less|or lower)\b|<=|≤",
        text)) or _within_bound(quote, quantity)
    if lower and upper:
        return None
    # The contract has no strict operators: "less than 6 %" is neither "<=" nor "=", so a person reads it.
    if not (lower or upper) and _STRICT.search(text):
        return None
    # A warranty or guarantee period is a minimum: longer coverage meets the requirement.
    if not upper and quantity.dim == "time" and re.search(r"\b(?:warrant|guarantee)\w*\b", text):
        return ">="
    # A short-circuit, interrupting or withstand rating is a minimum: equipment rated higher
    # meets it (UL 891 / UL 489 ratings are "at least" values). Capacity stays "=".
    if not upper and quantity.dim == "current" and re.search(
            r"short[- ]circuit|\bsccr\b|\baic\b|\bkaic\b|interrupting|withstand|braced|bracing|fully rated", text):
        return ">="
    return ">=" if lower else "<=" if upper else "="


def _numeric_rows(proposal: ProposedRequirement, parsed: list[units.Quantity],
                  expand: bool) -> list[tuple[str, units.Quantity]]:
    """Split printed compound ratings; preserve separate model parameter names."""
    printed = _quote_quantities(proposal.quote)
    # A range cue applies only to the quantity with matching units and bounds.
    for i, q in enumerate(parsed):
        for source in printed:
            if source.unit == q.unit and source.low is not None and any(
                n in evidence.numbers(source) for n in evidence.numbers(q)
            ):
                parsed[i] = source
                break
    if expand and len(printed) > 1 and len(parsed) == 1:
        # Split only across dimensions ("480 V, 3 phase, 60 Hz"). Several values of one
        # dimension ("Primary: 45 kV, Secondary: 30 kV") belong to different parameters,
        # so only the value the model proposed is kept for its parameter.
        def kind(q: units.Quantity) -> str | None:  # phases and wires are both counts but distinct
            return "phases" if "phases" in q.extra else "wires" if "wires" in q.extra else q.dim
        kinds = [kind(q) for q in printed]
        # The printed form of the proposed value keeps what it carries (480Y/277 V -> 277 V L-N).
        same = [q for q in printed if kind(q) == kind(parsed[0]) and q.value is not None
                and parsed[0].value is not None and q.value == parsed[0].value]
        if len(same) == 1:
            parsed = [same[0]]
        extra = [q for q in printed if kind(q) != kind(parsed[0]) and kinds.count(kind(q)) == 1]
        parsed = parsed + extra
    rows = []
    for q in parsed:
        parameter = proposal.parameter
        if len(parsed) > 1:
            if "phases" in q.extra:
                parameter = "phases"
            elif "wires" in q.extra:
                parameter = "wires"
            elif q.dim == "frequency":
                parameter = "frequency_hz"
            elif q.dim != parsed[0].dim:
                parameter = f"{q.dim}_rating"
        rows.append((parameter, q))
        # "480Y/277 V" is one rating (eval/LABELS.md): the line-to-neutral 277 V follows from the
        # wye line-line value, so it is not emitted as a requirement of its own.
    return rows


_LEADING_MARKERS = re.compile(rf"^(?:(?:{docs.MARKER.pattern})\s+)+")

def _requirements(proposal: ProposedRequirement, item: TextUnit, pages: list[str],
                  result: ExtractResult, heading: str, expand: bool) -> list[Requirement]:
    """Reject unsupported proposals and retain only page-verified values."""
    def reject(reason: str) -> list[Requirement]:
        result.coverage.rejected_quotes += 1
        result.needs_human.append(f"{item.id} on page {item.page}: {reason}")
        return []

    if not docs.on_page(proposal.quote, item.text):
        return reject("quote is not in its assigned text unit")
    # A heading stripped as running text ("FIELD QUALITY CONTROL" repeats in every section) leaves
    # the list numbers on both sides of it together in the unit ("3.1 A. Manufacturer ..."), which
    # the page never prints. List numbers carry no requirement, so the quote is kept without them
    # when that, and only that, makes it verbatim on its page.
    page_text = pages[item.page - 1] if 0 < item.page <= len(pages) else ""
    bare = _LEADING_MARKERS.sub("", proposal.quote)
    if bare != proposal.quote and not docs.on_page(proposal.quote, page_text) and docs.on_page(bare, page_text):
        proposal = proposal.model_copy(update={"quote": bare})
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", proposal.parameter):
        return reject("parameter needs a specific snake_case name")
    if len(proposal.quote) > 300:
        return reject("quote exceeds 300 characters")
    cite = Cite(doc=result.doc, page=item.page, quote=proposal.quote)
    checked = evidence.check_cite(cite, pages)
    if checked.reason == evidence.OCR_PAGE:
        # Found by OCR: the person gets the quote to look for on the page image.
        return reject(f'{checked.reason}: "{proposal.quote[:120]}"')
    if not checked.ok or checked.page != item.page:
        return reject(checked.reason)
    if proposal.standard and not docs.on_page(proposal.standard, proposal.quote):
        return reject("quote does not contain the proposed standard")
    # A table cell repeated on its page (identical schedule rows) cannot say which row it is.
    repeats = docs.norm(page_text).count(docs.norm(proposal.quote))
    # Limit: 40 characters marks a table cell; a repeated sentence applies the same everywhere.
    if repeats > 1 and len(docs.norm(proposal.quote)) <= 40:
        result.needs_human.append(f"{item.id} on page {item.page}: quote appears {repeats} times on the page; "
                                  "confirm which row or item it belongs to")

    numeric = proposal.kind == "numeric"
    parsed = _quantities(proposal) if numeric else []
    known = numeric and all(_comparable(q) for q in parsed)
    if known:
        if proposal.unit and not _leading_unit(proposal.unit):
            known = False
        elif proposal.unit and any(units.convert(1, q.unit or "", _leading_unit(proposal.unit) or "") is None for q in parsed):
            return reject("proposed units have different dimensions")
    if known:
        for q in parsed:
            assert q.unit is not None  # _comparable established canonical units.
            for value in evidence.numbers(q):
                problem = _value_problem(cite, pages, value, q.unit, _leading_unit(proposal.unit))
                if problem:
                    return reject(problem)
    else:
        for proposed_value in (proposal.value, proposal.value_max):
            if proposed_value is not None and not _printed_in(proposed_value, proposal.quote):
                return reject("quote does not contain the proposed value")

    base = {"id": "", "doc": result.doc, "page": item.page,
            "package": (heading or proposal.package).lower(), "heading": heading,
            "quote": proposal.quote, "parameter": proposal.parameter,
            "kind": "words", "operator": "text", "value": proposal.value,
            "value_max": None, "unit": None, "standard": proposal.standard, "verified": True,
            "confidence": CONFIDENCE["requirement_words"]}
    if not base["package"]:
        result.needs_human.append(f"{item.id}: equipment package is missing")
    if numeric and not known:
        result.needs_human.append(f"{item.id}: quantity or unit cannot be parsed; kept as words")
    if re.search(r"\bshall\s+not\b", docs.norm(proposal.quote)):
        return [Requirement(**base)]
    if re.search(r"\bmodels?\b.*(?:\||\t| {2,})", pages[item.page - 1], re.IGNORECASE):
        candidates = _quote_quantities(item.text)
        if len(candidates) > 1 and len({q.dim for q in candidates}) < len(candidates):
            result.needs_human.append(f"{item.id}: select the model column; candidates: {item.text}")
            return [Requirement(**base)]
    if not known:
        if proposal.operator == "standard" and proposal.standard:
            base["operator"] = "standard"
            base["confidence"] = CONFIDENCE["requirement_numeric"]
        return [Requirement(**base)]

    output = []
    for parameter, q in _numeric_rows(proposal, parsed, expand):
        assert q.unit is not None  # Only comparable quantities reach numeric rows.
        operator = _operator(proposal.quote, q)
        if operator is None:
            result.needs_human.append(f"{item.id}: comparison cues are ambiguous; check the comparison")
            return [Requirement(**base)]
        if q.dim == "temperature" and _SITE_CONDITION.search(docs.norm(f"{proposal.quote} {proposal.parameter.replace('_', ' ')}")):
            # "Minimum: 0 degrees F" ambient means the equipment must work that cold: its own limit
            # must be at or below 0, the reverse of what "minimum" says for a rating. Kept in words.
            result.needs_human.append(f"{item.id}: a site or ambient temperature is a range the equipment "
                                      "must cover; check the direction")
            return [Requirement(**base)]
        low = q.low if operator == "range" else q.value
        high = q.high if operator == "range" else None
        if any(not _checked_value(cite, pages, v, q.unit, _leading_unit(proposal.unit))
               for v in (low, high) if v is not None):
            return reject("quote does not contain the interpreted quantity")
        # Verified in canonical units above; stored in the spec's own unit when the model named one
        # ("5 years", "200 A"), so people read the value as printed. Comparisons convert later.
        shown = _leading_unit(proposal.unit)
        if not shown or units.convert(1, q.unit, shown) is None:
            shown = units.canonical_unit(q.unit)

        assert shown is not None

        def as_shown(v: float | None, unit: str = q.unit, shown: str = shown) -> str | None:
            if v is None:
                return None
            converted = units.convert(v, unit, shown)
            assert converted is not None  # Compatible units checked immediately above.
            return _format_number(round(converted, 9))

        output.append(Requirement(**{**base, "parameter": parameter, "kind": "numeric",
                                    "confidence": CONFIDENCE["requirement_numeric"],
                                    "operator": operator, "value": as_shown(low),
                                    "value_max": as_shown(high), "unit": shown}))
    return output


def _leading_unit(unit: str | None) -> str | None:
    """The comparable unit in a proposed unit string, or None. Models often add qualifiers
    ("A rms symmetrical", "kV class"); the leading unit decides if it has a known dimension."""
    if not unit:
        return None
    if units.canonical_unit(unit):
        return unit
    q = units.parse_value(f"1 {unit}")
    return q.unit if q and q.dim and q.unit and units.canonical_unit(q.unit) else None


def _attach_qualifying_standards(items: list[Requirement]) -> list[Requirement]:
    """A standard named in the same quote as a numeric requirement ("5.75 percent minimum,
    tolerance per IEEE C57.12.00") says how that value is measured; it is not a separate
    demand that the supplier cite the standard. Attach it to the numeric requirement.
    A standard standing alone ("designed in accordance with IEEE C57.12.00") stays its own."""
    numeric: dict[str, list[Requirement]] = {}
    for r in items:
        if r.kind == "numeric":
            numeric.setdefault(docs.norm(r.quote), []).append(r)
    kept = []
    for r in items:
        hosts = numeric.get(docs.norm(r.quote), [])
        if r.operator == "standard" and r.standard and hosts:
            for host in hosts:
                host.standard = host.standard or r.standard
            continue
        kept.append(r)
    return kept


def _classify(batch: list[TextUnit], model: LLM, prompt: str) -> tuple[ExtractionResponse | None, str | None]:
    """Delegate transport and schema retries to the shared client."""
    payload = json.dumps({"units": [vars(item) for item in batch]}, ensure_ascii=False)
    try:
        response, error = model.json(prompt, payload, ExtractionResponse)
        return (ExtractionResponse.model_validate(response), None) if response is not None else (None, error)
    except Exception as exc:  # noqa: BLE001 - injected clients cannot escape the tool boundary
        return None, f"model batch error ({type(exc).__name__})"


def extract_requirements(doc: str, first_page: int | None = None,
                         last_page: int | None = None, llm: LLM | None = None) -> ExtractResult:
    """Extract verified requirements with explicit coverage, never raising to callers."""
    started = time.perf_counter()
    result = ExtractResult(doc=doc if isinstance(doc, str) else "", first_page=1, last_page=1,
                           coverage=Coverage(units=0, accounted=0),
                           run=RunInfo(tool="extract_requirements"))
    model = llm
    before = None
    try:
        if not isinstance(doc, str) or not doc.strip():
            raise ValueError("document is missing or not a text path")
        pages = docs.load(doc)
        if not isinstance(pages, list) or not pages or not all(isinstance(p, str) for p in pages):
            raise ValueError("document must contain a nonempty list of page strings")
        first, last = page_range(first_page, last_page, len(pages), integer_reason=True)
        result.first_page, result.last_page = first, last
        result.coverage.empty_pages = [n for n in docs.empty_pages(pages) if first <= n <= last]
        result.needs_human.extend(f"Page {n} has no usable text layer" for n in result.coverage.empty_pages)
        result.coverage.ocr_pages = [n for n in sorted(docs.ocr_pages(doc)) if first <= n <= last]
        cleaned, open_note = _without_notes(pages)
        if open_note:
            result.needs_human.append("An editor note block has no closing asterisk line")
        sections = evidence.section_ranges(cleaned)
        running = docs.running_keys(cleaned)
        # Removed page headers and footers are listed, so nothing leaves the coverage count unseen.
        result.not_requirements.extend(
            NotRequirement(page=page + first - 1, text=f"page header or footer, on {count} pages: {example}"[:120],
                           category="other")
            for page, example, count in docs.running_lines(cleaned[first - 1:last], running))
        cleaned = docs.strip_running(cleaned, running)
        items = _text_units(cleaned, first, last)
        result.coverage.units = len(items)
        if not items:
            result.needs_human.append("No text units remain in the selected pages")
            return result
        prompt = Path(__file__).with_name("prompts").joinpath("extract.md").read_text(encoding="utf-8")
        model = model if model is not None else LLM()
        before = model.run_info("extract_requirements")
        classified: dict[str, ClassifiedUnit] = {}
        answered, failures = 0, []
        for _ in range(2):
            pending = [item for item in items if item.id not in classified]
            batches = _batches(pending)
            workers = max(1, min(getattr(model, "concurrency", 1), len(batches) or 1))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                # One context copy per task, so each model call is traced to this tool call.
                tasks = [pool.submit(copy_context().run, _classify, b, model, prompt) for b in batches]
                answers = [task.result() for task in tasks]
            for batch, (response, error) in zip(batches, answers, strict=True):
                if response is None:
                    result.needs_human.append(
                        f"Pages {batch[0].page}-{batch[-1].page}: {error or 'no model response'}"
                    )
                    if error in (NO_MODEL, OFFLINE_MISS):
                        result.error = error
                    failures.append(error or "no model response")
                    continue
                answered += 1
                expected = {item.id for item in batch}
                counts: dict[str, int] = {}
                for entry in response.units:
                    counts[entry.id] = counts.get(entry.id, 0) + 1
                for entry in response.units:
                    if (entry.id in expected and counts[entry.id] == 1 and
                            bool(entry.requirements) != bool(entry.category)):
                        classified[entry.id] = entry
            if result.error in (NO_MODEL, OFFLINE_MISS):
                break
        if failures and not answered and result.error is None:
            # Not one request answered: the model service is down or misconfigured, which a person must
            # hear as such, not as hundreds of page hand-offs in a run that looks finished.
            result.error = (f"the model could not be reached: all {len(failures)} requests failed ({failures[0]}). "
                            "Check INTERLOCK_BASE_URL, INTERLOCK_MODEL and the API key, and that the model "
                            "service is running.")
        result.coverage.accounted = len(classified)
        missed_obligations = 0
        for item in items:
            final_entry = classified.get(item.id)
            if final_entry is None:
                result.coverage.unaccounted.append(item.text[:80])
                result.needs_human.append(f"{item.id} on page {item.page} remains unaccounted: {item.text[:80]}")
                continue
            if final_entry.category:
                result.not_requirements.append(NotRequirement(page=item.page, text=item.text[:120], category=final_entry.category))
                text = docs.norm(item.text)
                if (not (final_entry.category == "heading" and len(text.split()) < 4) and
                        re.search(r"\b(shall|must|is required|are required|required to|provide|furnish)\b", text)):
                    missed_obligations += 1
                    if missed_obligations <= 25:
                        result.needs_human.append(
                            f"{item.id} on page {item.page}: has an obligation word but was not "
                            "extracted as a requirement; check it"
                        )
            titles = [title for _, title, start, end in sections if start <= item.page <= end]
            heading = titles[0] if len(titles) == 1 else ""
            if len(titles) > 1:
                result.needs_human.append(f"{item.id}: multiple sections share this page: {', '.join(titles)}")
            proposals = sorted(final_entry.requirements, key=lambda p: (docs.norm(item.text).find(docs.norm(p.quote)), p.parameter, p.value or ""))
            seen = set()
            built = []
            first_requirement = len(result.requirements)
            for proposal in proposals:
                expand = sum(docs.norm(p.quote) == docs.norm(proposal.quote) for p in proposals) == 1
                built.extend(_requirements(proposal, item, pages, result, heading, expand))
            for requirement in _attach_qualifying_standards(built):
                key = (requirement.quote, requirement.parameter, requirement.kind,
                       requirement.operator, requirement.value, requirement.value_max, requirement.unit)
                if key not in seen:
                    requirement.id = f"R{len(result.requirements) + 1:03}"
                    result.requirements.append(requirement)
                    seen.add(key)
            returned = result.requirements[first_requirement:]
            notes = [i for i, note in enumerate(result.needs_human)
                     if re.match(rf"{re.escape(item.id)}\b", note)]
            if returned and notes:
                # Below NEEDS_HUMAN_BELOW: this unit needs a person even with a verified quote.
                HANDOFF_CONFIDENCE = 0.60
                ids = ", ".join(requirement.id for requirement in returned)
                for requirement in returned:
                    requirement.confidence = HANDOFF_CONFIDENCE
                for i in notes:
                    result.needs_human[i] = f"{ids}: {result.needs_human[i]}"
        if missed_obligations > 25:
            result.needs_human.append(
                f"and {missed_obligations - 25} more units with obligation words were not extracted"
            )
        result.coverage.requirements = len(result.requirements)
    except Exception as exc:  # noqa: BLE001 - fatal errors return the tool's structured contract
        reason = ("document not found" if isinstance(exc, FileNotFoundError) else
                  str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
        result.error = f"Cannot extract requirements: {reason}"
        result.needs_human.append(result.error)
    finally:
        if model is not None and before is not None:
            after = model.run_info("extract_requirements")
            result.run = after.model_copy(update={name: getattr(after, name) - getattr(before, name)
                                                 for name in ("input_tokens", "output_tokens", "cost_usd", "cache_hits")})
        result.run.seconds = time.perf_counter() - started
        result.needs_human = list(dict.fromkeys(result.needs_human))
    return result
