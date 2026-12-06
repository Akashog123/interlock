"""Unit parsing and conversion edge cases, plus conservative boundary cases."""
import pytest

from interlock import units
from interlock.units import canonical_unit, convert, parse, parse_value, to_canonical


@pytest.mark.parametrize("prefix", ["up to", "maximum", "max.", "not exceeding", "<=", "\u2264"])
def test_ceiling_metadata(prefix):
    quantity = parse_value(f"{prefix} 0.6 kV")
    assert quantity.value == 600 and quantity.extra["maximum"]


@pytest.mark.parametrize("text", ["maximum current; voltage 600 V", "up to date: 600 V", "600 V maximum"])
def test_ceiling_must_immediately_precede_number(text):
    assert not parse_value(text).extra.get("maximum")


@pytest.mark.parametrize("text", ["500 kVA", "500kVA", "500 KVA", "0.5 MVA", "500,000 VA"])
def test_apparent_power(text):
    q = parse_value(text)
    assert (q.value, q.unit, q.dim) == (500, "kVA", "apparent_power")


@pytest.mark.parametrize("text", ["480Y/277V", "480Y/277 V", "480/277 V"])
def test_wye(text):
    q = parse_value(text)
    assert (q.value, q.unit) == (480, "V")
    assert q.extra == {"line_neutral_v": 277, "wye": True}


@pytest.mark.parametrize("text", ["4.16 kV", "4160V", "4,160 volts"])
def test_voltage(text):
    assert parse_value(text).value == 4160


@pytest.mark.parametrize("text", ["65 kA", "65,000 A", "65,000 amperes rms symmetrical", "65kAIC", "65 kA SCCR", "65000 AIC"])
def test_fault_current(text):
    q = parse_value(text)
    assert q.dim == "current"
    assert (q.value, q.unit) == (65, "kA")
    assert convert(q.value, q.unit, "kA") == 65


@pytest.mark.parametrize("text", ["5.75%", "5.75 percent", "Z = 5.75 %", "5,75 %"])
def test_percent(text):
    assert (parse_value(text).value, parse_value(text).unit) == (5.75, "%")


@pytest.mark.parametrize("text,low,high", [
    ("±7.5%", -7.5, 7.5), ("+/-10%", -10, 10), ("-5% to +10%", -5, 10),
    ("380-415 V", 380, 415), ("380 to 415 V", 380, 415),
    ("380–415 V", 380, 415), ("0.38 kV to 415 V", 380, 415),
])
def test_ranges(text, low, high):
    q = parse_value(text)
    assert (q.value, q.low, q.high) == (None, low, high)
    assert q.reason
    if q.dim == "percent":
        assert q.extra["tolerance_pct"] == (low, high)


def test_frequency():
    assert parse_value("60 Hz").value == 60
    q = parse_value("50/60 Hz")
    assert q.value is None
    assert q.extra["hz_set"] == [50, 60]


@pytest.mark.parametrize("text", ["3 phase, 4 wire", "3Ø 4W", "3ø 4W", "3φ 4W", "3ph 4W", "3-phase, 4 wires"])
def test_phase_and_wires(text):
    quantities = parse(text)
    assert [(q.value, q.unit) for q in quantities] == [(3, "count"), (4, "count")]
    assert quantities[0].extra["phases"] == 3
    assert quantities[1].extra["wires"] == 4


def test_phase_only_and_watts():
    assert parse_value("3-phase").extra["phases"] == 3
    assert parse_value("4 W").dim == "real_power"
    assert parse("3 phase; power is 4 W")[1].dim == "real_power"


@pytest.mark.parametrize("text,value", [("80°C rise", 80), ("150 °C", 150), ("80 degrees C", 80), ("80 C", 80)])
def test_temperature(text, value):
    q = parse_value(text)
    assert (q.value, q.unit, q.dim) == (value, "degC", "temperature")
    assert convert(value, q.unit, "K") is None


@pytest.mark.parametrize("text", ["N/A", "TBD", "by others", "see drawings", ""])
def test_missing(text):
    q = parse_value(text)
    assert q.value is None and q.reason


def test_dimensions_and_conversion():
    assert parse_value("5 kVA").dim != parse_value("5 kV").dim
    assert convert(5, "kVA", "kV") is None
    assert convert(500, "kVA", "MVA") == .5
    assert to_canonical(.5, "MVA") == (500, "kVA")
    assert canonical_unit("amperes") == "kA"
    assert canonical_unit("bananas") is None
    assert to_canonical(5, "bananas") is None
    assert convert(1, "bananas", "V") is None


@pytest.mark.parametrize("text,value", [(".5 kW", .5), ("500 W", .5), (".0005 MW", .5), ("1,500 kVA", 1500), ("1,500.5 kVA", 1500.5)])
def test_other_numbers(text, value):
    assert parse_value(text).value == value


def test_order_and_filter():
    text = "480Y/277 V, 3 phase, 4 wire, 60 Hz, 500 kVA"
    assert [q.dim for q in parse(text)] == ["voltage", "count", "count", "frequency", "apparent_power"]
    assert parse_value(text, "frequency").value == 60
    assert parse_value(text, "temperature") is None


@pytest.mark.parametrize("text", ["5 bananas", "5", "415-380 V", "5 kVA to 6 V", "50/60 A", "1,2,3 V", "120/240 V", "4.16 kV/480 V"])
def test_unresolved(text):
    q = parse_value(text)
    assert q.value is None and q.reason


def test_nonfinite():
    assert to_canonical(float("inf"), "V") is None
    assert convert(float("nan"), "V", "V") is None


@pytest.mark.parametrize("text", ["65,000 rms symmetrical amperes", "65,000 symmetrical amperes",
                                  "65,000 rms amperes", "65 kA rms symmetrical", "65,000 amperes rms symmetrical"])
def test_short_circuit_qualifier_between_number_and_unit(text):
    """EBMUD p98: 'fully rated for a short circuit current of 65,000 rms
    symmetrical amperes' must parse as 65 kA; it is the input of the fault-duty screen."""
    q = parse_value(text, "current")
    assert q is not None and q.value == 65 and q.unit == "kA"


def test_asymmetrical_is_not_treated_as_symmetrical():
    assert parse_value("65,000 asymmetrical amperes", "current") is None


@pytest.mark.parametrize("text", ["65 kA asymmetrical", "65 kA rms asym", "65 kA asym.",
                                  "65,000 A asymmetrical", "65,000 rms asymmetrical amperes"])
def test_asymmetrical_current_is_unparsed(text: str) -> None:
    q = parse_value(text)
    assert q.value is None and q.low is None and q.high is None and q.reason


@pytest.mark.parametrize("text", ["65 kA symmetrical", "65 kA rms sym", "65 kA", "65 KA RMS SYM"])
def test_symmetrical_current_keeps_rating(text: str) -> None:
    q = parse_value(text)
    assert q.value == 65 and q.unit == "kA" and q.reason is None


@pytest.mark.parametrize("unit", ["mW", "mVA", "mVAR"])
def test_milli_is_not_mega(unit: str) -> None:
    q = parse_value(f"5 {unit}")
    assert q.value is None and q.reason
    assert canonical_unit(unit) is None
    assert to_canonical(5, unit) is None
    assert convert(5, unit, "MW" if unit == "mW" else "MVA") is None


@pytest.mark.parametrize("text,value,unit", [("5 MW", 5000, "kW"), ("100 MVA", 100000, "kVA"),
                                           ("500 kVA", 500, "kVA"), ("500 KVA", 500, "kVA")])
def test_printed_mega_and_kilo_units(text: str, value: float, unit: str) -> None:
    q = parse_value(text)
    assert (q.value, q.unit, q.reason) == (value, unit, None)


def test_canonical_inch_is_itself_a_unit():
    # EBMUD p.91: "Width: 70 inches" parsed to "in", and "in" could not be looked up again.
    assert units.canonical_unit("in") == "in" and units.convert(1, "in", "inches") == 1


@pytest.mark.parametrize("text, value", [("1/2-inch minimum", 0.5), ("3/8-in high", 0.375),
                                         ("1-in high, 1/4-in stroke", 1.0), ("8-inch diameter", 8.0)])
def test_fractions_and_hyphenated_inches(text, value):
    q = units.parse(text)[0]
    assert (q.value, q.unit, q.dim) == (value, "in", "length")


def test_inch_abbreviation_needs_the_hyphen():
    # "3 in series" is not three inches.
    assert units.parse("3 in series")[0].dim is None


def test_voltage_and_alternatives_keep_their_slash_meaning():
    assert units.parse("277/480 V")[0].extra["wye"] is True
    assert units.parse("55/65 degrees Celsius")[0].value is None


@pytest.mark.parametrize("text, days", [("8 hours", 8 / 24), ("3 seconds", 3 / 86400), ("30 minutes", 30 / 1440)])
def test_hours_minutes_seconds(text, days):
    q = units.parse(text)[0]
    assert q.dim == "time" and abs(q.value - days) < 1e-12


@pytest.mark.parametrize("text", ["5 s in prose", "5 h insulation", "5 secondsuffix", "5 hoursuffix"])
def test_bare_time_symbols_in_prose_stay_unresolved(text):
    q = units.parse(text)[0]
    assert q.value is None and q.dim is None and q.reason


def test_current_followed_by_s_is_not_seconds():
    q = units.parse("65 kA s")[0]
    assert (q.value, q.unit, q.dim) == (65, "kA", "current")


@pytest.mark.parametrize("source,target,value", [("seconds", "minutes", 1 / 60),
                                               ("minutes", "hours", 1 / 60),
                                               ("hours", "seconds", 3600)])
def test_existing_time_units_convert(source, target, value):
    assert units.convert(1, source, target) == pytest.approx(value)


@pytest.mark.parametrize("text, value, unit, dim", [
    ("1207 kPa", 1207, "kPa", "pressure"), ("175 psig", 175 * 6.894757293168, "kPa", "pressure"),
    ("50,000 pounds per square inch", 50000 * 6.894757293168, "kPa", "pressure"), ("30 MPa", 30000, "kPa", "pressure"),
    ("14.7 L/s", 14.7, "L/s", "flow"), ("233 gpm", 233 * 3.785411784 / 60, "L/s", "flow"),
    ("1000 cfm", 1000 * 28.316846592 / 60, "L/s", "flow"),
    ("1750 RPM", 1750, "rpm", "rotational_speed"), ("1750 r/min", 1750, "rpm", "rotational_speed"),
    ("7.5 HP", 7.5 * 0.745699872, "kW", "real_power"), ("5.2 BHP", 5.2 * 0.745699872, "kW", "real_power"),
    ("10 mil", 0.01, "in", "length"), ("5 microns", 5 / 25400, "in", "length"),
])
def test_mechanical_units(text, value, unit, dim):
    # Winnipeg 45-2012 pump schedule and EBMUD 05 05 19 anchoring: units a pump or civil spec prints.
    q = units.parse(text)[0]
    assert (q.unit, q.dim) == (unit, dim) and q.value == pytest.approx(value, rel=1e-9)


@pytest.mark.parametrize("text", ["4,000 volts per mil", "450 V/mil", "10 kW per ton"])
def test_compound_units_are_not_read_as_their_first_word(text):
    # EBMUD p.74: "4,000 volts per mil" is a dielectric strength, not 4000 V.
    q = units.parse(text)[0]
    assert q.value is None and q.dim is None and "compound" in q.reason


def test_temperature_scales_are_not_converted():
    assert convert(100, "degF", "degC") is None
    assert convert(100, "degC", "degF") is None
    assert convert(100, "degF", "degF") == 100


def test_reinforcing_bar_is_not_a_pressure():
    assert units.parse("Use No. 5 bar at 12 inches")[0].dim is None


@pytest.mark.parametrize("text, value", [("125 kA per mode", 125), ("250 kA per phase", 250), ("2 A per pole", 0.002)])
def test_per_followed_by_a_qualifier_keeps_the_unit(text, value):
    # EBMUD p.102: "125 kA per mode/250 kA per phase" is a current rating; only "per <unit>" is compound.
    q = units.parse(text)[0]
    assert q.value == pytest.approx(value) and q.reason is None


@pytest.mark.parametrize("text,value", [
    ("Minimum: 0 degrees F.", 0), ("Maximum: 100 degrees F.", 100),
    ("100\u00b0F", 100), ("104 deg F", 104), ("40 \u00b0F", 40),
    ("-20 degrees F", -20), ("minus 30 degrees F", -30),
    ("350 degrees Fahrenheit", 350), ("32 degree F", 32), ("40 \u00b0 F", 40),
])
def test_fahrenheit_spellings(text, value):
    q = parse(text)[0]
    assert (q.value, q.unit, q.dim, q.reason) == (value, "degF", "temperature", None)


@pytest.mark.parametrize("text", ["40 F", "Class H", "two sets of keys", "Three NO auxiliary contacts",
                                  "two load tests", "one pole", "4-pole", "2-way", "level 2"])
def test_non_units_stay_unresolved(text):
    q = parse(text)[0]
    assert q.value is None and q.dim is None and q.reason


@pytest.mark.parametrize("text,value", [("1/2%", .5), ("plus 1/2%", .5),
    ("steady state modulation not exceeding plus 1/2%", .5), ("1/3%", 1/3),
    ("3/4 %", .75), ("7/8%", .875)])
def test_proper_percent_fractions(text, value):
    q = parse(text)[0]
    assert (q.value, q.unit, q.reason) == (value, "%", None)


@pytest.mark.parametrize("text", ["plus or minus 1/2%", "10/15%", "0/2%", "2/2%", "1/16%"])
def test_other_percent_slashes_stay_ambiguous(text):
    q = parse(text)[0]
    assert q.value is None and q.reason == "slash values are ambiguous for this unit"


def test_other_slashes_and_ratios_keep_their_meaning():
    assert parse("277/480 V")[0].extra == {"line_neutral_v": 277, "wye": True}
    assert parse("2/3 pitch")[0].value is None
    assert parse("1/20th of ampere hour capacity")[0].value is None
    assert [q.value for q in parse("50-50 water and ethylene glycol")] == [None]


@pytest.mark.parametrize("text,value,unit", [
    ("24 VDC", 24, "VDC"), ("24 Vdc", 24, "VDC"), ("24 V DC", 24, "VDC"),
    ("24 volts DC", 24, "VDC"), ("0.024 kVDC", 24, "VDC"), ("0.024 kV DC", 24, "VDC"),
    # Power ratings printed as plain "V" are AC, so an AC marking reads as V.
    ("120 VAC", 120, "V"), ("120 Vac", 120, "V"), ("120 V AC", 120, "V"), ("120 volts AC", 120, "V"),
    ("0.12 kVAC", 120, "V"), ("0.12 kilovolts AC", 120, "V"),
])
def test_voltage_current_types(text, value, unit):
    q = parse(text)[0]
    assert (q.value, q.unit, q.reason) == (value, unit, None)


@pytest.mark.parametrize("source,target,expected", [
    ("VDC", "VAC", None), ("VAC", "VDC", None), ("VDC", "V", None), ("V", "VDC", None),
    ("VAC", "V", 24), ("V", "VAC", 24),
    ("VDC", "VDC", 24), ("VAC", "VAC", 24), ("kVDC", "VDC", 24000),
])
def test_voltage_types_only_convert_within_their_type(source, target, expected):
    assert convert(24, source, target) == expected
    assert convert(.024, "kVDC", "VDC") == 24


@pytest.mark.parametrize("text,value,unit", [
    ("sub-base, 100-gallon fuel tank", 100, "gal"), ("a 2-hour test", 2/24, "day"),
    ("5-year warranty", 5*365.2425, "day"), ("60-kW", 60, "kW"), ("480-volt", 480, "V"),
])
def test_hyphenated_recognised_units(text, value, unit):
    q = parse(text)[0]
    assert (q.value, q.unit, q.reason) == (value, unit, None)


@pytest.mark.parametrize("value,word", list(enumerate(
    ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"])))
def test_number_words_before_units(value, word):
    q = parse(f"{word} hours")[0]
    assert q.value == pytest.approx(value/24) and q.unit == "day"


@pytest.mark.parametrize("text,value,unit", [("not less than two hours", 2/24, "day"),
    ("three minutes", 3/1440, "day"), ("one year", 365.2425, "day"), ("minus 5 V", -5, "V"),
    ("minus approximately 5 V", 5, "V"), ("plus or minus 5 V", 5, "V")])
def test_number_words_and_sign_scope(text, value, unit):
    q = parse(text)[0]
    assert (q.value, q.unit) == (value, unit)


@pytest.mark.parametrize("text,key,value", [("3-phase", "phases", 3), ("4-wire", "wires", 4)])
def test_hyphenated_phase_and_wire_paths(text, key, value):
    q = parse(text)[0]
    assert (q.value, q.unit, q.extra[key]) == (value, "count", value)


def test_values_of_different_kinds_joined_by_to_are_two_values():
    """A relay's "24 VDC to 120 VAC" is an input and an output, not a range."""
    assert [(q.value, q.unit, q.reason) for q in parse("relays (24 VDC to 120 VAC) as required")] == [
        (24, "VDC", None), (120, "V", None)]
    assert [(q.low, q.high, q.unit) for q in parse("24 V to 120 V")] == [(24, 120, "V")]


@pytest.mark.parametrize("unit, expected", [
    ("V Wye", "V"), ("V Delta", "V"), ("kV grounded wye", "V"), ("V solidly grounded wye", "V"),
    ("kVA delta", None), ("kg wye", None), ("Wye", None),
])
def test_a_winding_connection_after_a_voltage_unit_is_not_part_of_the_unit(unit, expected):
    """Found on a live EBMUD run: a data sheet's "480 / 277 V Wye" came back with unit "V Wye" and the
    transformer's secondary voltage was rejected, so every interface screen waited on it."""
    assert canonical_unit(unit) == expected


@pytest.mark.parametrize("text", ["160 inch-pound impact", "160-in-lb", "160 in-lb", "50 ft-lb", "25 foot pounds"])
def test_torque_is_never_a_length(text):
    """A coating's "160 inch-pound" impact resistance is not 160 inches."""
    assert not any(q.dim == "length" for q in parse(text))


def test_each_voltage_printed_with_its_own_unit_is_its_own_value():
    assert [(q.value, q.unit) for q in parse("rated for 8.3 kV/14.4 kV")] == [(8300, "V"), (14400, "V")]
    q = parse_value("480 V/277 V")  # a balanced wye pair keeps its meaning
    assert (q.value, q.extra["line_neutral_v"]) == (480, 277)


def test_a_qualifier_after_the_unit_keeps_the_voltage():
    assert [(q.value, q.unit) for q in parse("15 kV phase to phase")] == [(15000, "V")]


@pytest.mark.parametrize("text, expected", [
    ('6.0" x 18.0" minimum', [6.0, 18.0]), ("depth of 24\u201d", [24.0]), ('a 2" conduit', [2.0]),
])
def test_inch_mark_after_a_number_is_inches(text, expected):
    assert [(q.value, q.unit) for q in parse(text)] == [(v, "in") for v in expected]


@pytest.mark.parametrize("text", ['see "Table 3"', "see \u201cType 3\u201d"])
def test_a_number_closing_a_quotation_is_not_inches(text):
    assert parse_value(text).dim is None


def test_parser_regressions_stay_fixed():
    assert parse("three phase")[0].extra == {"phases": 3}
    q = parse_value("480Y/277 V")
    assert (q.value, q.extra) == (480, {"line_neutral_v": 277, "wye": True})
