"""Hand calculations and adversarial boundaries for the interface screens."""
from math import sqrt

import pytest

from interlock import interfaces as rules
from interlock.schema import PARAMS, Cite, Link, PackageRecord, PackageValue


def package(name: str, kind: str, **values: float) -> PackageRecord:
    """Build synthetic canonical inputs with independently verified cites."""
    return PackageRecord(package=name, type=kind, doc="ours_interfaces", values={
        key: PackageValue(value=value, unit=PARAMS[kind].get(key, {"wires": "count", "phases": "count", "hz": "Hz"}.get(key)),
                          cite=Cite(doc="ours_interfaces", page=index, verified=True,
                                    quote=f"{key}: {value}"))
        for index, (key, value) in enumerate(values.items(), 1)
    })


def transformer(kva: float = 3000, **values: float) -> PackageRecord:
    return package("source", "transformer", **{
        "kva": kva, "secondary_v": 480, "impedance_pct": 5.75, "phases": 3, "hz": 60, "dry_type": 0,
        **values,
    })


def board(**values: float) -> PackageRecord:
    return package("board", "switchboard", **{
        "sccr_ka": 65, "voltage_v": 480, "main_breaker_a": 600, "phases": 3,
        "hz": 60, "series_rated": 0, **values,
    })


def voltage_pair() -> tuple[PackageRecord, PackageRecord]:
    return transformer(), package("load", "chiller", voltage_v=460, phases=3, hz=60)


def ups_pair() -> tuple[PackageRecord, PackageRecord]:
    return transformer(wires=4), package(
        "ups", "ups", bypass_v_min=460, bypass_v_max=500, bypass_hz_min=59,
        bypass_hz_max=61, phases=3, wires=4)


def feeder_pair() -> tuple[PackageRecord, PackageRecord]:
    return (package("feeder", "feeder", ampacity_a=100, ocpd_a=125),
            package("chiller", "chiller", mca_a=100, mocp_a=125))


def generator_pair() -> tuple[PackageRecord, PackageRecord]:
    return (package("generator", "generator", kva=500, voltage_v=480, phases=3, hz=60, subtransient_x_pct=12),
            package("transfer", "ats", voltage_v=480, phases=3, hz=60, ampere_a=800, wcr_ka=42))


def ground_pair() -> tuple[PackageRecord, PackageRecord]:
    return transformer(secondary_ln_v=277), board(main_breaker_a=1200, gfp=1)


def caller(source: PackageRecord, load: PackageRecord) -> Link:
    return Link(from_package=source.package, to_package=load.package, source="caller")


def test_spec_demo_substitution() -> None:
    out = rules.fault_duty(transformer(), board())
    assert (out.result, out.state, out.limit, out.margin_pct) == (67.8, "INVESTIGATE", 65, -4.4)
    assert out.action == rules.FAULT_CONFIRM_ACTION
    assert "3000 x 1000" in out.calc and "5.75 x 0.925" in out.calc


def test_spec_utility_500_mva() -> None:
    out = rules.fault_duty(transformer(), board(), package("utility", "utility", fault_mva=500))
    assert (out.result, out.state) == (61.0, "INVESTIGATE")
    assert "58.5" in out.calc and "reactance-only" in " ".join(out.assumptions)
    assert "utility treated as unlimited" not in out.assumptions
    assert any(item.name == "fault_mva" for item in out.inputs)


def test_spec_guaranteed_minimum() -> None:
    out = rules.fault_duty(transformer(impedance_min_pct=5.75), board())
    assert (out.result, out.state) == (62.8, "INVESTIGATE")
    assert any("guaranteed minimum" in item for item in out.assumptions)


def test_spec_small_transformer() -> None:
    out = rules.fault_duty(transformer(kva=500), board())
    assert (out.result, out.state) == (11.3, "PASS")


def test_spec_calibration() -> None:
    out = rules.fault_duty(transformer(kva=1500), board())
    assert (out.result, out.state) == (33.9, "PASS")
    assert out.result >= 28.71


@pytest.mark.parametrize("rating, state", [(42, "INDETERMINATE"), (80, "PASS"), (30, "INVESTIGATE")])
def test_unknown_fault_phase_checks_both_verdicts(rating: float, state: str) -> None:
    source = transformer(kva=1500, impedance_min_pct=5)
    del source.values["phases"]
    out = rules.fault_duty(source, board(sccr_ka=rating))
    assert out.state == state
    assert ("phase count" in out.needs) == (state == "INDETERMINATE")
    explanation = " ".join(out.assumptions)
    assert "three-phase" in explanation and "36.1 kA" in explanation
    assert "single-phase" in explanation and "62.5 kA" in explanation


@pytest.mark.parametrize("phases, result, denominator", [(1, 62.5, "480"), (3, 36.1, "(sqrt(3) x 480)")])
def test_fault_calculation_uses_the_quoted_phase_formula(phases: float, result: float, denominator: str) -> None:
    out = rules.fault_duty(transformer(kva=1500, impedance_min_pct=5, phases=phases), board(sccr_ka=42))
    assert out.result == result
    assert f"FLA = 1500 x 1000 / {denominator} =" in out.calc


@pytest.mark.parametrize("study_impedance, expected", [(5.75, rules.FAULT_CONFIRM_ACTION), (6.0, rules.FAULT_ACTION)])
def test_fault_action_compares_quoted_study_impedance(study_impedance: float, expected: str) -> None:
    source = transformer()
    source.values["study_impedance_pct"] = PackageValue(
        value=study_impedance, unit="%", cite=Cite(doc=source.doc, page=7,
                                                quote=f"Study impedance: {study_impedance:g}%", verified=True),
    )
    out = rules.fault_duty(source, board())
    assert out.state == "INVESTIGATE" and out.action == expected
    assert any(item.name == "study_impedance_pct" and item.cite.page == 7 for item in out.inputs)


def test_spec_missing_impedance() -> None:
    source = transformer(kva=1500)
    del source.values["impedance_pct"]
    out = rules.fault_duty(source, board())
    assert out.state == "INDETERMINATE" and out.needs == ["impedance_pct"]
    assert out.result is None


def test_spec_no_link_is_one_result_per_pair() -> None:
    outputs = rules.check_interfaces([transformer(), board()], [])
    assert len(outputs) == 1
    assert outputs[0].state == "INDETERMINATE"
    assert outputs[0].needs == [rules.LINK_NEED]


def test_spec_secondary_protection() -> None:
    out = rules.secondary_protection(transformer(kva=500), board())
    assert (out.state, out.result, out.limit, out.margin_pct) == ("PASS", 600, 800, 25)
    assert "751.8" in out.calc and "800" in out.calc


@pytest.mark.parametrize(("impedance", "iec", "standard", "factor"), [
    (2.5, False, "IEEE C57.12.00", 0.9),
    (2.0, False, "IEEE C57.12.00", 0.9),
    (5.75, True, "IEC 60076-1", 0.9),
    (2.50001, False, "IEEE C57.12.00", 0.925),
])
def test_tolerance_threshold_and_standard(impedance: float, iec: bool, standard: str, factor: float) -> None:
    out = rules.fault_duty(transformer(impedance_pct=impedance), board(), iec=iec)
    expected = 3000 / (sqrt(3) * 480) / (impedance * factor / 100)
    assert out.result == round(expected, 1)
    assert any(standard in item and f"-{(1 - factor) * 100:g}%" in item for item in out.assumptions)


def test_guaranteed_minimum_needs_no_nominal() -> None:
    source = transformer(impedance_min_pct=5.75)
    source.values.pop("impedance_pct")
    assert rules.fault_duty(source, board()).result == 62.8


@pytest.mark.parametrize("dry_type,iec,nominal,minimum,current,basis", [
    (0, False, 5.75, None, 67.8, "IEEE C57.12.00 liquid-immersed two-winding tolerance -7.5%"),
    (0, False, 2.5, None, 160.4, "IEEE C57.12.00 liquid-immersed two-winding tolerance -10%"),
    (1, False, 5.75, None, 69.7, "UL 1561 listed dry-type tolerance -10%"),
    (None, False, 5.75, None, 69.7, "construction not stated: -10% used, which covers UL 1561 dry-type and IEEE liquid-immersed"),
    (0, True, 5.75, None, 69.7, "IEC 60076-1 tolerance -10%"),
    (1, True, 5.75, None, 69.7, "IEC 60076-1 tolerance -10%"),
    (None, True, 5.75, None, 69.7, "IEC 60076-1 tolerance -10%"),
    (0, False, 5.75, 5.75, 62.8, "guaranteed minimum %Z used; no tolerance applied"),
    (1, False, 5.75, 5.75, 62.8, "guaranteed minimum %Z used; no tolerance applied"),
    (None, False, 5.75, 5.75, 62.8, "guaranteed minimum %Z used; no tolerance applied"),
    (1, True, 5.75, 5.75, 62.8, "guaranteed minimum %Z used; no tolerance applied"),
])
def test_fault_construction_tolerance(dry_type: int | None, iec: bool, nominal: float,
                                      minimum: float | None, current: float, basis: str) -> None:
    """FLA is 3608.439 A; divide by 0.0531875, 0.0225, 0.05175 or 0.0575, then 1000."""
    source = transformer(impedance_pct=nominal)
    if dry_type is None:
        source.values.pop("dry_type")
    else:
        source.values["dry_type"].value = dry_type
    if minimum is not None:
        source.values.update(package("source", "transformer", impedance_min_pct=minimum).values)
    out = rules.fault_duty(source, board(), iec=iec)
    assert (out.result, out.state, out.needs) == (current, "INVESTIGATE", [])
    assert basis in out.calc and any(basis in text for text in out.assumptions)
    if iec:
        # Change reruns recover the IEC flag from the previous screen's assumptions.
        assert any("IEC 60076-1" in text for text in out.assumptions)
    assert any(item.name == "dry_type" for item in out.inputs) == (dry_type is not None)


@pytest.mark.parametrize("primary,table", [(13800, "450.3(A)"), (1000.001, "450.3(A)"),
                                        (1000, "450.3(B)"), (480, "450.3(B)"), (None, None)])
def test_secondary_table_uses_primary_voltage(primary: float | None, table: str | None) -> None:
    source = transformer(kva=500)
    if primary is not None:
        source.values.update(package("source", "transformer", primary_v=primary).values)
    out = rules.secondary_protection(source, board())
    assert (out.state, out.result, out.limit, out.needs) == ("PASS", 600, 800, [])
    if table is None:
        assert "450.3(A)" in out.assumptions[0] and "450.3(B)" in out.assumptions[0]
    else:
        assert f"NEC Table {table}: primary {primary:g} V" in out.assumptions[0]
        assert ("450.3(B)" if table == "450.3(A)" else "450.3(A)") not in out.assumptions[0]
    assert any(item.name == "primary_v" for item in out.inputs) == (primary is not None)


@pytest.mark.parametrize("rule,pair,name,value", [
    (rules.fault_duty, lambda: (transformer(), board()), "dry_type", 1),
    (rules.generator_ats, generator_pair, "x_base_kva", 600),
    (rules.secondary_protection, lambda: (transformer(kva=500), board()), "primary_v", 13800),
])
@pytest.mark.parametrize("problem", ["unverified", "unit", "negative", "nan", "inf"])
def test_optional_rule_inputs_keep_evidence_validation(rule, pair, name, value, problem) -> None:
    source, load = pair()
    source.values.update(package(source.package, source.type, **{name: value}).values)
    item = source.values[name]
    if problem == "unverified":
        item.cite.verified = False
    elif problem == "unit":
        item.unit = "unknown"
    else:
        item.value = {"negative": -1, "nan": float("nan"), "inf": float("inf")}[problem]
    out = rule(source, load)
    assert not any(item.name == name for item in out.inputs)
    if problem == "unverified":
        if name == "dry_type":
            assert out.result == 69.7 and not out.needs
            assert "construction not stated" in out.calc
        elif name == "x_base_kva":
            assert out.state == "INDETERMINATE" and "lower bound" in out.calc
        else:
            assert out.state == "PASS" and "450.3(A)" in out.assumptions[0] and "450.3(B)" in out.assumptions[0]
    else:
        assert out.state == "INDETERMINATE" and any(name in need for need in out.needs)


@pytest.mark.parametrize("name,value,rule,pair", [
    ("dry_type", 2, rules.fault_duty, lambda: (transformer(), board())),
    ("x_base_kva", 0, rules.generator_ats, generator_pair),
    ("primary_v", 0, rules.secondary_protection, lambda: (transformer(kva=500), board())),
])
def test_optional_rule_inputs_reject_invalid_values(name, value, rule, pair) -> None:
    source, load = pair()
    source.values.update(package(source.package, source.type, **{name: value}).values)
    out = rule(source, load)
    assert out.state == "INDETERMINATE" and f"invalid input {name}" in out.needs


@pytest.mark.parametrize("rule,name", [("fault_duty", "dry_type"), ("generator_ats", "x_base_kva"),
                                    ("secondary_protection", "primary_v")])
def test_new_inputs_trigger_change_reruns(rule: str, name: str) -> None:
    assert name in rules.RULE_INPUTS[rule]["from"]


def test_fault_pass_boundary_uses_unrounded_current() -> None:
    source = transformer()
    current = 3000 * 1000 / (sqrt(3) * 480) / ((5.75 * 0.925) / 100) / 1000
    rating = current / 0.9
    assert rules.fault_duty(source, board(sccr_ka=rating)).state == "PASS"
    assert rules.fault_duty(source, board(sccr_ka=rating - 0.0001)).state == "INVESTIGATE"
    assert rules.fault_duty(source, board(sccr_ka=rating + 0.0001)).state == "PASS"


@pytest.mark.parametrize("name", ["kva", "secondary_v", "impedance_pct", "impedance_min_pct"])
@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_invalid_fault_inputs(name: str, value: float) -> None:
    out = rules.fault_duty(transformer(**{name: value}), board())
    assert out.state == "INDETERMINATE" and f"invalid input {name}" in out.needs
    assert out.result is None


RULE_CASES = [
    (rules.fault_duty, lambda: (transformer(kva=500), board()), "kva"),
    (rules.voltage_match, voltage_pair, "secondary_v"),
    (rules.secondary_protection, lambda: (transformer(kva=500), board()), "kva"),
    (rules.ups_bypass, ups_pair, "secondary_v"),
    (rules.chiller_feeder, feeder_pair, "ampacity_a"),
    (rules.generator_ats, generator_pair, "kva"),
    (rules.ground_fault, ground_pair, "secondary_v"),
]


@pytest.mark.parametrize(("rule", "pair", "name"), RULE_CASES)
@pytest.mark.parametrize("problem", ["unverified", "missing", "none", "unit", "zero", "negative", "nan"])
def test_each_rule_rejects_bad_input(rule, pair, name: str, problem: str) -> None:
    source, load = pair()
    if problem == "unverified":
        source.values[name].cite.verified = False
    elif problem == "missing":
        source.values.pop(name)
    elif problem == "none":
        source.values[name] = None
    elif problem == "unit":
        source.values[name].unit = "unknown"
    else:
        source.values[name].value = {"zero": 0, "negative": -1, "nan": float("nan")}[problem]
    out = rule(source, load)
    assert out.state == "INDETERMINATE" and any(name in need for need in out.needs)
    assert not any(item.name == name and item.package == source.package for item in out.inputs)


@pytest.mark.parametrize("rating", [0, -1])
@pytest.mark.parametrize(("rule", "pair", "name"), [
    (rules.fault_duty, lambda: (transformer(), board()), "sccr_ka"),
    (rules.voltage_match, voltage_pair, "voltage_v"),
    (rules.secondary_protection, lambda: (transformer(), board()), "main_breaker_a"),
    (rules.ups_bypass, ups_pair, "bypass_v_min"),
    (rules.chiller_feeder, feeder_pair, "mocp_a"),
])
def test_invalid_load_ratings(rule, pair, name: str, rating: float) -> None:
    source, load = pair()
    load.values[name].value = rating
    out = rule(source, load)
    assert out.state == "INDETERMINATE" and f"invalid input {name}" in out.needs


@pytest.mark.parametrize("rating, expected", [(65, "INVESTIGATE"), (100, "PASS")])
def test_parallel_sources_are_summed_once(rating: float, expected: str) -> None:
    first, second, load = transformer(kva=1500), transformer(kva=1500), board(sccr_ka=rating)
    second.package = "source_2"
    outputs = rules.check_interfaces([first, second, load], [caller(first, load), caller(second, load)])
    faults = [item for item in outputs if item.rule == "fault_duty"]
    assert len(faults) == 1
    out = faults[0]
    assert (out.result, out.state) == (67.8, expected)
    assert "both sources in parallel (tie operation unknown)" in out.assumptions
    assert {item.package for item in out.inputs} == {first.package, second.package, load.package}
    assert len(outputs) == 7


def test_parallel_missing_input_cannot_pass() -> None:
    first, second, load = transformer(kva=500), transformer(kva=500), board()
    second.package = "source_2"
    second.values.pop("kva")
    outputs = rules.check_interfaces([first, second, load], [caller(first, load), caller(second, load)])
    out = next(item for item in outputs if item.rule == "fault_duty")
    assert out.state == "INDETERMINATE" and "kva" in out.needs


@pytest.mark.parametrize("rating, state", [(85, "INDETERMINATE"), (120, "PASS")])
def test_parallel_fault_phase_checks_both_sums(rating: float, state: str) -> None:
    first, second, load = transformer(kva=1500), transformer(kva=1500), board(sccr_ka=rating)
    second.package = "source_2"
    del second.values["phases"]
    outputs = rules.check_interfaces([first, second, load], [caller(first, load), caller(second, load)])
    out = next(item for item in outputs if item.rule == "fault_duty")
    assert out.state == state
    assert ("phase count" in out.needs) == (state == "INDETERMINATE")
    assert any("67.8 kA" in note and "92.7 kA" in note for note in out.assumptions)


def test_series_rating_restriction() -> None:
    source, load = transformer(kva=500), board(series_rated=1)
    assert rules.fault_duty(source, load).state == "PASS"
    out = rules.fault_duty(source, load, series_forbidden=True)
    assert out.state == "INVESTIGATE" and out.action == rules.FAULT_CONFIRM_ACTION
    load.values.pop("series_rated")
    assert rules.fault_duty(source, load, series_forbidden=True).needs == ["series_rated"]


@pytest.mark.parametrize("system, utilization", [(480, 460), (208, 200), (240, 230), (4160, 4000), (600, 575), (480, 480)])
def test_utilization_table(system: float, utilization: float) -> None:
    source, load = voltage_pair()
    source.values["secondary_v"].value = system
    load.values["voltage_v"].value = utilization
    out = rules.voltage_match(source, load)
    assert out.state == "PASS"
    assert "ANSI C84.1 / NEMA MG-1" in out.assumptions[0]
    assert out.calc == (f"source = {system:g} V; load = {utilization:g} V; equal or listed utilization pair = True; "
                        "phases 3 vs 3; Hz 60 vs 60")


@pytest.mark.parametrize("kind", ["switchboard", "switchgear", "panelboard", "ats"])
@pytest.mark.parametrize("volts,rated,state", [(480, 600, "PASS"), (600, 480, "INVESTIGATE"),
                                             (480, 480, "PASS"), (480, 460, "INVESTIGATE")])
def test_equipment_voltage_is_a_maximum(kind: str, volts: float, rated: float, state: str) -> None:
    """W10: distribution equipment ratings are ceilings, including on a utilization pair."""
    out = rules.voltage_match(transformer(secondary_v=volts),
                              package("load", kind, voltage_v=rated, phases=3, hz=60))
    assert out.state == state
    assert out.calc == (f"source = {volts:g} V <= equipment maximum = {rated:g} V: {state == 'PASS'}; "
                        "phases 3 vs 3; Hz 60 vs 60")
    assert out.assumptions == [
        "equipment voltage rating treated as a maximum; slash ratings (for example 480Y/277 V breakers) not checked"
    ]


@pytest.mark.parametrize("name,value,calc", [("phases", 1, "phases 3 vs 1; Hz 60 vs 60"),
                                          ("hz", 50, "phases 3 vs 3; Hz 60 vs 50")])
def test_equipment_maximum_still_needs_matching_phases_and_hz(name: str, value: float, calc: str) -> None:
    load = board(voltage_v=600, **{name: value})
    out = rules.voltage_match(transformer(), load)
    assert out.state == "INVESTIGATE"
    assert out.calc == f"source = 480 V <= equipment maximum = 600 V: True; {calc}"


@pytest.mark.parametrize("name, value", [("phases", 1), ("hz", 50), ("voltage_v", 400)])
def test_voltage_phase_frequency_mismatch(name: str, value: float) -> None:
    source, load = voltage_pair()
    load.values[name].value = value
    assert rules.voltage_match(source, load).state == "INVESTIGATE"


@pytest.mark.parametrize("volts, expected", [(432, "PASS"), (528, "PASS"), (431.999, "INVESTIGATE"), (528.001, "INVESTIGATE")])
def test_printed_voltage_band(volts: float, expected: str) -> None:
    source = transformer(secondary_v=volts)
    load = package("load", "chiller", voltage_v=480, voltage_tol_pct=10, phases=3, hz=60)
    assert rules.voltage_match(source, load).state == expected


def test_printed_band_takes_precedence_over_utilization_table() -> None:
    source, load = voltage_pair()
    load.values["voltage_tol_pct"] = PackageValue(value=1, unit="%", cite=load.values["voltage_v"].cite)
    assert rules.voltage_match(source, load).state == "INVESTIGATE"


def test_secondary_exact_standard_size_and_display_rounding() -> None:
    kva = 800 / 1.25 * sqrt(3) * 480 / 1000
    assert rules.secondary_protection(transformer(kva=kva), board(main_breaker_a=800)).limit == 800
    out = rules.secondary_protection(transformer(kva=kva), board(main_breaker_a=800.001))
    assert out.result == 800 and out.state == "INVESTIGATE"
    assert rules.secondary_protection(transformer(kva=kva + 0.0001), board(main_breaker_a=1000)).limit == 1000


def test_secondary_above_standard_table_and_undersized_breaker() -> None:
    out = rules.secondary_protection(transformer(kva=5000), board())
    assert out.state == "INDETERMINATE" and "6000" in out.needs[0]
    assert rules.secondary_protection(transformer(kva=500), board(main_breaker_a=100)).state == "PASS"


@pytest.mark.parametrize("name, value", [("wires", 3), ("phases", 1), ("secondary_v", 459), ("hz", 62)])
def test_ups_mismatch(name: str, value: float) -> None:
    source, load = ups_pair()
    source.values[name].value = value
    assert rules.ups_bypass(source, load).state == "INVESTIGATE"


@pytest.mark.parametrize("volts, hz", [(460, 59), (500, 61)])
def test_ups_range_boundaries(volts: float, hz: float) -> None:
    source, load = ups_pair()
    source.values["secondary_v"].value, source.values["hz"].value = volts, hz
    assert rules.ups_bypass(source, load).state == "PASS"


def test_ups_missing_wires_and_inverted_range() -> None:
    source, load = ups_pair()
    source.values.pop("wires")
    assert rules.ups_bypass(source, load).needs == ["wires"]
    source, load = ups_pair()
    load.values["bypass_v_min"].value = 501
    assert "minimum exceeds maximum" in rules.ups_bypass(source, load).needs[0]


def test_chiller_equalities_and_missing_half() -> None:
    source, load = feeder_pair()
    assert rules.chiller_feeder(source, load).state == "PASS"
    load.values.pop("mocp_a")
    out = rules.chiller_feeder(source, load)
    assert out.state == "INDETERMINATE" and out.needs == ["mocp_a"]
    assert "ampacity 100 A >= MCA 100 A: True" in out.calc
    assert "MOCP" not in out.calc


@pytest.mark.parametrize("name, value", [("ampacity_a", 99.999), ("ocpd_a", 125.001)])
def test_chiller_outside_limits(name: str, value: float) -> None:
    source, load = feeder_pair()
    source.values[name].value = value
    assert rules.chiller_feeder(source, load).state == "INVESTIGATE"


@pytest.mark.parametrize("verified", [False, True, None])
def test_document_links_require_verified_cite(verified: bool | None) -> None:
    source, load = transformer(kva=500), board()
    cite = None if verified is None else Cite(doc="ours_links", page=1, quote="source feeds board", verified=verified)
    link = Link(from_package=source.package, to_package=load.package, source="document", cite=cite)
    outputs = rules.check_interfaces([source, load], [link, link])
    assert len(outputs) == (4 if verified else 1)
    if not verified:
        assert outputs[0].needs == [rules.LINK_NEED]


def test_link_direction_and_unsupported_pairs() -> None:
    source, load = transformer(), board()
    assert rules.check_interfaces([source, load], [caller(load, source)])[0].needs == [rules.LINK_NEED]
    assert rules.check_interfaces([], []) == []
    assert rules.check_interfaces([source], []) == []
    assert rules.check_interfaces([package("a", "feeder"), board()], []) == []


def test_declared_link_without_rule_is_not_screened() -> None:
    msb, ups = package("msb1", "switchboard"), package("ups1", "ups")
    outputs = rules.check_interfaces([msb, ups], [caller(msb, ups)])
    assert len(outputs) == 1
    row = outputs[0]
    assert row.rule == "not_screened" and row.state == "INDETERMINATE"
    assert row.confidence == pytest.approx(0.95) and row.inputs == []
    assert "switchboard -> ups" in row.needs[0]


def test_reversed_supported_link_hints_direction() -> None:
    source, load = transformer(), board()
    outputs = rules.check_interfaces([source, load], [caller(load, source)])
    assert outputs[0].needs == [rules.LINK_NEED]
    extra = [row for row in outputs if row.rule == "not_screened"]
    assert len(extra) == 1 and extra[0].from_package == "board" and extra[0].to_package == "source"
    assert "declare the link that way" in extra[0].needs[0]


def test_undeclared_unsupported_pair_stays_silent() -> None:
    assert rules.check_interfaces([package("a", "feeder"), board()], []) == []


def test_ambiguous_package_identifiers() -> None:
    source, load = transformer(), board()
    load.package = source.package
    assert rules.check_interfaces([source, load], [caller(source, load)])[0].needs == ["ambiguous duplicate package names"]


def test_rule_dispatch_table_and_change_dependencies() -> None:
    expected = {("transformer", kind): ["fault_duty", "voltage_match", "secondary_protection", "ground_fault"]
                for kind in ("switchboard", "switchgear", "panelboard")}
    expected.update({(kind, "ups"): ["ups_bypass"] for kind in ("transformer", "utility", "generator", "other")})
    expected[("feeder", "chiller")] = ["chiller_feeder"]
    expected[("generator", "ats")] = ["generator_ats"]
    expected.update({(kind, load): ["voltage_match"]
                     for kind in ("transformer", "switchboard", "switchgear", "panelboard", "generator", "other")
                     for load in ("chiller", "other")})
    assert rules.RULES_FOR == expected
    assert set(rules.RULE_INPUTS) == {item for values in expected.values() for item in values}
    for rule, pair, _ in RULE_CASES:
        source, load = pair()
        out = rule(source, load)
        for item in out.inputs:
            side = "from" if item.package == source.package else "to"
            assert item.name in rules.RULE_INPUTS[out.rule][side]


@pytest.mark.parametrize(("source_kind", "load_kind"), list(rules.RULES_FOR))
def test_every_dispatch_pair_runs_without_exception(source_kind: str, load_kind: str) -> None:
    source, load = package("source", source_kind), package("load", load_kind)
    outputs = rules.check_interfaces([source, load], [caller(source, load), caller(load, source)])
    matched = [item for item in outputs if item.from_package == "source" and item.to_package == "load"]
    assert [item.rule for item in matched] == rules.RULES_FOR[(source_kind, load_kind)]
    assert all(item.state == "INDETERMINATE" for item in matched)
    reverse = [item for item in outputs if item.from_package == "load" and item.to_package == "source"]
    if (load_kind, source_kind) not in rules.RULES_FOR:
        assert len(reverse) == 1 and reverse[0].rule == "not_screened"


@pytest.mark.parametrize(("rule", "pair", "name", "state"), [
    (rule, pair, name, state) for rule, pair, name in RULE_CASES
    for state in ("PASS", "INVESTIGATE", "INDETERMINATE")
])
def test_output_policy_and_evidence(rule, pair, name: str, state: str) -> None:
    source, load = pair()
    if rule is rules.generator_ats and state == "PASS":
        source.values.update(package(source.package, source.type, x_base_kva=500).values)
    if state == "INDETERMINATE":
        source.values.pop(name)
    elif state == "INVESTIGATE":
        if rule is rules.fault_duty:
            load.values["sccr_ka"].value = 1
        elif rule is rules.voltage_match:
            load.values["hz"].value = 50
        elif rule is rules.secondary_protection:
            load.values["main_breaker_a"].value = 1000
        elif rule is rules.ups_bypass:
            source.values["wires"].value = 3  # a 4-wire bypass needs the source's neutral
        elif rule is rules.generator_ats:
            load.values["wcr_ka"].value = 5
        elif rule is rules.ground_fault:
            load.values["gfp"].value = 0
        else:
            load.values["mca_a"].value = 101
    out = rule(source, load)
    assert out.state == state
    assert out.confidence == {"PASS": 0.90, "INVESTIGATE": 0.80, "INDETERMINATE": 0.95}[state]
    text = out.model_dump_json().lower()
    assert not any(word in text for word in ("unsafe", "fails", "violation", "non-compliant"))
    for item in out.inputs:
        original = (source if item.package == source.package else load).values[item.name]
        assert item.cite == original.cite and item.cite.verified
        assert (item.value, item.unit) == (original.value, original.unit)


def test_fault_assumptions_on_all_states() -> None:
    for source in (transformer(kva=500), transformer(), package("missing", "transformer")):
        out = rules.fault_duty(source, board())
        assumptions = " ".join(out.assumptions)
        for phrase in ("utility treated as unlimited", "motor contribution not included",
                       "three-phase symmetrical only", "not valid for arc flash or ground faults",
                       "90%", "our screening margin", "does not cover every motor load",
                       "use the guaranteed minimum %Z when the supplier states one"):
            assert phrase in assumptions
        assert ("IEEE C57.12.00" if source.values.get("dry_type") else "construction not stated") in assumptions
        assert "upper bound" not in assumptions


def test_unverified_optional_utility_and_minimum_are_absent() -> None:
    source = transformer(impedance_min_pct=8)
    source.values["impedance_min_pct"].cite.verified = False
    utility = package("utility", "utility", fault_mva=500)
    utility.values["fault_mva"].cite.verified = False
    out = rules.fault_duty(source, board(), utility)
    assert out.result == 67.8
    assert not any(item.name in {"fault_mva", "impedance_min_pct"} for item in out.inputs)


@pytest.mark.parametrize("rule", [rules.fault_duty, rules.secondary_protection])
def test_extreme_numbers_return_indeterminate(rule) -> None:
    out = rule(transformer(kva=1e308, secondary_v=1e-300, impedance_pct=1e-300), board())
    assert out.state == "INDETERMINATE" and out.needs


@pytest.mark.parametrize("rule", [rules.fault_duty, rules.secondary_protection])
def test_arithmetic_underflow_cannot_give_pass(rule) -> None:
    out = rule(transformer(kva=1e-300, secondary_v=1e308), board(main_breaker_a=15))
    assert out.state == "INDETERMINATE" and out.needs


@pytest.mark.parametrize("kind", ["transformer", "utility", "generator", "other"])
def test_all_ups_sources_use_cited_wiring(kind: str) -> None:
    _, load = ups_pair()
    voltage = "secondary_v" if kind == "transformer" else "voltage_v"
    source = package("source", kind, **{voltage: 480, "hz": 60, "phases": 3, "wires": 4})
    outputs = rules.check_interfaces([source, load], [caller(source, load)])
    assert len(outputs) == 1 and outputs[0].rule == "ups_bypass" and outputs[0].state == "PASS"


def test_voltage_band_numeric_range() -> None:
    source, _ = voltage_pair()
    load = package("load", "chiller", voltage_v=1e308, voltage_tol_pct=99, hz=60, phases=3)
    assert rules.voltage_match(source, load).state == "INDETERMINATE"


def test_chiller_missing_ampacity_keeps_protection_check() -> None:
    source, load = feeder_pair()
    source.values.pop("ampacity_a")
    out = rules.chiller_feeder(source, load)
    assert out.state == "INDETERMINATE" and out.needs == ["ampacity_a"]
    assert out.calc == "breaker 125 A <= MOCP 125 A: True"


@pytest.mark.parametrize("name, value", [("phases", 1.5), ("wires", 3.5), ("hz", 0)])
def test_invalid_source_wiring_and_frequency(name: str, value: float) -> None:
    source, load = ups_pair()
    source.values[name].value = value
    assert rules.ups_bypass(source, load).needs == [f"invalid input {name}"]


def test_two_fed_boards_raise_no_cross_pair_questions() -> None:
    """Review finding: T1->SB1 and T2->SB2 linked must not ask about T1->SB2 or T2->SB1."""
    t1, t2 = transformer().model_copy(update={"package": "t1"}), transformer().model_copy(update={"package": "t2"})
    b1, b2 = board().model_copy(update={"package": "sb1"}), board().model_copy(update={"package": "sb2"})
    results = rules.check_interfaces([t1, t2, b1, b2], [caller(t1, b1), caller(t2, b2)])
    pairs = {(r.from_package, r.to_package) for r in results}
    assert pairs == {("t1", "sb1"), ("t2", "sb2")}
    assert not any(rules.LINK_NEED in r.needs for r in results)


def test_unfed_board_still_asks_which_feeds_it() -> None:
    t1, b1 = transformer().model_copy(update={"package": "t1"}), board().model_copy(update={"package": "sb1"})
    b2 = board().model_copy(update={"package": "sb2"})
    results = rules.check_interfaces([t1, b1, b2], [caller(t1, b1)])
    asks = [r for r in results if r.to_package == "sb2"]
    assert len(asks) == 1 and asks[0].state == "INDETERMINATE" and asks[0].needs == [rules.LINK_NEED]


def test_chiller_known_problem_not_hidden_by_missing_half() -> None:
    """Ampacity below MCA with MOCP missing is INVESTIGATE, not INDETERMINATE."""
    feeder = package("feeder", "feeder", ampacity_a=80, ocpd_a=125)
    chiller = package("chiller", "chiller", mca_a=100)
    out = rules.chiller_feeder(feeder, chiller)
    assert out.state == "INVESTIGATE"
    assert "mocp_a" in out.needs


def test_generator_ats_hand_calculation() -> None:
    # 500000 / (sqrt(3) * 480) = 601.4065 A; / (0.9 * 0.12) / 1000 = 5.56858 kA.
    source, load = generator_pair()
    out = rules.check_interfaces([source, load], [caller(source, load)])[0]
    assert (out.rule, out.state, out.result, out.limit, out.margin_pct) == ("generator_ats", "INDETERMINATE", 5.57, 42, 86.7)
    assert out.needs == ["kVA base of the printed subtransient reactance (alternator rating); the computed current is a lower bound"]
    assert out.calc == (
        "voltage V 480 <= equipment maximum 480: True; phases 3 vs 3: True; Hz 60 vs 60: True; "
        "FLA = 500 x 1000 / (sqrt(3) x 480) = 601.4 A; continuous rating 800 A >= FLA 601.4 A: True; "
        "I (lower bound) = 601.4065 / (0.9 x 12 / 100) / 1000 = 5.57 kA; PASS line = 0.9 x WCR 42 = 37.8 kA (UL 1008)"
    )
    assert "transfer switch continuous rating compared with generator full-load current (sizing practice, not a code minimum)" in out.assumptions
    for assumption in ("X″d -10% tolerance applied (PT-6008)",
                       "current is a lower bound because the X″d base is not known",
                       "the withstand rating's basis (time-based, specific breaker or fuse) is not checked",
                       "utility-side fault current is not screened here and often governs"):
        assert assumption in out.assumptions


def test_generator_review_example_remains_a_lower_bound() -> None:
    """Printed alternator-base X″d cannot establish the corrected 50.1 kA duty."""
    source, load = generator_pair()
    source.values["kva"].value = 3125
    source.values["subtransient_x_pct"].value = 11.9
    load.values["ampere_a"].value = 4000
    out = rules.generator_ats(source, load)
    assert (out.state, out.result, out.limit) == ("INDETERMINATE", 35.1, 42)
    assert any("kVA base" in need for need in out.needs)
    assert out.calc == (
        "voltage V 480 <= equipment maximum 480: True; phases 3 vs 3: True; Hz 60 vs 60: True; "
        "FLA = 3125 x 1000 / (sqrt(3) x 480) = 3758.8 A; continuous rating 4000 A >= FLA 3758.8 A: True; "
        "I (lower bound) = 3758.7908 / (0.9 x 11.9 / 100) / 1000 = 35.10 kA; PASS line = 0.9 x WCR 42 = 37.8 kA (UL 1008)"
    )


@pytest.mark.parametrize("base,rating,state,current", [
    (4464, 65, "PASS", 50.13),
    (4464, 42, "INVESTIGATE", 50.13),
    (3125, 42, "PASS", 35.10),
    (3124, 65, "INDETERMINATE", None),
])
def test_generator_stated_base_example(base: float, rating: float, state: str, current: float | None) -> None:
    """Public example: 3758.7908 A / (11.9% x 3125/4464 x 0.9) / 1000 = 50.13 kA."""
    source = package("generator", "generator", kva=3125, voltage_v=480, phases=3, hz=60,
                     subtransient_x_pct=11.9, x_base_kva=base)
    load = package("transfer", "ats", voltage_v=480, phases=3, hz=60, ampere_a=4000, wcr_ka=rating)
    out = rules.check_interfaces([source, load], [caller(source, load)])[0]
    assert (out.state, out.result) == (state, current)
    assert any(item.name == "x_base_kva" and item.cite.verified for item in out.inputs)
    assert "lower bound" not in out.model_dump_json()
    if base < 3125:
        assert out.needs == ["x_base_kva is below the generator rating; check the data sheet basis"]
        assert "FLA" in out.calc and "continuous rating" in out.calc and "PASS line" not in out.calc
    else:
        assert not out.needs
        assert f"X″d_gen = 11.9 x 3125 / {base:g}" in out.calc
        assert "X″d min = 0.9 x" in out.calc and "PT-6008 -10% tolerance" in out.calc
        if base == 4464:
            assert out.result == pytest.approx(50.1, abs=0.5)
            assert "8.330533 %" in out.calc and "7.497480 %" in out.calc


def test_generator_stated_base_boundary_uses_unrounded_current() -> None:
    source, load = generator_pair()
    source.values.update(package("generator", "generator", x_base_kva=600).values)
    # 601.40653 A / (12% x 500/600 x 0.9) / 1000 = 6.682294782 kA.
    current = (500 * 1000 / (sqrt(3) * 480)) / (0.9 * (12 * (500 / 600)) / 100) / 1000
    load.values["wcr_ka"].value = current / rules.PASS_FRACTION
    assert rules.generator_ats(source, load).state == "PASS"
    load.values["wcr_ka"].value -= 0.00001
    assert rules.generator_ats(source, load).state == "INVESTIGATE"
    load.values["wcr_ka"].value += 0.00002
    assert rules.generator_ats(source, load).state == "PASS"


@pytest.mark.parametrize("amps,state", [(400, "INVESTIGATE"), (800, "INDETERMINATE")])
def test_generator_below_rating_base_keeps_other_checks(amps: float, state: str) -> None:
    source, load = generator_pair()
    source.values.update(package("generator", "generator", x_base_kva=499).values)
    load.values["ampere_a"].value = amps
    out = rules.generator_ats(source, load)
    assert out.state == state and out.result is None
    assert out.needs == ["x_base_kva is below the generator rating; check the data sheet basis"]


def test_generator_base_conversion_underflow_is_indeterminate() -> None:
    source, load = generator_pair()
    source.values.update(package("generator", "generator", x_base_kva=1e308).values)
    source.values["subtransient_x_pct"].value = 1e-300
    out = rules.generator_ats(source, load)
    assert out.state == "INDETERMINATE" and out.result is None
    assert "fault current outside supported numeric range" in out.needs


def test_generator_tolerance_moves_lower_bound_above_screening_line() -> None:
    """At 6 kA WCR, omitting tolerance hides an out-of-range generator contribution."""
    source, load = generator_pair()
    load.values["wcr_ka"].value = 6
    out = rules.generator_ats(source, load)
    assert (out.state, out.result, out.limit) == ("INVESTIGATE", 5.57, 6)
    assert not out.needs
    assert out.calc == (
        "voltage V 480 <= equipment maximum 480: True; phases 3 vs 3: True; Hz 60 vs 60: True; "
        "FLA = 500 x 1000 / (sqrt(3) x 480) = 601.4 A; continuous rating 800 A >= FLA 601.4 A: True; "
        "I (lower bound) = 601.4065 / (0.9 x 12 / 100) / 1000 = 5.57 kA; PASS line = 0.9 x WCR 6 = 5.4 kA (UL 1008)"
    )


@pytest.mark.parametrize("volts,rated,fla,current,state", [
    (480, 600, "601.4", "5.57", "INDETERMINATE"),
    (600, 480, "481.1", "4.45", "INVESTIGATE"),
])
def test_generator_ats_voltage_is_a_maximum(volts: float, rated: float, fla: str, current: str, state: str) -> None:
    source, load = generator_pair()
    source.values["voltage_v"].value = volts
    load.values["voltage_v"].value = rated
    out = rules.generator_ats(source, load)
    assert out.state == state and out.result == float(current)
    assert out.calc == (
        f"voltage V {volts:g} <= equipment maximum {rated:g}: {volts <= rated}; phases 3 vs 3: True; Hz 60 vs 60: True; "
        f"FLA = 500 x 1000 / (sqrt(3) x {volts:g}) = {fla} A; continuous rating 800 A >= FLA {fla} A: True; "
        f"I (lower bound) = {'601.4065' if volts == 480 else '481.1252'} / (0.9 x 12 / 100) / 1000 = {current} kA; "
        "PASS line = 0.9 x WCR 42 = 37.8 kA (UL 1008)"
    )
    assert rules.EQUIPMENT_VOLTAGE_ASSUMPTION in out.assumptions
    assert any("kVA base" in need for need in out.needs)


@pytest.mark.parametrize("name,value", [("wcr_ka", 5), ("ampere_a", 600), ("voltage_v", 208),
                                        ("voltage_v", 460), ("phases", 1), ("hz", 50)])
def test_generator_ats_rating_mismatch(name: str, value: float) -> None:
    source, load = generator_pair()
    load.values[name].value = value
    out = rules.generator_ats(source, load)
    assert out.state == "INVESTIGATE" and out.result == 5.57
    assert out.limit == (5 if name == "wcr_ka" else 42)


@pytest.mark.parametrize("amps,state", [(400, "INVESTIGATE"), (800, "INDETERMINATE")])
def test_generator_ats_missing_reactance_keeps_continuous_screen(amps: float, state: str) -> None:
    source, load = generator_pair()
    source.values.pop("subtransient_x_pct")
    load.values["ampere_a"].value = amps
    out = rules.generator_ats(source, load)
    assert out.state == state and any("subtransient reactance" in need for need in out.needs)
    assert "601.4 A" in out.calc and out.result is None


def test_generator_ats_missing_continuous_rating_keeps_fault_screen() -> None:
    source, load = generator_pair()
    load.values.pop("ampere_a")
    load.values["wcr_ka"].value = 5
    out = rules.generator_ats(source, load)
    assert out.state == "INVESTIGATE" and out.result == 5.57 and "ampere_a" in out.needs


@pytest.mark.parametrize("missing", ["voltage_v", "phases", "hz", "ampere_a", "wcr_ka"])
def test_generator_unknown_base_and_missing_half_keep_completed_checks(missing: str) -> None:
    source, load = generator_pair()
    load.values.pop(missing)
    out = rules.generator_ats(source, load)
    assert out.state == "INDETERMINATE" and missing in out.needs
    assert any("kVA base" in need for need in out.needs)
    assert "I (lower bound) = 601.4065 / (0.9 x 12 / 100) / 1000 = 5.57 kA" in out.calc
    if missing != "wcr_ka":
        assert out.result == 5.57 and out.limit == 42


def test_generator_ats_single_phase() -> None:
    source, load = generator_pair()
    source.values["kva"].value = 50
    for item in (source, load):
        item.values["phases"].value = 1
        item.values["voltage_v"].value = 240
    out = rules.generator_ats(source, load)
    assert out.state == "INDETERMINATE" and out.result == 1.93
    assert out.calc == (
        "voltage V 240 <= equipment maximum 240: True; phases 1 vs 1: True; Hz 60 vs 60: True; "
        "FLA = 50 x 1000 / (240) = 208.3 A; continuous rating 800 A >= FLA 208.3 A: True; "
        "I (lower bound) = 208.3333 / (0.9 x 12 / 100) / 1000 = 1.93 kA; PASS line = 0.9 x WCR 42 = 37.8 kA (UL 1008)"
    )


def test_generator_ats_boundary_uses_unrounded_current() -> None:
    source, load = generator_pair()
    current = (500 * 1000 / (sqrt(3) * 480)) / (0.9 * 12 / 100) / 1000
    load.values["wcr_ka"].value = current / rules.PASS_FRACTION
    out = rules.generator_ats(source, load)
    assert out.state == "INDETERMINATE" and any("kVA base" in need for need in out.needs)
    assert "I (lower bound) = 601.4065 / (0.9 x 12 / 100) / 1000 = 5.57 kA" in out.calc
    load.values["wcr_ka"].value -= .00001
    out = rules.generator_ats(source, load)
    assert out.state == "INVESTIGATE" and not out.needs
    assert "I (lower bound) = 601.4065 / (0.9 x 12 / 100) / 1000 = 5.57 kA" in out.calc
    load.values["wcr_ka"].value += .00002
    assert rules.generator_ats(source, load).state == "INDETERMINATE"


@pytest.mark.parametrize("name,value", [("phases", 2), ("kva", 1e308), ("subtransient_x_pct", 1e-323),
                                        ("kva", 1e-323), ("subtransient_x_pct", 0)])
def test_generator_ats_numeric_limits(name: str, value: float) -> None:
    source, load = generator_pair()
    source.values[name].value = value
    out = rules.generator_ats(source, load)
    assert out.state == "INDETERMINATE" and out.needs


@pytest.mark.parametrize("kind", ["switchboard", "switchgear", "panelboard"])
@pytest.mark.parametrize("gfp,state", [(1, "PASS"), (0, "INVESTIGATE"), (None, "INDETERMINATE")])
def test_ground_fault_applicable(kind: str, gfp: float | None, state: str) -> None:
    source, load = ground_pair()
    load.type = kind
    if gfp is None:
        load.values.pop("gfp")
    else:
        load.values["gfp"].value = gfp
    out = rules.ground_fault(source, load)
    assert out.state == state and (out.result, out.limit, out.margin_pct) == (None, None, None)  # a threshold, not a rating
    if gfp == 0:
        assert out.action == "Confirm ground-fault protection of equipment on the main, or the exception that applies, before release for manufacture."
    elif gfp is None:
        assert "whether the main has ground-fault protection of equipment" in out.needs
    assert "solidly grounded assumed; a wye rating does not prove solid grounding; high-resistance grounded systems are exempt (NEC 230.95)" in out.assumptions
    assert "an adjustable breaker counts at its highest setting the installed device can take (NEC 230.95)" in out.assumptions
    assert "exceptions (continuous industrial process, fire pumps, protection provided upstream) are the engineer's" in out.assumptions


@pytest.mark.parametrize("breaker,volts,neutral,reason", [
    (800, 480, 277, "below 1000 A"), (1600, 208, 120, "at or below 150 V"),
    (1200, 4160, None, "above 1000 V"), (1200, 480, 150, "at or below 150 V"),
])
def test_ground_fault_not_applicable(breaker: float, volts: float, neutral: float | None, reason: str) -> None:
    source, load = transformer(secondary_v=volts), board(main_breaker_a=breaker)
    if neutral is not None:
        source.values.update(package("source", "transformer", secondary_ln_v=neutral).values)
    out = rules.ground_fault(source, load)
    assert out.state == "PASS" and "not required by this screen" in out.calc and reason in out.calc
    assert out.margin_pct is None


def test_ground_fault_missing_wye() -> None:
    out = rules.ground_fault(transformer(), board(main_breaker_a=2000, gfp=1))
    assert out.state == "INDETERMINATE"
    assert out.needs == ["whether the transformer secondary is a solidly grounded wye (for example 480Y/277 V)"]


def test_ground_fault_thresholds_are_inclusive() -> None:
    out = rules.ground_fault(transformer(secondary_v=600, secondary_ln_v=347), board(main_breaker_a=1000, gfp=0))
    assert out.state == "INVESTIGATE"


@pytest.mark.parametrize("value", [2, -1, float("nan")])
def test_ground_fault_rejects_invalid_boolean(value: float) -> None:
    source, load = ground_pair()
    load.values["gfp"].value = value
    assert rules.ground_fault(source, load).state == "INDETERMINATE"


def test_ground_fault_applies_up_to_1000_volts() -> None:
    # NEC 2023/2026: all three sections use a 1000 V phase-to-phase ceiling.
    out = rules.ground_fault(transformer(secondary_v=690, secondary_ln_v=400), board(main_breaker_a=1600, gfp=0))
    assert out.state == "INVESTIGATE"
    above = rules.ground_fault(transformer(secondary_v=4160), board(main_breaker_a=1600, gfp=0))
    assert above.state == "PASS" and "above 1000 V" in above.calc


def test_ups_bypass_takes_four_wires_from_a_wye_transformer() -> None:
    def ups(wires: int) -> PackageRecord:
        return package("ups", "ups", bypass_v_min=460, bypass_v_max=500, bypass_hz_min=59,
                       bypass_hz_max=61, phases=3, wires=wires)
    wye = rules.ups_bypass(transformer(secondary_ln_v=277), ups(4))
    assert wye.state == "PASS" and "secondary_ln_v" in {i.name for i in wye.inputs}
    assert any("4-wire source assumed" in assumption for assumption in wye.assumptions)
    assert any("whether the feeder carries it to the UPS is not checked" in assumption for assumption in wye.assumptions)
    assert rules.ups_bypass(transformer(secondary_ln_v=277), ups(3)).state == "PASS"  # neutral simply unused
    assert rules.ups_bypass(transformer(wires=3), ups(4)).state == "INVESTIGATE"  # UPS needs a neutral
    assert rules.ups_bypass(transformer(), ups(4)).needs == ["wires"]
    assert "secondary_ln_v" in rules.RULE_INPUTS["ups_bypass"]["from"]


@pytest.mark.parametrize("kind", ["chiller", "other"])
def test_utilization_load_types_keep_480_to_460_pair(kind: str) -> None:
    out = rules.voltage_match(transformer(), package("load", kind, voltage_v=460, phases=3, hz=60))
    assert out.state == "PASS"
    assert out.calc == "source = 480 V; load = 460 V; equal or listed utilization pair = True; phases 3 vs 3; Hz 60 vs 60"
    assert rules.EQUIPMENT_VOLTAGE_ASSUMPTION not in out.assumptions


def test_secondary_protection_states_table_and_device_limits() -> None:
    out = rules.secondary_protection(transformer(kva=500), board())
    assert (out.state, out.result, out.limit) == ("PASS", 600, 800)
    for phrase in ("NEC 450.3(A) for primaries over 1000 V; 450.3(B) for 1000 V or less",
                   "125% secondary FLA", "Table Note 1", "NEC 240.6(A)",
                   "fuses and non-adjustable breakers only", "maximum setting (NEC 240.6(B))",
                   "secondary protection is not always required"):
        assert phrase in " ".join(out.assumptions)


def test_chiller_and_ups_scope_assumptions() -> None:
    chiller = rules.chiller_feeder(*feeder_pair())
    assert chiller.state == "PASS"
    assert "a 'Max Fuse' marking permits fuses only (NEC 110.3(B)); the chiller's own short-circuit rating is not checked (NEC 440.10)" in chiller.assumptions
    ups = rules.ups_bypass(*ups_pair())
    assert ups.state == "PASS"
    assert "the neutral reaches the UPS through the feeder" in ups.assumptions


def test_single_phase_transformer_uses_single_phase_current() -> None:
    # Single-phase: 100 kVA, 240 V, 5 % gives 8.33 kA, not the three-phase 4.81 kA.
    source = transformer(kva=100, secondary_v=240, phases=1, impedance_min_pct=5)
    result = rules.fault_duty(source, board(sccr_ka=6))
    assert result.state == "INVESTIGATE" and result.result == pytest.approx(8.3, abs=0.05)
    assert any("single-phase" in note for note in result.assumptions)
