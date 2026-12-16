"""Published lead times. Only the service checks files and attests citations."""
from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Literal

from interlock.schema import (
    CONFIDENCE,
    PARAMS,
    Cite,
    DateItem,
    LeadTime,
    LeadTimeEstimate,
    LeadTimeRow,
    LeadTimeSource,
    PackageRecord,
)

MAX_SOURCE_AGE_DAYS = 365
KV_CLASSES = (1.0, 5.0, 15.0, 27.0, 38.0)
_HEADER = ["row_id", "family", "kva_min", "kva_max", "kv_min", "kv_max", "construction", "supply", "range_min_weeks", "range_max_weeks", "clock", "source", "source_date", "quote", "page", "pdf", "sha256", "band_quote", "band_page"]
# Mirror inputs.SPAN and paths.FILE_NAME without importing the document or model stack.
_SPAN = r"(?<![\d.])(\d+(?:\.\d+)?)(?:\s*(?:-|to|through)\s*(\d+(?:\.\d+)?))?(?:\s*-\s*|\s*)"
_PDF = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,115}\.pdf", re.IGNORECASE)
_VOLTS = re.compile(r"(?<![\d.,])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(k?)v\b")
_UL = re.compile(r"\bul ?891\b")


def kv_class(system_kv: float) -> float | None:
    return next((v for v in KV_CLASSES if v >= system_kv), None)


def _norm(text: str) -> str:
    """docs.norm, copied: docs is the document stack, and this module imports schema only."""
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u00a0", " ").replace("\ufb01", "fi").replace("\ufb02", "fl")
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    text = re.sub(r"(\w)-[ \t]*\n\s*([a-z])", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _printed(text: str, unit: str) -> set[float]:
    return {float(n) for m in re.finditer(_SPAN + rf"(?:{unit})\b", text) for n in m.groups() if n}


def _band(data: dict[str, str], name: str, texts: list[str]) -> tuple[float, float]:
    low = float(data[name + "_min"])
    upper = data[name + "_max"]
    high = float(upper)
    if not (0 <= low <= high and math.isfinite(low) and (math.isfinite(high) or upper == "inf")):
        raise ValueError(f"invalid {name} bounds")
    printed = set().union(*(_printed(t, name) for t in texts))
    if name == "kva":
        printed.update(1000 * n for t in texts for n in _printed(t, "mva"))
    if low == 0 and math.isinf(high):
        if printed or (name == "kv" and any(_VOLTS.search(t) or _printed(t, "v") for t in texts)):
            raise ValueError(f"wildcard contradicts printed {name}")
        return low, high
    if name == "kv" and low == 0:
        # R2 low-voltage evidence. Known limit (rev 3.2 R7 item 2): any printed voltage of 1,000 V or
        # less passes, so "15 kV primary to 480 V secondary" would too. H2 confirms, per 0..1 row, that
        # the voltage is the item's own system voltage, not a secondary or a control voltage.
        if high != 1 or not any(
            re.search(r"\blow[- ]voltage\b", t) or _UL.search(t)
            or any(float(n.replace(",", "")) * (1000 if k else 1) <= 1000 for n, k in _VOLTS.findall(t))
            for t in texts
        ):
            raise ValueError("only a documented low-voltage band may start at zero")
        return low, high
    if math.isinf(high) and not re.search(r"\b(and above|and up|or greater|over|above)\b|>|\+", texts[0]):
        raise ValueError(f"no open upper bound for {name}")
    for edge in (low, high):
        if edge and math.isfinite(edge) and (edge not in printed or (name == "kv" and edge not in KV_CLASSES)):
            raise ValueError(f"unsupported {name} edge {edge:g}")
    return low, high


def _parse_row(d: dict[str, str]) -> LeadTimeRow:
    if None in d or not all(v and v.strip() for v in d.values()):
        raise ValueError("empty or extra cell")
    if not _PDF.fullmatch(d["pdf"]) or not re.fullmatch("[0-9a-f]{64}", d["sha256"]):
        raise ValueError("invalid PDF name or digest")
    if (d["band_quote"] == "na") != (d["band_page"] == "na"):
        raise ValueError("incomplete band citation")
    cite = Cite(doc=d["pdf"], page=int(d["page"]), quote=d["quote"])
    band = None
    if d["band_quote"] != "na":
        band = Cite(doc=cite.doc, page=int(d["band_page"]), quote=d["band_quote"])
    texts = [_norm(cite.quote)] + ([_norm(band.quote)] if band else [])
    if any("..." in t or "\u2026" in t for t in texts):
        raise ValueError("quote contains an ellipsis")
    if re.search(r"\benclosures?\b", texts[0]):
        # R4 (f): the table has no enclosure driver, so a quote conditioned on one is not a row.
        raise ValueError("quote sets an enclosure condition")
    lo, hi = float(d["range_min_weeks"]), float(d["range_max_weeks"])
    tied = _printed(texts[0], r"weeks?|wks?\.?")
    if not tied or not 0 <= lo <= hi < math.inf or (min(tied), max(tied)) != (lo, hi):
        raise ValueError("invalid or unsupported weeks")
    when = date.fromisoformat(d["source_date"])
    if when.isoformat() != d["source_date"]:
        raise ValueError("expected YYYY-MM-DD")
    kva_min = kva_max = None
    if d["family"] == "transformer":
        if d["construction"] == "na":
            raise ValueError("transformer construction cannot be na")
        kva_min, kva_max = _band(d, "kva", texts)
    elif (d["kva_min"], d["kva_max"], d["construction"]) != ("na", "na", "na"):
        raise ValueError("expected na for kVA and construction")
    kv_min, kv_max = _band(d, "kv", texts)
    return LeadTimeRow(row_id=d["row_id"], family=d["family"], kva_min=kva_min, kva_max=kva_max,
                       kv_min=kv_min, kv_max=kv_max, construction=d["construction"], supply=d["supply"],
                       weeks_min=lo, weeks_max=hi, clock=d["clock"], source=d["source"], source_date=when,
                       cite=cite, band_cite=band, sha256=d["sha256"])


def parse_table(text: str) -> list[LeadTimeRow]:
    reader = csv.DictReader(io.StringIO(text), strict=True)
    rows: dict[str, LeadTimeRow] = {}
    try:
        if reader.fieldnames != _HEADER:
            raise ValueError("invalid lead-time header")
        for data in reader:
            key = data["row_id"]
            try:
                if key in rows:
                    raise ValueError("duplicate row_id")
                rows[key] = _parse_row(data)
            except ValueError as exc:
                raise ValueError(f"line {reader.line_num} ({key}): {exc}") from exc
    except csv.Error as exc:
        raise ValueError(f"invalid CSV near line {reader.line_num + 1}") from exc
    if not rows:
        raise ValueError("empty lead-time table")
    return list(rows.values())


def _rating(package: PackageRecord, name: str) -> float | None:
    value = package.values.get(name)
    if value and value.cite.verified and value.unit == PARAMS[package.type].get(name):
        return value.value
    return None


def estimate(package: PackageRecord, rows: list[LeadTimeRow], today: date, quote: LeadTime | None = None,
             supply: Literal["stock", "custom", "unknown"] = "unknown",
             notes: Sequence[str] = ()) -> LeadTimeEstimate:
    """The caller has already excluded published sources from supplier quotes."""
    item = package.package
    if quote and quote.cite and quote.cite.verified and 0 <= quote.weeks_min <= quote.weeks_max < math.inf:
        return LeadTimeEstimate(item=item, basis="firm", quote=quote, weeks_min=quote.weeks_min,
                                weeks_max=quote.weeks_max, clock=quote.basis, needs=list(notes),
                                confidence=CONFIDENCE["code_calc"])

    def unknown(reason: str) -> LeadTimeEstimate:
        return LeadTimeEstimate(item=item, basis="unknown", needs=[*notes, reason],
                                confidence=CONFIDENCE["screen_indeterminate"])

    family = package.type
    if family not in ("transformer", "switchboard", "switchgear"):
        return unknown(f"unsupported equipment family {family}")
    transformer = family == "transformer"
    volts = _rating(package, "primary_v" if transformer else "voltage_v")
    kv = volts / 1000 if volts is not None else None
    cls = kv_class(kv) if kv is not None else None
    if kv is not None and (kv <= 0 or cls is None):
        return unknown("system voltage outside the 1/5/15/27/38 kV class ladder")
    kva = _rating(package, "kva") if transformer else None
    if kva is not None and kva <= 0:
        return unknown("transformer rating must be above 0 kVA")
    construction = "na"
    if transformer:
        dry = _rating(package, "dry_type")
        construction = "liquid" if dry == 0 else "dry" if dry == 1 else "unknown"
    candidates = [r for r in rows if r.family == family and r.supply in ("any", supply)
                  and r.construction in ("any", construction) and r.sha256_ok and r.cite.verified
                  and (not r.band_cite or r.band_cite.verified)]
    # Inside the band or no match: no interpolation, extrapolation or nearest band.
    rated = [r for r in candidates if (cls is None or r.kv_min <= cls <= r.kv_max)
             and (kva is None or (r.kva_min is not None and r.kva_max is not None and r.kva_min <= kva <= r.kva_max))]
    matches = [r for r in rated if 0 <= (today - r.source_date).days <= MAX_SOURCE_AGE_DAYS]
    if rated and not matches:
        return unknown("matching sources are future-dated or more than 365 days old")
    if not matches:
        return unknown(f"no verified {family} source matches the ratings, construction and supply")
    # Say which matching rows aged out, so a narrower envelope is never silent.
    stale = [r.row_id for r in rated if r not in matches]
    if stale:
        notes = [*notes, f"{', '.join(stale)}: future-dated or more than 365 days old; not counted"]
    if cls is None and any((r.kv_min, r.kv_max) != (0, math.inf) for r in matches):
        return unknown("confirm system voltage in V")
    if transformer and kva is None and any((r.kva_min, r.kva_max) != (0, math.inf) for r in matches):
        return unknown("confirm transformer rating in kVA")

    drivers = [f"family: {family}", f"supply: {supply}"]
    if transformer:
        drivers.extend([f"{kva:g} kVA" if kva is not None else "kVA unknown", f"construction: {construction}"])
    if kv is not None and cls is not None:
        drivers.append(f"{kv:g} kV is counted in the {cls:g} kV class (class ladder 1/5/15/27/38 kV, "
                       "a convention; not reviewed by an engineer)")
    sources = []
    for r in matches:
        sources.append(LeadTimeSource(row_id=r.row_id, source=r.source, source_date=r.source_date, clock=r.clock,
                                      pdf=Path(r.cite.doc).name, cite=r.cite, sha256_ok=r.sha256_ok))
        drivers.append(f"{r.row_id}: {r.weeks_min:g} to {r.weeks_max:g} weeks, clock {r.clock}, "
                       f"source {(today - r.source_date).days} days old")
        for name, wildcard in (("kVA", (r.kva_min, r.kva_max) == (0, math.inf)),
                               ("voltage class", (r.kv_min, r.kv_max) == (0, math.inf)),
                               ("construction", r.construction == "any"), ("supply", r.supply == "any")):
            if wildcard:
                drivers.append(f"{r.row_id}: {name}: not stated by the source")
        if (r.kv_min, r.kv_max) == (0, 1):
            ul = "UL 891 is treated as low voltage by convention"
            if ul not in drivers and any(_UL.search(_norm(c.quote)) for c in (r.cite, r.band_cite) if c):
                drivers.append(ul)
            low = ("Confirm the low-voltage evidence describes the item itself. A secondary or "
                   "control voltage can also pass this check.")
            if low not in drivers:
                drivers.append(low)
    clock = matches[0].clock
    if any(r.clock != clock for r in matches):
        clock = "unknown"
        drivers.append("Mixed clocks count from approval, the later event.")
    return LeadTimeEstimate(item=item, basis="estimate", weeks_min=min(r.weeks_min for r in matches),
                            weeks_max=max(r.weeks_max for r in matches), clock=clock, sources=sources,
                            drivers=drivers, needs=list(notes), confidence=CONFIDENCE["code_calc_uncited"])


def to_date_item(est: LeadTimeEstimate, required_on_site: date, review_days: int = 0,
                 review_cite: Cite | None = None) -> DateItem | None:
    if est.basis == "unknown" or est.weeks_min is None or est.weeks_max is None:
        return None
    quote = est.quote if est.basis == "firm" else None
    return DateItem(item=est.item, package=est.item, required_on_site=required_on_site,
                    lead_time_weeks_min=est.weeks_min, lead_time_weeks_max=est.weeks_max,
                    review_days=review_days, review_cite=review_cite, cite=quote.cite if quote else None,
                    lead_time_basis=quote.basis if quote else est.clock)
