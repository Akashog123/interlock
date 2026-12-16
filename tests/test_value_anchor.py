"""A cited value matches the number printed on its own unit, not any copy of the digits."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval import corruption
from interlock.evidence import check_cite
from interlock.reverify import verify_citation
from interlock.schema import Cite


def _recheck(quote: str, value: str, unit: str | None, tmp_path: Path, value_max: str | None = None) -> str | None:
    doc = tmp_path / "ours_anchor.json"
    page = quote + "\nGeneral equipment information for this unit and its installation."
    doc.write_text(json.dumps([page]), encoding="utf-8")
    parent = {"kind": "numeric", "value": value}
    if unit is not None:
        parent["unit"] = unit
    if value_max is not None:
        parent["value_max"] = value_max
    return verify_citation({"doc": str(doc), "page": 1, "quote": quote}, parent)


def _boundary(quote: str, value: str, unit: str | None, value_max: str | None = None) -> bool:
    page = quote + "\nGeneral equipment information for this unit and its installation."
    return check_cite(Cite(doc="ours", page=1, quote=quote), [page], value, unit, value_max=value_max).ok


def _accepts(checker: str, quote: str, value: str, unit: str | None, tmp_path: Path,
             value_max: str | None = None) -> bool:
    if checker == "reverify":
        return _recheck(quote, value, unit, tmp_path, value_max) is None
    return _boundary(quote, value, unit, value_max)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_four_phase_does_not_match_four_wire(checker, tmp_path):
    quote = "Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz"
    if checker == "reverify":
        assert _recheck(quote, "4", "phase", tmp_path) == "quote does not contain the value"
    else:
        assert not _boundary(quote, "4", "phase")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_percent_sign_must_be_printed_when_the_fact_is_percent(checker, tmp_path):
    """5.75 with no percent sign is not 5.75 %."""
    quote = "Impedance shall be 5.75 minimum."
    if checker == "reverify":
        assert _recheck(quote, "5.75", "%", tmp_path) == "quote does not contain the value"
    else:
        assert not _boundary(quote, "5.75", "%")


def test_bare_value_does_not_match_a_printed_percent(tmp_path):
    """Dropping the percent unit must not leave the number proved by '5.75 percent'."""
    from interlock import units

    quote = "Impedance shall be 5.75 percent minimum."
    printed = next(occ.unit for occ in units.occurrences(quote) if occ.number == 5.75)
    assert units.canonical_unit(printed) == "%"
    assert units.percent_agrees(None, printed) is False
    assert _recheck(quote, "5.75", None, tmp_path) == "quote does not contain the value"
    assert not _boundary(quote, "5.75", None)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote", ["480Y", "480Y/277 V"])
def test_wye_voltage_is_volts_not_amperes(checker, quote, tmp_path):
    if checker == "reverify":
        assert _recheck(quote, "480", "V", tmp_path) is None
        assert _recheck(quote, "480", "A", tmp_path) == "quote does not contain the value"
    else:
        assert _boundary(quote, "480", "V")
        assert not _boundary(quote, "480", "A")


def test_equal_numbers_keep_the_unit_on_their_own_span(tmp_path):
    """5 % and 5 A are different occurrences. Equality must not move the unit."""
    from interlock import units

    quote = "5 % ; 5 A"
    fives = [occ for occ in units.occurrences(quote) if occ.number == 5]
    assert [(occ.start, units.canonical_unit(occ.unit)) for occ in fives] == [(0, "%"), (6, "kA")]
    assert fives[0].start != fives[1].start
    assert _recheck(quote, "5", "%", tmp_path) is None
    assert _recheck(quote, "5", "V", tmp_path) == "quote does not contain the value"
    assert _boundary(quote, "5", "%")
    assert not _boundary(quote, "5", "V")


def test_range_unit_stays_on_both_ends_when_another_equal_number_exists(tmp_path):
    from interlock import units

    quote = "5 to 6 % ; 5 kVA"
    fives = [occ for occ in units.occurrences(quote) if occ.number == 5]
    percent = next(occ for occ in fives if units.canonical_unit(occ.unit) == "%")
    power = next(occ for occ in fives if units.canonical_unit(occ.unit) == "kVA")
    assert percent.range_id is not None and percent.start != power.start
    assert power.range_id is None
    assert _recheck(quote, "5", "%", tmp_path) is None
    assert _boundary(quote, "5", "%")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("unit", ["degF", "A"])
def test_recognised_temperature_rejects_another_dimension(checker, unit, tmp_path):
    quote = "Temperature Rise: 65 \u00b0C maximum"
    if checker == "reverify":
        assert _recheck(quote, "65", unit, tmp_path) == "quote does not contain the value"
        assert _recheck(quote, "65", "degC", tmp_path) is None
    else:
        assert not _boundary(quote, "65", unit)
        assert _boundary(quote, "65", "degC")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_phase_and_wire_do_not_match_volts(checker, tmp_path):
    quote = "3 phase 4 wire"
    if checker == "reverify":
        assert _recheck(quote, "4", "V", tmp_path) == "quote does not contain the value"
        assert _recheck(quote, "4", "wire", tmp_path) is None
    else:
        assert not _boundary(quote, "4", "V")
        assert _boundary(quote, "4", "wire")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_contextual_wire_beats_literal_watts(checker, tmp_path):
    quote = "3 PH 4 W"
    if checker == "reverify":
        assert _recheck(quote, "4", "wire", tmp_path) is None
        assert _recheck(quote, "4", "W", tmp_path) == "quote does not contain the value"
    else:
        assert _boundary(quote, "4", "wire")
        assert not _boundary(quote, "4", "W")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_decimal_comma_percent_matches_the_same_magnitude(checker, tmp_path):
    quote = "Rated 5,75 percent."
    if checker == "reverify":
        assert _recheck(quote, "5.75", "%", tmp_path) is None
    else:
        assert _boundary(quote, "5.75", "%")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_footnote_marker_is_not_a_rating(checker, tmp_path):
    quote = "[1] 65 kA"
    if checker == "reverify":
        assert _recheck(quote, "1", "kA", tmp_path) == "quote does not contain the value"
        assert _recheck(quote, "65", "kA", tmp_path) is None
    else:
        assert not _boundary(quote, "1", "kA")
        assert _boundary(quote, "65", "kA")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("value,unit,ok", [("480", "V", True), ("277", "V", True), ("480", "A", False)])
def test_bare_wye_pair_is_two_voltages(checker, value, unit, ok, tmp_path):
    quote = "480Y/277"
    if checker == "reverify":
        reason = _recheck(quote, value, unit, tmp_path)
        assert (reason is None) is ok
    else:
        assert _boundary(quote, value, unit) is ok


def test_fraction_keeps_the_unit_on_the_rewritten_number(tmp_path):
    from interlock import units

    quote = "Pipe cap, 1/2-inch minimum"
    halves = [occ for occ in units.occurrences(quote) if abs(occ.number - 0.5) < 1e-9]
    assert len(halves) == 1 and units.canonical_unit(halves[0].unit) == "in"
    assert not any(occ.number in (1, 2) for occ in units.occurrences(quote))
    assert _recheck(quote, "0.5", "inch", tmp_path) is None
    assert _recheck(quote, "1", "inch", tmp_path) == "quote does not contain the value"
    assert _boundary(quote, "0.5", "inch")
    assert not _boundary(quote, "1", "inch")


def test_range_endpoints_are_checked_as_one_printed_range(tmp_path):
    quote = "Impedance shall be 5 to 6 % at rated load."
    assert _recheck(quote, "5", "%", tmp_path, value_max="6") is None
    assert _recheck(quote, "6", "%", tmp_path) is None
    assert _recheck(quote, "6", "%", tmp_path, value_max="6") == "quote does not contain the value"
    assert check_cite(Cite(doc="ours", page=1, quote=quote), [quote + "\nGeneral equipment information."],
                      "5", "%", value_max="6").ok
    assert not check_cite(Cite(doc="ours", page=1, quote=quote), [quote + "\nGeneral equipment information."],
                          "6", "%", value_max="6").ok


@pytest.mark.parametrize("quote,value,unit,value_max", [
    ("2. After adjustable time delay period of 0 to 60 seconds.", "0", "seconds", "60"),
    ("2. After adjustable time delay period of 0 to 1,800 seconds.", "0", "seconds", "1800"),
    ("Top liquid thermometer, dial-type, 0-120 degrees Celsius scale", "0", "degrees Celsius", "120"),
    ("Pressure vacuum gauge, -10 psig to +10 psig scale", "-10", "psig", "10"),
    ("4. Minimum efficiency: 92% at 50 to 110% of nominal standby rating, less than 30", "50", "%", "110"),
    ("Cool down time delay 0-15 minute adjustable.", "0", "minute", "15"),
    ("0 to 95%, non-condensing.", "0", "%", "95"),
])
def test_saved_printed_ranges_still_match(quote, value, unit, value_max, tmp_path):
    assert _recheck(quote, value, unit, tmp_path, value_max=value_max) is None


def test_tolerance_prints_both_signs(tmp_path):
    """±7.5% is the band around zero. Each end is printed; the two ends are not a range."""
    quote = "Tolerance shall be ±7.5%."
    assert _recheck(quote, "7.5", "%", tmp_path) is None
    assert _recheck(quote, "-7.5", "%", tmp_path) is None
    assert _boundary(quote, "7.5", "%")
    assert _boundary(quote, "-7.5", "%")


def test_wye_label_is_the_line_voltage():
    """A saved "480Y/277" claim is the 480 V line voltage, and not 480 kV."""
    quote = "System Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz"
    assert _boundary(quote, "480Y/277", "V")
    assert not _boundary(quote, "480Y/277", "kV")
    assert not _boundary(quote, "480Y/277", "A")


def test_inch_pound_impact_keeps_the_independent_reading(tmp_path):
    """The re-check still reads the printed 160. The boundary check does not call it 160 inches."""
    quote = ("The coating shall be resistant to transformer oils and shall withstand a minimum "
             "160 inch-pound impact per ASTM D2794.")
    assert _recheck(quote, "160", "in", tmp_path) is None
    assert not _boundary(quote, "160", "in")
    assert not _boundary(quote, "160", None)


def test_bare_table_cell_keeps_its_column_unit():
    row = "Suction connection size: 75 (3)"
    pages = ["Pump schedule. Suction mm (in.) Discharge mm (in.).\n" + row]
    cite = Cite(doc="ours", page=1, quote=row)
    assert check_cite(cite, pages, "75", "mm").ok
    assert not check_cite(cite, pages, "75", "ft").ok


@pytest.mark.parametrize("quote,value,unit", [
    ("Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz", "480", "V"),
    ("Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz", "277", "V"),
    ("Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz", "3", "count"),
    ("Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz", "4", "count"),
    ("Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz", "4", "wire"),
    ("Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz", "3", "phase"),
    ("Secondary Rating: 480Y/277 V, 3 phase, 4 wire, 60 Hz", "60", "Hz"),
    ("Impedance shall be 5.75 percent minimum.", "5.75", "%"),
    ("Impedance shall be 5.75%.", "5.75", "%"),
    ("Impedance shall be 5 to 6 % at rated load.", "5", "%"),
    ("Primary Voltage: 13.8 kV delta", "13800", "V"),
    ("Capacity Rating: 3000 kVA", "3000", "kVA"),
    ("Short-Circuit Rating: 65,000 A rms symmetrical", "65", "kA"),
    ("Temperature Rise: 65 degrees C", "65", "degC"),
    ("Core and coil warranty shall be 5 years minimum.", "5", "years"),
    ("Pipe cap, 1/2-inch minimum", "0.5", "inch"),
    ("steady state modulation not exceeding plus 1/2%", "0.5", "%"),
    ("Frequency Hz 60", "60", "Hz"),
    ("System Voltage: VDC 12", "12", "VDC"),
])
def test_correct_printed_forms_still_match(quote, value, unit, tmp_path):
    assert _recheck(quote, value, unit, tmp_path) is None
    assert _boundary(quote, value, unit)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,low,high,unit", [
    ("Voltage shall be between 380 and 415 V.", "380", "415", "V"),
    ("Impedance 5 % min, 6 % max", "5", "6", "%"),
    ("Tolerance shall be \u00b17.5%.", "-7.5", "7.5", "%"),
])
def test_range_is_two_printed_occurrences(checker, quote, low, high, unit, tmp_path):
    assert _accepts(checker, quote, low, unit, tmp_path, high)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_identical_ends_are_not_a_printed_range(checker, tmp_path):
    quote = "Impedance shall be 5 to 6 % at rated load."
    assert not _accepts(checker, quote, "6", "%", tmp_path, "6")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value", [
    ("Impedance (%): 5.75", "5.75"),
    ("Impedance (%) 5.75", "5.75"),
    ("%Z 5.75", "5.75"),
    ("Efficiency (%) | 98.5", "98.5"),
])
def test_bare_cell_under_a_percent_header(checker, quote, value, tmp_path):
    assert _accepts(checker, quote, value, "%", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value,unit,ok", [
    ("Rated 1.5E6 VA", "1.5", "VA", False),
    ("Rated 1.5E6 VA", "1.5", "kVA", False),
    ("Rated 1.5E6 VA", "1500", "kVA", True),
    ("Rated 2E3 kVA", "2", "kVA", False),
    ("Rated 1.2e-3 A", "1.2", "A", False),
    ("Insulation 1.0E9 ohm", "1e9", "ohm", True),
])
def test_scientific_notation_is_a_plain_decimal(checker, quote, value, unit, ok, tmp_path):
    assert _accepts(checker, quote, value, unit, tmp_path) is ok


def test_negated_range_is_rejected():
    quote = "Impedance shall not be 5 to 6 %."
    page = quote + "\nGeneral equipment information for this unit and its installation."
    result = check_cite(Cite(doc="ours", page=1, quote=quote), [page], "5", "%", value_max="6")
    assert not result.ok and "negated" in result.reason


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("value,unit,ok", [("75", "mm", False), ("75", "kg", True)])
def test_repeated_digits_keep_the_column_unit(checker, value, unit, ok, tmp_path):
    quote = "Length (mm): 75.5; Weight (kg): 75"
    assert _accepts(checker, quote, value, unit, tmp_path) is ok


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,claims", [
    ("120/240 V", (("120", "V"), ("240", "V"))),
    ("4.16 kV/480 V", (("4.16", "kV"), ("480", "V"))),
    ("600/347 V", (("600", "V"), ("347", "V"))),
    ("13.2/7.62 kV", (("13.2", "kV"), ("7.62", "kV"))),
    ("208/220V", (("208", "V"), ("220", "V"))),
    ("480 V +10 %/-15 %", (("480", "V"), ("+10", "%"), ("-15", "%"))),
    ("40 to -20 \u00b0C", (("40", "degC"), ("-20", "degC"))),
])
def test_slash_and_compound_values_keep_each_printed_unit(checker, quote, claims, tmp_path):
    for value, unit in claims:
        assert _accepts(checker, quote, value, unit, tmp_path), (quote, value, unit)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value,unit", [
    ("2000/5 A", "2000", "A"),
    ("2000/5 A", "5", "A"),
    ("480/3/60", "480", "V"),
    ("480/3/60", "60", "Hz"),
    ("480/3/60", "3", "count"),
])
def test_ct_ratio_and_untyped_triple_slash_stay_closed(checker, quote, value, unit, tmp_path):
    """2000/5 A is a CT ratio. 480/3/60 is not three ratings. Both fail closed."""
    assert not _accepts(checker, quote, value, unit, tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote", ["65kAIC", "65 kAIC"])
@pytest.mark.parametrize("unit,ok", [("A", False), ("kA", True)])
def test_kaic_is_kiloamperes(checker, quote, unit, ok, tmp_path):
    assert _accepts(checker, quote, "65", unit, tmp_path) is ok


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_unrecognised_word_is_not_an_electrical_unit(checker, tmp_path):
    assert not _accepts(checker, "Rated 5 bananas", "5", "kVA", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote", ["Rated 480 VAC", "480Y/277 VAC"])
def test_printed_vac_satisfies_claimed_volts(checker, quote, tmp_path):
    assert _accepts(checker, quote, "480", "V", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_tolerance_to_span_is_the_printed_range(checker, tmp_path):
    """±a to b is the span from a to b. It is not the symmetric band around a."""
    quote = "Field selectable ±0.5 to 5.0 Hz."
    assert _accepts(checker, quote, "0.5", "Hz", tmp_path, "5.0")
    assert _accepts(checker, quote, "5.0", "Hz", tmp_path)
    assert not _accepts(checker, quote, "-0.5", "Hz", tmp_path, "0.5")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_tolerance_to_span_keeps_the_upper_percent(checker, tmp_path):
    assert _accepts(checker, "±5 to 10 %", "10", "%", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_plain_tolerance_still_verifies_both_signs(checker, tmp_path):
    quote = "±5%"
    assert _accepts(checker, quote, "-5", "%", tmp_path, "5")
    assert _accepts(checker, quote, "5", "%", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value,unit", [
    ("Output voltage 380/400/415 V", "380", "V"),
    ("Output voltage 380/400/415 V", "400", "V"),
    ("Output voltage 380/400/415 V", "415", "V"),
    ("380/400/415 VAC", "400", "VAC"),
    ("380/400/415/480 V", "480", "V"),
])
def test_slash_list_with_a_following_unit_emits_every_number(checker, quote, value, unit, tmp_path):
    assert _accepts(checker, quote, value, unit, tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("value", ["12", "15", "2026"])
def test_date_slash_list_stays_closed(checker, value, tmp_path):
    assert not _accepts(checker, "Dated 12/15/2026", value, None, tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value,unit,ok", [
    ("Runtime at 50% 24", "24", "min", True),
    ("Runtime at 50% 24", "24", "%", False),
    ("Load 100% 75", "75", None, True),
    ("Load 100% 75", "75", "%", False),
    ("Load 100%: 75", "75", None, True),
    ("Load 100%: 75", "75", "%", False),
])
def test_leading_percent_does_not_tag_the_next_number(checker, quote, value, unit, ok, tmp_path):
    assert _accepts(checker, quote, value, unit, tmp_path) is ok


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote", ["Impedance (%Z): 5.75", "Impedance (Z%): 5.75"])
def test_percent_inside_a_header_label_is_percent(checker, quote, tmp_path):
    assert _accepts(checker, quote, "5.75", "%", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value,unit", [
    ("Voltage: 480 nominal", "480", "V"),
    ("Voltage: 480 nominal, 3 phase", "480", "V"),
    ("Impedance (%) 5.75 nominal", "5.75", "%"),
    ("Weight (kg) 75 approx", "75", "kg"),
])
def test_qualifier_lets_the_header_bind(checker, quote, value, unit, tmp_path):
    assert _accepts(checker, quote, value, unit, tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("value,unit,ok", [
    ("75", "kg", True),
    ("120", "mm", True),
    ("120", "kg", False),
    ("75", "mm", False),
])
def test_adjacent_column_headers_bind_their_own_numbers(checker, value, unit, ok, tmp_path):
    quote = "Weight (kg) 75 Height (mm) 120"
    assert _accepts(checker, quote, value, unit, tmp_path) is ok


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_recognised_printed_unit_rejects_a_different_unknown_claim(checker, tmp_path):
    """120 mm is a length. A claim of 120 kg is a different spelling and does not match."""
    assert not _accepts(checker, "Rated 120 mm", "120", "kg", tmp_path)
    assert _accepts(checker, "Rated 120 kg", "120", "kg", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("value", ["+10", "-15"])
def test_signed_ends_share_the_trailing_unit(checker, value, tmp_path):
    assert _accepts(checker, "Voltage +10/-15 %", value, "%", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote", [
    "Feeder 2/0 AWG copper",
    "Feeder 1/0 AWG copper",
    "Feeder 4/0 AWG",
])
@pytest.mark.parametrize("value", ["2", "1", "4"])
def test_awg_slash_zero_is_not_that_gauge(checker, quote, value, tmp_path):
    """2/0, 1/0 and 4/0 are wire sizes. They are not 2 AWG, 1 AWG or 4 AWG."""
    assert not _accepts(checker, quote, value, "AWG", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_plain_awg_size_still_matches(checker, tmp_path):
    assert _accepts(checker, "Ground #6 AWG", "6", "AWG", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_unrecognised_unit_range_keeps_both_ends(checker, tmp_path):
    """10-20 kg prints both ends. The re-check accepts 20 kg and the span 10..20 kg."""
    from interlock import units

    quote = "Weight 10-20 kg"
    ends = [occ for occ in units.occurrences(quote) if occ.number in (10, 20)]
    assert [(occ.number, occ.unit) for occ in ends] == [(10, "kg"), (20, "kg")]
    assert ends[0].range_id is not None and ends[0].range_id == ends[1].range_id
    assert _accepts(checker, quote, "20", "kg", tmp_path)
    assert _accepts(checker, quote, "10", "kg", tmp_path, "20")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value,unit", [
    ("Issued 12/15/2026 A", "15", "A"),
    ("Issued 12/15/2026 A", "12", "A"),
    ("Issued 12/15/2026 A", "2026", "A"),
    ("Dated 3/4/2025 V2", "4", "V"),
    ("Dated 3/4/2025 V2", "3", "V"),
    ("Dated 3/4/2025 V2", "2025", "V"),
    ("15/12/2026 A", "15", "A"),
    ("15/12/2026 A", "12", "A"),
    ("15/12/2026 A", "2026", "A"),
])
def test_date_followed_by_a_unit_letter_is_not_a_rating(checker, quote, value, unit, tmp_path):
    assert not _accepts(checker, quote, value, unit, tmp_path)


def test_date_followed_by_a_unit_letter_parses_no_quantity():
    from interlock import units

    for quote in ("Issued 12/15/2026 A", "Dated 3/4/2025 V2", "15/12/2026 A"):
        assert units.occurrences(quote) == ()
        for quantity in units.parse(quote):
            assert quantity.value is None and quantity.low is None and quantity.high is None
            assert "number" not in quantity.extra


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value,unit", [
    ("12/24/48 VDC", "48", "VDC"),
    ("3/6/12 A", "12", "A"),
    ("12/24/48 V", "24", "V"),
])
def test_two_digit_list_with_a_unit_is_a_rating(checker, quote, value, unit, tmp_path):
    """A recognised unit after a 2-digit last part is a catalogue, not a year."""
    assert _accepts(checker, quote, value, unit, tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("value", ["60", "50", "25"])
def test_two_digit_frequency_list_is_not_a_date(checker, value, tmp_path):
    """60/50/25 Hz is a catalogue. The last part has 2 digits and is still not a year."""
    assert _accepts(checker, "Freq 60/50/25 Hz", value, "Hz", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_tolerance_on_both_ends_is_the_printed_span(checker, tmp_path):
    """A ± on both ends is the span 0.5 to 5.0, not the symmetric band around 0.5."""
    quote = "Sync \u00b10.5 to \u00b15.0 Hz"
    assert _accepts(checker, quote, "0.5", "Hz", tmp_path, "5.0")
    assert not _accepts(checker, quote, "-0.5", "Hz", tmp_path, "0.5")


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
@pytest.mark.parametrize("quote,value", [
    ("65 \u00b0C rise over 40 \u00b0C ambient", "40"),
    ("Insulation class 220 \u00b0C, 150 \u00b0C rise", "220"),
    ("Ambient 40 \u00b0C, rise 65", "40"),
])
def test_kelvin_claim_against_printed_celsius_is_rejected(checker, quote, value, tmp_path):
    """A claim in K does not match a printed °C, including where the quote says rise."""
    assert not _accepts(checker, quote, value, "K", tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_unitless_span_keeps_the_upper_end(checker, tmp_path):
    assert _accepts(checker, "\u00b110 to 20", "20", None, tmp_path)


@pytest.mark.parametrize("checker", ["reverify", "boundary"])
def test_header_unit_covers_a_qualified_sibling(checker, tmp_path):
    assert _accepts(checker, "Size (mm): 75 typical, 120 max", "120", "mm", tmp_path)


def test_gold_numeric_facts_still_pass():
    """Every correct cited fact in the two synthetic sets keeps its value on its unit."""
    for name in ("ours_demo", "ours_selftest"):
        gold = corruption.GOLD / name
        for fact in corruption.facts(name):
            if fact.get("kind") == "words" or "value" not in fact:
                continue
            pages = corruption.pages_for(fact["doc"], gold)
            assert corruption._reverify(fact, gold), fact["id"]
            assert corruption._boundary(fact, pages), fact["id"]
