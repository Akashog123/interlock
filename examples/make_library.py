"""Generate the demo candidate libraries and the demo schedule CSV, without network or models.

Run from any directory: python examples/make_library.py [--root OUTPUT_ROOT].
OUTPUT_ROOT receives (K1 contract 4.1):
  examples/demo/library/        SAMPLE sheets only, every file committed (canonical replay)
  examples/demo/library_real/   library.json naming the real sheets by bare id (data/raw, local only)
  examples/demo/ours_schedule.csv
Reads examples/demo/project.json (the hero dates) and data/sources.json (real sheet hashes)
from the repository; data/raw/<id>.pdf is checked against that hash when present.
Output is deterministic: the same bytes on every run.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from math import sqrt
from pathlib import Path

import pymupdf

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "examples"))
import make_demo

from interlock.interfaces import PASS_FRACTION, SECONDARY_FACTOR, STANDARD_AMPS

SAMPLE_MARK = "SAMPLE - not a real product"  # K1 contract 1.1; printed on every page
HEADER = f"{SAMPLE_MARK} | Prepared by the Interlock team for the demo library, not a real supplier"
BUILT = "2026-12-15"
BOARD_KA = 65.0  # MSB-1 rating: "Short-Circuit Rating: 65,000 A rms symmetrical, fully rated" (ours_spec p. 4)
LIQUID_TOLERANCE = 0.075  # IEEE C57.12.00, liquid-immersed above 2.5 %Z (README; interfaces.py)
BOARD_MAIN_A = 4000  # MSB-1 "Main Breaker: 4000 A" (ours_spec p. 4)

# Each SAMPLE unit differs from the spec-compliant submittal rows only in these printed lines.
# K1 rev 3.2 R5: ALT-A uses the hero rev0 wording for both lines ("Impedance: 6.50 percent",
# make_demo.py:148; make_demo.MINIMUM "Guaranteed minimum impedance 6.25 percent"); its minimum is
# 7.00 less the IEEE C57.12.00 liquid-immersed tolerance (x 0.925). ALT-B uses the hero rev1 line
# (make_demo.py:147) and prints no minimum, so code applies that tolerance: 55.7 kA and 67.84 kA (K1 4.1).
SAMPLES = {
    "sample_t1_alt_a": {"model": "ALT-A", "impedance": "7.00", "minimum": "6.475",
                        "quote": "Impedance: 7.00 percent",
                        "story": "passes compliance and fault duty"},
    "sample_t1_alt_b": {"model": "ALT-B", "impedance": "5.75", "minimum": None,
                        "quote": "Impedance: 5.75 percent (tolerance per IEEE C57.12.00)",
                        "story": "fails fault duty into MSB-1"},
}
MINIMUM_PAGE = 1  # as make_demo.MINIMUM
NOT_PRINTED = "not printed"

# K1 contract 4.1: the 8 labelled sheets of 1.6 plus two unlabelled transformer sheets.
# Manufacturer is data/sources.json "publisher"; model is shortened from its "what".
REAL = [
    ("atlascopco_qas70_reference_us", "generator", "QAS 70 mobile diesel generator (US product reference)"),
    ("cummins_nas6613_bseries_bypass", "ats", "PowerCommand B-Series bypass-isolation transfer switch (NAS-6613)"),
    ("cummins_otpc_s1270", "ats", "OTPC transfer switch (S-1270)"),
    ("cws_750_3p_12470_480y", "transformer", "750 kVA pad-mounted, 12470 V delta to 480Y/277 V"),
    ("eaton_padmount_ca202003en", "transformer", "Pad-mounted compartmental transformers, 45 to 10,000 kVA (CA202003EN)"),
    ("generac_mdg75df4_specsheet", "generator", "MDG75DF4 mobile diesel generator"),
    ("generac_psts_1600_5000a_ct", "ats", "Power Series transfer switch 1,600-5,000 A, closed transition"),
    ("liebert_apm2_sl71300", "ups", "Liebert APM2 (SL-71300)"),
    ("liebert_nx_10-30kva_sl25220", "ups", "Liebert NX 10-30 kVA (SL-25220)"),
    ("xenerpower_1500kva_datasheet", "transformer", "1,500 kVA three-phase pad-mounted"),
]

SCHEDULE_ACTIVITY = "Energise main switchboard MSB-1"  # K1 contract 3.4 example row


def minimum_quote(minimum: str) -> str:
    return f"Guaranteed minimum impedance {minimum} percent"  # make_demo.MINIMUM wording


def sample_rows(spec: dict) -> list[dict]:
    """The approved-design transformer rows, with the SAMPLE unit's own printed values."""
    rows = make_demo.supplier_rows(make_demo.requirements(), "transformer")
    assert spec["impedance"] in spec["quote"]
    printed = {"impedance_pct": (spec["quote"], spec["impedance"]),
               "temperature_rise": ("Temperature Rise: 65 degrees C", "65"),
               "warranty": ("Core and coil warranty: 5 years", "5")}
    for row in rows:
        if row["parameter"] in printed:
            row["quote"], row["value"] = printed[row["parameter"]]
    assert all(row["page"] in (1, 2, 3) for row in rows)
    return rows


def sheet_pages(model: str, minimum: str | None, rows: list[dict]) -> list[list[str]]:
    pages = [[f"SAMPLE | Model {model}", "Manufacturer: SAMPLE",
              "T1 alternative: 3,000 kVA pad-mounted transformer data sheet"], [], []]
    for row in rows:
        if row["quote"] not in pages[row["page"] - 1]:
            pages[row["page"] - 1].append(row["quote"])
    if minimum is not None:
        pages[MINIMUM_PAGE - 1].append(minimum_quote(minimum))
    pages[2].append(make_demo.ADDED.replace("shall include", "includes"))  # rev1 spec addition, met too
    return pages


def write_pdf(path: Path, pages: list[list[str]]) -> None:
    """make_demo.write_pdf layout, with the SAMPLE mark in the header and footer of every page."""
    with pymupdf.open() as pdf:
        for number, lines in enumerate(pages, 1):
            page = pdf.new_page(width=612, height=792)
            page.insert_text((30, 28), HEADER, fontsize=7)
            page.draw_line((30, 38), (582, 38), color=(0.4, 0.4, 0.4))
            page.insert_text((30, 770), f"{SAMPLE_MARK} | Page {number} of {len(pages)}", fontsize=8)
            y = 65
            for line in lines:
                height = page.insert_textbox(pymupdf.Rect(36, y, 576, y + 42), line,
                                             fontsize=11, fontname="helv", lineheight=1.3)
                if height < 0 or y + 42 >= 750:
                    raise ValueError(f"Content does not fit: {path.name} page {number}: {line}")
                y += 31
        pdf.set_metadata({"title": path.stem, "author": "Interlock team (synthetic SAMPLE)"})
        pdf.save(path, garbage=4, deflate=True, no_new_id=True)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def screens(spec: dict, rows: list[dict]) -> dict:
    """The README and interfaces.py arithmetic on the printed values: a stated guaranteed minimum
    %Z is used as is (no tolerance), otherwise the liquid-immersed nominal x 0.925; FLA x 1.25 is
    compared with the next standard size."""
    values = {row["parameter"]: float(row["value"]) for row in rows if row.get("value") is not None}
    fla = values["kva"] * 1000 / (sqrt(3) * values["secondary_v"])
    nominal = float(spec["impedance"])
    zmin = float(spec["minimum"]) if spec["minimum"] is not None else nominal * (1 - LIQUID_TOLERANCE)
    raw = SECONDARY_FACTOR * fla
    return {"kva": values["kva"], "volts": values["secondary_v"], "fla": fla, "nominal": nominal,
            "zmin": zmin, "isc": fla / (zmin / 100) / 1000, "raw": raw,
            "next": next(size for size in STANDARD_AMPS if size >= raw)}


def notes(results: dict[str, dict], tables: dict[str, list[dict]]) -> str:
    pass_line = PASS_FRACTION * BOARD_KA
    lines = ["# Demo candidate library (SAMPLE only): notes", "",
             "Generated by `examples/make_library.py`; do not edit by hand.", "",
             (f"Both SAMPLE sheets print `{SAMPLE_MARK}` in the header and footer of every page. "
             "Manufacturer `SAMPLE`. They are synthetic, made for the `find_equivalents` demo. "
             "Every file here is committed so the canonical replay can load them (K1 4.1)."), "",
             "## Transformer values the screens read (`PARAMS[\"transformer\"]`)", "",
             ("`fault_duty`, `voltage_match`, `secondary_protection` and `ground_fault` read these from the "
             "transformer (`interfaces.RULE_INPUTS`). A value not found adds "
             "`<name>: not found; confirm the parameter`, which blocks `supported`."), "",
             "| Parameter | Unit | sample_t1_alt_a (page: printed) | sample_t1_alt_b (page: printed) | Read by |",
             "|---|---|---|---|---|"]
    first, second = (SAMPLES[doc] for doc in results)
    secondary = "Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz"
    fluid = "Provide natural ester insulating fluid."
    params = [
        ("kva", "kVA", "Capacity Rating: 3000 kVA", None, "fault_duty, secondary_protection"),
        ("primary_v", "V", "Primary Voltage: 13.8 kV delta", None, "secondary_protection (NEC table)"),
        ("secondary_v", "V", secondary, None, "all four"),
        ("secondary_ln_v", "V", secondary, None, "ground_fault (277 V from 480Y/277)"),
        ("phases", "count", secondary, None, "fault_duty, voltage_match, secondary_protection"),
        ("hz", "Hz", secondary, None, "voltage_match"),
        ("impedance_pct", "%", first["quote"], second["quote"], "fault_duty"),
        ("impedance_min_pct", "%", *(minimum_quote(spec["minimum"]) if spec["minimum"] else None
                                     for spec in (first, second)), "fault_duty (used as is when stated)"),
        ("dry_type", "bool (0 = liquid-immersed)", fluid, None, "fault_duty (tolerance basis)"),
    ]
    for name, unit, a, b, used in params:
        page = 2 if name == "dry_type" else 1
        if name == "impedance_min_pct":
            cells = [f"p. {page}: `{quote}`" if quote else NOT_PRINTED for quote in (a, b)]
        else:
            cells = [f"p. {page}: `{a}`", f"p. {page}: `{b or a}`"]
        lines.append(f"| {name} | {unit} | {cells[0]} | {cells[1]} | {used} |")
    lines += ["", ("`dry_type` is read by code from `natural ester` (`submittal._bool_value`), as for the hero "
              "submittals. `secondary_ln_v` is read from the wye rating `480Y/277` only; a separate "
              "line-to-neutral line is not printed, because a quote without the wye rating is rejected."), "",
              "## Expected screens into MSB-1", "",
              ("Board values from the MSB-1 submittal and ours_spec p. 4: `fully rated 65 kA`, "
               f"`Main Breaker: {BOARD_MAIN_A} A`, `System Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz`."),
              f"PASS line = 0.9 x 65 = {pass_line:.1f} kA (our screening margin, `interfaces.PASS_FRACTION`).", ""]
    for doc, result in results.items():
        spec = SAMPLES[doc]
        verdict = ("PASS" if result["isc"] <= pass_line else
                   "INVESTIGATE (above the 58.5 kA PASS line)" if result["isc"] <= BOARD_KA else
                   "INVESTIGATE (above the 65 kA rating)")
        if spec["minimum"] is not None:
            zmin = [(f"printed minimum = {result['nominal']:.2f} x {1 - LIQUID_TOLERANCE:g} = "
                     f"{result['nominal'] * (1 - LIQUID_TOLERANCE):.5f} -> printed {spec['minimum']} %")]
            basis, zshown = "guaranteed minimum used, no tolerance", spec["minimum"]
        else:
            zmin = [(f"no minimum printed: Zmin = {result['nominal']:g} x {1 - LIQUID_TOLERANCE:g} = "
                     f"{result['zmin']:.5f} % (IEEE C57.12.00 liquid-immersed, dry_type 0 from natural ester)")]
            basis, zshown = "liquid tolerance applied by code", f"{result['zmin']:.5f}"
        lines += [f"### {doc} (Model {spec['model']}): {spec['story']}", "", "```", *zmin,
                  f"FLA  = {result['kva']:g} x 1000 / (sqrt(3) x {result['volts']:g}) = {result['fla']:.1f} A",
                  f"Isc  = {result['fla']:.1f} A / {zshown} % = {result['isc']:.2f} kA   ({basis})",
                  (f"1.25 x FLA = {result['raw']:.1f} A; next standard size {result['next']} A "
                  f">= main {BOARD_MAIN_A} A"),
                  "```", "",
                  (f"fault_duty: {verdict}. voltage_match: PASS (480 V <= 480 V, 3 vs 3, 60 vs 60). "
                  "secondary_protection: PASS. ground_fault: INDETERMINATE until the MSB-1 submittal states "
                  "ground-fault protection (D1 adds that line, K1 4.2)."), ""]
    lines += [("Impedance requirement G007 (`>= 5.75 %`), K1 rev 3.2 R5: alt_a prints the hero rev0 "
              "pair, `Impedance: 7.00 percent` and `Guaranteed minimum impedance 6.475 percent`; both are "
              "at or above 5.75. It complies when both lines come back as candidates, as in the recorded "
              "hero rev0 run; a citation of one line alone goes to `needs_human` because the page prints "
              "the other value (`submittal._unreported_conflict`). alt_b prints only the hero rev1 "
              "line, `Impedance: 5.75 percent (tolerance per IEEE C57.12.00)`, and no minimum: no printed "
              "impedance is below 5.75, so nothing makes G007 deviate. Its package then carries "
              "`impedance_min_pct: not found; confirm the parameter`, as hero rev1 does; alt_b is "
              "`falls_short` on fault duty either way."), "",
              "## Requirement -> value printed on each SAMPLE sheet", "",
              ("Requirements are `eval/gold/ours_demo/requirements.jsonl` G001-G035 (transformer). "
              "Words rows print the specification sentence as the supplier's commitment, as the demo "
              "submittals do."), "",
              "| Req | Parameter | Spec asks | sample_t1_alt_a (page: printed) | sample_t1_alt_b (page: printed) |",
              "|---|---|---|---|---|"]
    spec_rows = {row["id"]: row for row in make_demo.requirements()}
    first_rows, second_rows = tables.values()
    for a, b in zip(first_rows, second_rows, strict=True):
        spec = spec_rows[a["id"]]
        asks = spec["quote"] if spec["kind"] == "words" else f"{spec['operator']} {spec['value']} {spec['unit']}"
        lines.append(f"| {a['id']} | {a['parameter']} | {asks} | p. {a['page']}: {a['quote']} | "
                     f"p. {b['page']}: {b['quote']} |")
    lines += ["", (f"Both sheets also print `{make_demo.ADDED.replace('shall include', 'includes')}` (p. 3), "
              "the addition in `ours_spec_rev1`, and the rev1 sound limit of 62 dB is met by `Sound level: 62 dB`."),
              "", "## Real sheets", "",
              ("Listed in `../library_real/library.json`, not here: `sample: false`, `doc` is the bare id "
              "resolved in `data/raw/<id>.pdf` (gitignored), so they cannot replay in CI."), ""]
    return "\n".join(lines) + "\n"


def real_entries() -> list[dict]:
    sources = {row["id"]: row for row in json.loads((REPO / "data/sources.json").read_text(encoding="utf-8"))}
    entries = []
    for doc, kind, model in REAL:
        source = sources[doc]
        local = REPO / "data/raw" / f"{doc}.pdf"
        if local.exists() and sha256(local) != source["sha256"]:
            raise ValueError(f"{local} does not match data/sources.json")
        entries.append({"id": doc, "doc": doc, "type": kind, "manufacturer": source["publisher"],
                        "model": model, "sample": False, "sha256": source["sha256"]})
    return entries


def schedule() -> str:
    """need_by is the hero's required_on_site, so its spare days do not move."""
    project = json.loads((REPO / "examples/demo/project.json").read_text(encoding="utf-8"))
    (date,) = {row["required_on_site"] for row in project["dates"] if row["item"] == "t1"}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["activity", "need_by", "item"])
    writer.writerow([SCHEDULE_ACTIVITY, date, "t1"])
    return out.getvalue()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def generate(root: Path) -> None:
    demo = root / "examples/demo"
    library, real = demo / "library", demo / "library_real"
    for folder in (library, real):
        folder.mkdir(parents=True, exist_ok=True)
    candidates, results, tables = [], {}, {}
    for doc, spec in SAMPLES.items():
        rows = sample_rows(spec)
        path = library / f"{doc}.pdf"
        write_pdf(path, sheet_pages(spec["model"], spec["minimum"], rows))
        candidates.append({"id": doc, "doc": path.name, "type": "transformer", "manufacturer": "SAMPLE",
                           "model": spec["model"], "sample": True, "sha256": sha256(path)})
        results[doc], tables[doc] = screens(spec, rows), rows
    write_json(library / "library.json", {"library": "interlock-demo", "built": BUILT, "candidates": candidates})
    write_json(real / "library.json", {"library": "interlock-demo-real", "built": BUILT,
                                       "candidates": real_entries()})
    (library / "NOTES.md").write_text(notes(results, tables), encoding="utf-8")
    (demo / "ours_schedule.csv").write_text(schedule(), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO)
    generate(parser.parse_args().root)
