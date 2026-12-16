"""Check data/leadtime/table.csv against its stored PDFs (K1_CONTRACTS.md 2.1 and rev 3.2 R1-R4).

Run from the repo root:  uv run python data/leadtime/check_table.py [--today YYYY-MM-DD] [--table PATH]

Per row: header exact, no empty cell, enums, construction and kVA by family (transformer: liquid, dry
or any; switchgear and switchboard: na), numeric bands (minimum finite and >= 0, maximum >= minimum,
finite or the literal `inf`; `inf` above a minimum > 0 only when the quote prints an open-bound
phrase), and the rev 3.2 R4 rules:
  (a) a 0..inf wildcard is rejected when the quote or band_quote prints a number in that driver's
      unit (kVA or MVA for kva; kV or V for kv);
  (b) every finite nonzero edge is printed tied to its unit (a number, or a span "A to B", directly
      followed by kVA, MVA x 1,000, or kV), in the quote or the band_quote;
  (c) kv 0..1 only with low-voltage evidence in the quote or band_quote: "low voltage", a printed
      system voltage of 1,000 V or less, or "UL 891";
  (d) finite nonzero kV edges are voltage classes (KV_CLASSES);
  (e) band_quote,band_page are both `na` or both set, and band_quote is re-found on band_page;
  (f) a quote that sets an enclosure condition (no enclosure driver in the table) is rejected.
Then: sha256 of the PDF bytes, quote re-found on its page through docs.on_page (docs.norm), the quote
ties both week numbers to a weeks unit, the real inputs.number_cite passes on the hashed PDF path,
min <= max, quotes <= 300 chars, source_date within 365 days.
Exit 0 when every row passes, 1 otherwise. Reads only; writes nothing but the docs.load text cache.
"""
from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from datetime import date
from pathlib import Path

from interlock import docs
from interlock.inputs import OTHER_TIME, SPAN, TIME_UNIT, number_cite
from interlock.paths import InputError
from interlock.schema import Cite

HERE = Path(__file__).resolve().parent
HEADER = ["row_id", "family", "kva_min", "kva_max", "kv_min", "kv_max", "construction", "supply",
          "range_min_weeks", "range_max_weeks", "clock", "source", "source_date", "quote", "page", "pdf",
          "sha256", "band_quote", "band_page"]
ENUMS = {"family": {"transformer", "switchgear", "switchboard"}, "construction": {"liquid", "dry", "any", "na"},
         "supply": {"stock", "custom", "any"}, "clock": {"approval", "order", "unknown"}}
MAX_AGE_DAYS = 365
# K1_CONTRACTS.md 2.1: an `inf` upper bound above a minimum > 0 needs one of these in the quote.
OPEN_BOUND = re.compile(r"\band above\b|\band up\b|\bor greater\b|\bover\b|\babove\b|>|\+")
# Rev 3.2 R1: voltage classes (low voltage, then the MV classes). Mirrors lead_time.KV_CLASSES (B1).
KV_CLASSES = (1.0, 5.0, 15.0, 27.0, 38.0)
# R4 (b): a band edge counts only when printed with its own unit; only MVA numbers are x 1,000.
EDGE_UNITS = {"kva": {"kva": 1.0, "mva": 1000.0}, "kv": {"kv": 1.0}}
# R4 (a): any number in the driver's unit rules out the 0..inf wildcard ("v" = a voltage in volts).
WILD_UNITS = {"kva": {"kva": 1.0, "mva": 1.0}, "kv": {"kv": 1.0, "v": 1.0}}
# R2 (1) and (3): printed low-voltage words, or the switchboard standard UL 891 (a convention).
LOW_VOLTAGE = re.compile(r"\blow[- ]voltage\b|\bul ?891\b")
# R2 (2): a printed voltage, "208y/120v", "480 v", "1,000 v", "0.6 kv" (group 2 is the k prefix).
VOLTS = re.compile(r"(?<![\d.,])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(k?)v\b")
# R4 (f): the table has no enclosure driver, so a quote conditioned on an enclosure is not a row.
NO_DRIVER = re.compile(r"\benclosures?\b")


def weeks_tied(quote: str) -> set[float]:
    """Numbers the quote prints with a weeks unit attached (same regex as inputs.number_cite)."""
    tied: set[float] = set()
    for match in re.finditer(SPAN + rf"(?:{TIME_UNIT['weeks']})\b", docs.norm(quote)):
        tied |= {float(n) for n in match.groups() if n is not None}
    return tied


def number(cell: str, allow_inf: bool = True) -> float:
    value = float(cell)
    if math.isnan(value) or (math.isinf(value) and (not allow_inf or cell != "inf")):
        raise ValueError(cell)
    return value


def unit_numbers(texts: list[str], unit_scale: dict[str, float]) -> set[float]:
    """Numbers printed with one of these units attached ("9kva", "150 to 225kva", "0- 5 mva"), scaled.
    Same span grammar as inputs.number_cite uses for weeks; texts are already docs.norm'd."""
    found: set[float] = set()
    for text in texts:
        for word, scale in unit_scale.items():
            for match in re.finditer(SPAN + rf"(?:{word})\b", text):
                found |= {float(n) * scale for n in match.groups() if n is not None}
    return found


def low_voltage(texts: list[str]) -> bool:
    """R2: the item itself is printed as low voltage, at <= 1,000 V, or as UL 891."""
    for text in texts:
        if LOW_VOLTAGE.search(text):
            return True
        if any(float(n.replace(",", "")) * (1000 if k else 1) <= 1000 for n, k in VOLTS.findall(text)):
            return True
    return False


def band_errors(name: str, low: float, high: float, texts: list[str]) -> list[str]:
    """Bounds rule of K1_CONTRACTS.md 2.1 plus rev 3.2 R4 (a)-(d); texts = norm'd quote [, band_quote]."""
    if not 0 <= low <= high:
        return [f"{name} band {low:g}..{high:g} not ordered (minimum finite >= 0, maximum >= minimum)"]
    if (low, high) == (0, math.inf):  # wildcard: the source does not state this driver
        printed = unit_numbers(texts, WILD_UNITS[name])
        if printed:
            units = {"kva": "kVA/MVA", "kv": "kV/V"}[name]
            return [(f"{name} band 0..inf is a wildcard, but the quote or band_quote prints {sorted(printed)} "
                     f"in that driver's unit ({units}) (R4 a)")]
        return []
    if name == "kv" and (low, high) == (0, 1):
        return [] if low_voltage(texts) else [
            "kv 0..1 without low-voltage evidence about the item in quote or band_quote (R2, R4 c)"]
    errors = []
    if name == "kv" and low == 0:
        # A 0 lower edge on kV is only the wildcard (0..inf) or the low-voltage band (0..1): any
        # other 0..N band would contain class 1 and let a low-voltage item match this row (R1, R2).
        errors.append(f"kv band 0..{high:g} is a stretched band: only 0..inf or 0..1 may start at 0 (R1, R2)")
    if math.isinf(high) and low > 0 and not OPEN_BOUND.search(texts[0]):
        errors.append(f"{name} band {low:g}..inf: the quote prints no open-bound phrase")
    printed = unit_numbers(texts, EDGE_UNITS[name])
    for edge in (low, high):
        if edge == 0 or math.isinf(edge):
            continue
        if edge not in printed:
            errors.append(f"{name} edge {edge:g} is not printed with its unit (R4 b)")
        if name == "kv" and edge not in KV_CLASSES:
            errors.append(f"kv edge {edge:g} is not a voltage class {KV_CLASSES} (R1, R4 d)")
    return errors


def check_row(row: dict[str, str], today: date, cache: dict) -> list[str]:
    errors = []
    for key in HEADER:
        if not (row.get(key) or "").strip():
            errors.append(f"empty cell {key}")
    if errors:
        return errors
    for key, allowed in ENUMS.items():
        if row[key] not in allowed:
            errors.append(f"{key}={row[key]!r} not in {sorted(allowed)}")
    has_band = (row["band_quote"], row["band_page"]) != ("na", "na")
    if has_band and "na" in (row["band_quote"], row["band_page"]):
        errors.append("band_quote and band_page must both be na or both be set (R4 e)")
    texts = [docs.norm(row["quote"])] + ([docs.norm(row["band_quote"])] if has_band else [])
    if NO_DRIVER.search(texts[0]):
        errors.append("quote sets an enclosure condition; the table has no enclosure driver (R4 f)")
    # bands
    try:
        if row["family"] != "transformer":
            if (row["kva_min"], row["kva_max"]) != ("na", "na"):
                errors.append(f"{row['family']} kva_min/kva_max must be na")
            if row["construction"] != "na":
                errors.append(f"{row['family']} construction must be na")
        else:
            if row["construction"] == "na":
                errors.append("transformer construction must be liquid, dry or any (any = source does not say)")
            a, b = number(row["kva_min"], False), number(row["kva_max"])
            errors += band_errors("kva", a, b, texts)
        c, d = number(row["kv_min"], False), number(row["kv_max"])
        errors += band_errors("kv", c, d, texts)
        lo, hi = number(row["range_min_weeks"], False), number(row["range_max_weeks"], False)
        if not 0 <= lo <= hi:
            errors.append(f"weeks {lo}..{hi}: min > max")
        page = int(row["page"])
        band_page = int(row["band_page"]) if has_band and row["band_page"] != "na" else None
    except ValueError as exc:
        return errors + [f"not a number: {exc}"]
    # date
    try:
        when = date.fromisoformat(row["source_date"])
        age = (today - when).days
        if age < 0:
            errors.append(f"source_date {when} is after today {today}")
        elif age > MAX_AGE_DAYS:
            errors.append(f"source_date {when} is {age} days old (> {MAX_AGE_DAYS})")
    except ValueError:
        errors.append(f"source_date {row['source_date']!r} is not YYYY-MM-DD")
    # pdf, hash, quote
    pdf = row["pdf"]
    if Path(pdf).name != pdf or not pdf.lower().endswith(".pdf"):
        return errors + [f"pdf {pdf!r} is not a bare .pdf file name"]
    path = HERE / pdf
    if not path.is_file():
        return errors + [f"pdf {pdf} not on this machine"]
    if pdf not in cache:
        cache[pdf] = (docs.sha256(path), docs.load(str(path)))
    digest, pages = cache[pdf]
    if digest != row["sha256"]:
        errors.append(f"sha256 mismatch: file {digest[:12]}, row {row['sha256'][:12]}")
    quote = row["quote"]
    if len(quote) > 300:
        errors.append(f"quote is {len(quote)} chars (> 300)")
    if "..." in quote or "…" in quote:
        errors.append("quote contains an ellipsis")
    if not 1 <= page <= len(pages):
        return errors + [f"page {page} out of range 1..{len(pages)}"]
    if page in docs.empty_pages(pages):
        errors.append(f"page {page} has no text layer")
    if not docs.on_page(quote, pages[page - 1]):
        errors.append(f"quote not found on page {page}")
    if band_page is not None:  # R4 (e): the band quote is re-found on its own page of the same PDF
        band_quote = row["band_quote"]
        if len(band_quote) > 300 or "..." in band_quote or "…" in band_quote:
            errors.append("band_quote is over 300 chars or contains an ellipsis")
        if not 1 <= band_page <= len(pages):
            errors.append(f"band_page {band_page} out of range 1..{len(pages)}")
        elif not docs.on_page(band_quote, pages[band_page - 1]):
            errors.append(f"band_quote not found on page {band_page} (R4 e)")
    tied = weeks_tied(quote)
    if not tied:
        other = re.search(SPAN + rf"({OTHER_TIME})\b", docs.norm(quote))
        errors.append("quote prints no number in weeks" + (f" (it uses {other[3]})" if other else ""))
    elif (min(tied), max(tied)) != (lo, hi):
        errors.append(f"quote prints {min(tied):g} to {max(tied):g} weeks, row says {lo:g} to {hi:g}")
    # The binding check (K1_CONTRACTS.md 2.2 step 2): the real number_cite on the hashed PDF path.
    try:
        number_cite(Cite(doc=str(path.resolve()), page=page, quote=quote), [lo, hi])
    except InputError as exc:
        errors.append(f"inputs.number_cite: {exc}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--table", type=Path, default=HERE / "table.csv")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    with args.table.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != HEADER:
            print(f"FAIL header: {reader.fieldnames}")
            return 1
        rows = list(reader)
    cache: dict = {}
    failed = 0
    seen: set[str] = set()
    for n, row in enumerate(rows, 2):
        errors = check_row(row, args.today, cache)
        if None in row:
            errors.append("row has more cells than the header")
        if row["row_id"] in seen:
            errors.append("duplicate row_id")
        seen.add(row["row_id"])
        status = "ok  " if not errors else "FAIL"
        failed += bool(errors)
        print(f"{status} line {n} {row['row_id']}: {row['family']} {row['range_min_weeks']}-"
              f"{row['range_max_weeks']} wk p.{row['page']} {row['pdf']}" + "".join(f"\n     - {e}" for e in errors))
    families = {f: sum(r["family"] == f for r in rows) for f in sorted(ENUMS["family"])}
    print(f"\n{len(rows) - failed}/{len(rows)} rows pass (today {args.today}); per family: {families}")
    wild = [f"{r['row_id']}:{k}" for r in rows for k in ("kva", "kv")
            if (r[f"{k}_min"], r[f"{k}_max"]) == ("0", "inf")]
    wild += [f"{r['row_id']}:construction" for r in rows if r["construction"] == "any"]
    wild += [f"{r['row_id']}:supply" for r in rows if r["supply"] == "any"]
    lv = [f"{r['row_id']} (\"{r['band_quote']}\" p.{r['band_page']})" if r["band_quote"] != "na"
          else r["row_id"] for r in rows if (r["kv_min"], r["kv_max"]) == ("0", "1")]
    print(f"wildcards (driver not stated by the source), {len(wild)}: {', '.join(wild)}")
    print(f"low voltage kv 0..1 (R2 evidence), {len(lv)} rows: {', '.join(lv)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
