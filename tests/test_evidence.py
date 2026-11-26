"""Evidence table coverage, using only synthetic page text."""
from pathlib import Path

import pytest

from interlock import docs
from interlock.evidence import check_cite, section_ranges
from interlock.schema import Cite, Evidence


def page(text):
    return text + "\nGeneral equipment information and installation instructions."


def cite(quote, number=1):
    # Invalid page/length cases exercise the evidence boundary despite schema validation.
    return Cite.model_construct(doc="ours", page=number, quote=quote, verified=False)


def test_exact_does_not_mutate_evidence():
    original = Evidence(doc="ours", page=1, quote="Rated 500 kVA.", value="500", unit="kVA")
    checked = check_cite(original, [page(original.quote)], value="500", unit="kVA")
    assert checked.ok
    assert not original.verified and original.value == "500"


def test_document_normalisation():
    pages = docs.load(Path(__file__).parent / "fixtures" / "ours_evidence_normalized.json")
    quote = 'The transformer shall provide "efficient" windings at 500 kVA.'
    assert check_cite(cite(quote), pages, "500", "kVA").ok


def test_not_found():
    result = check_cite(cite("Rated 750 kVA."), [page("Rated 500 kVA.")])
    assert not result.ok and result.reason == "quote not found on page 1"


def test_corrected():
    original = cite("Rated 500 kVA.")
    pages = [page("No rating here."), page(original.quote)]
    result = check_cite(original, pages)
    assert result.ok and result.page == 2 and result.page_corrected
    assert "page_corrected" in result.reason
    assert original.page == 1


def test_ambiguous():
    result = check_cite(cite("Rated 500 kVA."), [page("No rating."), page("Rated 500 kVA."), page("Rated 500 kVA.")])
    assert not result.ok and result.needs_human and "ambiguous" in result.reason


def test_cited_page_wins_over_duplicates():
    assert check_cite(cite("Rated 500 kVA."), [page("Rated 500 kVA.")] * 2).ok


def test_missing_value():
    result = check_cite(cite("Capacity Rating:"), [page("Capacity Rating: 500 kVA")], "500", "kVA")
    assert not result.ok and result.reason == "quote does not contain the value"


@pytest.mark.parametrize("quote,value,unit", [
    ("Rated 0.5 MVA.", "500", "kVA"), ("Rated 500 kVA.", "0.5", "MVA"),
    ("Rated 65,000 amperes.", "65", "kA"), ("Rated 4.16 kV.", "4160", "V"),
    ("Rated 5,75 percent.", "5.75", "%"), ("Rated 500 kVA.", "0.5 MVA", None),
    ("Rated 500.", "500", None),  # a bare number with a claimed unit needs that unit on the page: see below
    ("Rated 480Y/277 V.", "277", "V"), ("Frequency 50/60 Hz.", "60", "Hz"),
    ("Rated 5.750001 %.", "5.75", "%"), ("Rated 65 kA.", "65", None),
    ("Range 380-415 V.", "415", None),
    ("Rated 5,75 percent.", "5.75", None),
])
def test_numeric_match(quote, value, unit):
    assert check_cite(cite(quote), [page(quote)], value, unit).ok


@pytest.mark.parametrize("quote,value,unit", [
    ("Rated 15.75%.", "5.75", "%"), ("Rated 650 kA.", "65", "kA"),
    ("Rated 650.", "65", None), ("Rated 5 kV.", "5", "kVA"),
    ("Rated 5 bananas.", "5", "kVA"), ("Rated 5 kV and 65.", "65", "kVA"),
    ("Rated 500 kVA.", "500", "bananas"), ("Rated 500 kVA.", "TBD", "kVA"),
    ("Rated 500 kVA.", "500 kVA", "V"), ("Rated 5.76 %.", "5.75", "%"),
    ("Range 380-415 V.", "400", "V"),
    ("Rated X65.", "65", None), ("Rated 15.75 %.", "5.75", None),
    ("Rated 5 bananas.", "5", None), ("Voltage 120/240 V.", "120", None),
])
def test_numeric_rejection(quote, value, unit):
    result = check_cite(cite(quote), [page(quote)], value, unit)
    assert not result.ok and result.needs_human


@pytest.mark.parametrize("quote,reason", [("", "empty"), ("   ", "empty"), ("Rated...500", "ellipsis"), ("Rated…500", "ellipsis"), ("x" * 301, "300")])
def test_invalid_quote(quote, reason):
    result = check_cite(cite(quote), [])
    assert not result.ok and reason in result.reason


@pytest.mark.parametrize("number", [0, -1, 2])
def test_out_of_range(number):
    result = check_cite(cite("Rated 500 kVA.", number), [page("Rated 500 kVA.")])
    assert not result.ok and result.page is None and "out of range" in result.reason


@pytest.mark.parametrize("text", ["", "Rated 500 kVA."])
def test_empty_page(text):
    result = check_cite(cite("Rated 500 kVA."), [text])
    assert not result.ok and result.needs_human and result.reason == "page has no text layer"


def test_section_bounds_after_correction():
    pages = [page("SECTION 26 12 19 - TRANSFORMERS\nEND OF SECTION"),
             page("SECTION 26 24 13 - SWITCHBOARDS\nRated 500 kVA.\nEND OF SECTION")]
    section = section_ranges(pages)[0][2:]
    result = check_cite(cite("Rated 500 kVA."), pages, section=section)
    assert not result.ok and result.page == 2
    assert result.reason == "outside the section for this package"
    assert check_cite(cite("Rated 500 kVA."), pages, section=(2, 2)).ok


def test_sections():
    assert section_ranges([]) == []
    pages = ["SECTION 26 12 19\n\nPAD-MOUNTED TRANSFORMERS\nSome equipment.",
             "SECTION 26 12 19\nRepeated heading.\nEND OF SECTION",
             "Section 262413 - SWITCHBOARDS\nEND OF SECTION",
             "SECTION 26 24 16 – PANELBOARDS\ncontinued"]
    assert section_ranges(pages) == [
        ("26 12 19", "PAD-MOUNTED TRANSFORMERS", 1, 2),
        ("26 24 13", "SWITCHBOARDS", 3, 3), ("26 24 16", "PANELBOARDS", 4, 4)]


def test_new_section_closes_unterminated_previous():
    pages = ["SECTION 261219 - TRANSFORMERS", "Section 262413 - SWITCHBOARDS"]
    assert [s[2:] for s in section_ranges(pages)] == [(1, 1), (2, 2)]


def test_numbered_section_end():
    pages = ["SECTION 261219 - TRANSFORMERS\nEND OF SECTION 26 12 19", "Appendix"]
    assert section_ranges(pages)[0][2:] == (1, 1)


def test_inline_references_are_not_headings():
    assert section_ranges(["See Section 26 12 19 for transformers."]) == []


def test_related_sections_do_not_split_package():
    pages = [("SECTION 26 12 19\nTRANSFORMERS\nRelated sections:\n1.\n"
             "Section 26 24 13 - Switchboards\n1.2\nREFERENCES"),
             "END OF SECTION", "Section 26 24 13 - SWITCHBOARDS\nEND OF SECTION"]
    assert section_ranges(pages) == [
        ("26 12 19", "TRANSFORMERS", 1, 2), ("26 24 13", "SWITCHBOARDS", 3, 3)]


def test_supplied_flag_does_not_bypass_verification():
    original = Cite(doc="ours", page=1, quote="Not in the document", verified=True)
    assert not check_cite(original, [page("Other text")]).ok


def test_corrected_page_must_have_text_layer():
    result = check_cite(cite("Rated 500 kVA."), [page("Other text"), "Rated 500 kVA."])
    assert not result.ok and result.needs_human


def test_bare_table_number_needs_its_unit_printed_on_the_page() -> None:
    # A table cell "75 (3)" carries its unit in the column header. The claimed unit must be on the page.
    row = "Suction connection size: 75 (3)"
    with_header = ["Pump schedule. Suction mm (in.) Discharge mm (in.).\n" + row]
    without = ["Pump schedule for the hot water system pumps listed below.\n" + row]
    cite = Cite(doc="ours_table", page=1, quote=row)
    assert check_cite(cite, with_header, value="75", unit="mm").ok
    assert not check_cite(cite, without, value="75", unit="mm").ok
    assert not check_cite(cite, with_header, value="75", unit="ft").ok


def test_unparseable_number_list_does_not_crash():
    # "1,2,3" parses to no finite number; it must be skipped, not raise TypeError.
    quote = "Taps at positions 1,2,3, rated 480 V primary."
    assert check_cite(cite(quote), [page(quote)], "480", "V").ok


@pytest.mark.parametrize("quote", ["rated 65 kA", "The switchboard is not rated 65 kA."])
@pytest.mark.parametrize("corrected", [False, True])
def test_negated_page_value_is_rejected(quote: str, corrected: bool) -> None:
    text = "The switchboard is not rated 65 kA. Short-circuit current rating: 42 kA."
    pages = [page("Unrelated data sheet."), page(text)] if corrected else [page(text)]
    result = check_cite(cite(quote), pages, "65", "kA")
    assert not result.ok and result.needs_human
    assert result.page == (2 if corrected else 1)
    assert result.reason == "value is negated in its sentence on the page"


@pytest.mark.parametrize("text,quote,value,unit", [
    ("Rated not less than 65 kA.", "65 kA", "65", "kA"),
    ("Impedance shall not exceed 5.75%.", "5.75%", "5.75", "%"),
    ("The capacity shall not be less than 500 kVA unless approved.", "500 kVA", "500", "kVA"),
    ("No less than 480 V.", "480 V", "480", "V"),
    ("65 kA, not 42 kA.", "65 kA, not 42 kA.", "65", "kA"),
    ("Not rated 42 kA. Rated 65 kA.", "Rated 65 kA.", "65", "kA"),
    ("Not rated 42 kA\nRated 65 kA.", "Rated 65 kA.", "65", "kA"),
    ("Not rated 65 kA; short-circuit current rating: 42 kA.", "42 kA", "42", "kA"),
])
def test_positive_values_and_comparisons_verify(text: str, quote: str, value: str, unit: str) -> None:
    assert check_cite(cite(quote), [page(text)], value, unit).ok


def test_second_value_in_quote_is_negated() -> None:
    quote = "65 kA, not 42 kA."
    result = check_cite(cite(quote), [page(quote)], "42", "kA")
    assert not result.ok and "negated" in result.reason


def test_repeated_value_with_negation_is_ambiguous() -> None:
    quote = "Rated 65 kA, not 65 kA."
    result = check_cite(cite(quote), [page(quote)], "65", "kA")
    assert not result.ok and "negated" in result.reason


@pytest.mark.parametrize("quote,value,unit", [
    ("The switchboard is not rated 65,000 rms symmetrical amperes.", "65", "kA"),
    ("The enclosure is not 1/2-inch thick.", "0.5", "in"),
])
def test_negated_value_keeps_its_position_after_unit_parsing(quote: str, value: str, unit: str) -> None:
    result = check_cite(cite(quote), [page(quote)], value, unit)
    assert not result.ok and "negated" in result.reason


@pytest.mark.parametrize("quote,value,unit", [("Load 5 mW", "5", "MW"),
                                           ("Rating 100 mVA", "100", "MVA"),
                                           ("Rating 5 mVAR", "5", "MVAR")])
@pytest.mark.parametrize("uppercase_quote", [False, True])
def test_printed_milli_unit_cannot_verify_as_mega(quote: str, value: str, unit: str, uppercase_quote: bool) -> None:
    result = check_cite(cite(quote.upper() if uppercase_quote else quote), [page(quote)], value, unit)
    assert not result.ok and result.needs_human


def test_milli_table_header_cannot_supply_a_mega_unit() -> None:
    assert not check_cite(cite("Load: 5"), [page("Heater rating (mW)\nLoad: 5")], "5", "MW").ok


@pytest.mark.parametrize("text,value,unit", [("Rating 500 kVA", "500", "kVA"), ("Heater 5 MW", "5", "MW")])
def test_uppercase_quote_keeps_real_printed_units(text: str, value: str, unit: str) -> None:
    assert check_cite(cite(text.upper()), [page(text)], value, unit).ok


@pytest.mark.parametrize("unit", ["L/s", "r/min"])
def test_bare_table_number_keeps_slash_unit_headers(unit: str) -> None:
    assert check_cite(cite("Rating: 5"), [page(f"Rating ({unit})\nRating: 5")], "5", unit).ok


@pytest.mark.parametrize("quote", ["65 kA asymmetrical", "65 kA rms asym", "65 kA asym.",
                                  "65,000 A asymmetrical"])
def test_asymmetrical_quote_does_not_verify_as_plain_current(quote: str) -> None:
    assert not check_cite(cite(quote), [page(quote)], "65", "kA").ok


# --- Codex review C1: a quote cropped out of a longer number must not verify ---------------------------------

@pytest.mark.parametrize("printed, quote", [
    ("Impedance: 15.75 %", "5.75 %"), ("Impedance: -5.75 %", "5.75 %"), ("Rated 165 kA", "65 kA"),
    ("SCCR 25-65 kA", "65 kA"), ("Capacity 4,000 kVA", "000 kVA"), ("Rated 65 kA", "6"), ("Model B65 unit", "65 unit"),
])
def test_cropped_number_quote_is_not_on_the_page(printed: str, quote: str) -> None:
    result = check_cite(cite(quote), [page(printed)], quote.split()[0], quote.split()[1] if " " in quote else None)
    assert not result.ok


@pytest.mark.parametrize("printed, quote, value, unit", [
    ("Impedance: 5.75 %", "5.75 %", "5.75", "%"), ("(65 kA) rating", "65 kA", "65", "kA"),
    ("Rated 65 kA.", "65 kA", "65", "kA"), ("SCCR: 65 kA, fully rated", "SCCR: 65 kA", "65", "kA"),
])
def test_whole_token_quotes_still_verify(printed: str, quote: str, value: str, unit: str) -> None:
    assert check_cite(cite(quote), [page(printed)], value, unit).ok


# --- Codex review C12: a bare table cell takes only the unit tied to it ---------------------------------------

@pytest.mark.parametrize("printed, quote, unit, ok", [
    ("Width (mm) 90; Weight (kg) 75", "75", "mm", False),  # kg is unknown to our parser but still a unit
    ("Width (mm) 90; Weight (kg) 75", "90", "mm", True),
    ("Width (mm) 90; Weight 75", "75", "mm", False),  # a label with no unit after another cell's unit
    ("Capacity (kVA): 3000", "3000", "kVA", True),
    ("Capacity (kVA)\n3000\n1500", "3000", "kVA", True),  # header line, one kind of unit on the page
    ("Flow (L/s) Head (kPa)\n12.5 150", "12.5", "L/s", False),  # two kinds of unit: which column?
    ("Pressure (psia) 10", "10", "kPa", False),
    ("A. Capacity\n3000 kVA rated\nB. Spare\n3000", "3000", "kVA", True),  # list markers are not amperes
])
def test_bare_number_binds_only_to_its_own_unit(printed: str, quote: str, unit: str, ok: bool) -> None:
    result = check_cite(cite(quote), [page(printed)], quote, unit)
    assert result.ok is ok, result.reason
    if not ok and "check which column" not in result.reason:
        assert result.reason == "quote does not contain the value"
