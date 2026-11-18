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
        "kva": kva, "secondary_v": 480, "impedance_pct": 5.75, "phases": 3, "hz": 60,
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
    assert out.action == rules.FAULT_ACTION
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
    (2.5, False, "IEEE C57.12.00 / C57.12.01", 0.9),
    (2.0, False, "IEEE C57.12.00 / C57.12.01", 0.9),
    (5.75, True, "IEC 60076-1", 0.9),
    (2.50001, False, "IEEE C57.12.00 / C57.12.01", 0.925),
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


def test_series_rating_restriction() -> None:
    source, load = transformer(kva=500), board(series_rated=1)
    assert rules.fault_duty(source, load).state == "PASS"
    out = rules.fault_duty(source, load, series_forbidden=True)
    assert out.state == "INVESTIGATE" and out.action == rules.FAULT_ACTION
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


@pytest.mark.parametrize(("rule", "pair", "name"), RULE_CASES)
@pytest.mark.parametrize("state", ["PASS", "INVESTIGATE", "INDETERMINATE"])
def test_output_policy_and_evidence(rule, pair, name: str, state: str) -> None:
    source, load = pair()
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
                       "IEEE C57.12.00 / C57.12.01", "90%", "our screening margin"):
            assert phrase in assumptions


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
    """Planner review: T1->SB1 and T2->SB2 linked must not ask about T1->SB2 or T2->SB1."""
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
    """Planner review: ampacity below MCA with MOCP missing is INVESTIGATE, not INDETERMINATE."""
    feeder = package("feeder", "feeder", ampacity_a=80, ocpd_a=125)
    chiller = package("chiller", "chiller", mca_a=100)
    out = rules.chiller_feeder(feeder, chiller)
    assert out.state == "INVESTIGATE"
    assert "mocp_a" in out.needs


def test_generator_ats_hand_calculation() -> None:
    # 500000 / (sqrt(3) * 480) = 601.4065 A; / 0.12 / 1000 = 5.01172 kA; 0.9 * 42 = 37.8 kA.
    source, load = generator_pair()
    out = rules.check_interfaces([source, load], [caller(source, load)])[0]
    assert (out.rule, out.state, out.result, out.limit, out.margin_pct) == ("generator_ats", "PASS", 5.01, 42, 88.1)
    assert "601.4 A" in out.calc and "37.8 kA" in out.calc
    assert "transfer switch continuous rating compared with generator full-load current (sizing practice, not a code minimum)" in out.assumptions
    assert "printed subtransient reactance used with no tolerance; a lower actual X″d raises fault current; utility and motor contribution not included" in out.assumptions


@pytest.mark.parametrize("name,value", [("wcr_ka", 5), ("ampere_a", 600), ("voltage_v", 208),
                                        ("voltage_v", 460), ("phases", 1), ("hz", 50)])
def test_generator_ats_rating_mismatch(name: str, value: float) -> None:
    source, load = generator_pair()
    load.values[name].value = value
    out = rules.generator_ats(source, load)
    assert out.state == "INVESTIGATE" and out.result == 5.01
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
    assert out.state == "INVESTIGATE" and out.result == 5.01 and "ampere_a" in out.needs


def test_generator_ats_single_phase() -> None:
    source, load = generator_pair()
    source.values["kva"].value = 50
    for item in (source, load):
        item.values["phases"].value = 1
        item.values["voltage_v"].value = 240
    out = rules.generator_ats(source, load)
    assert out.state == "PASS" and "208.3 A" in out.calc


def test_generator_ats_boundary_uses_unrounded_current() -> None:
    source, load = generator_pair()
    current = (500 * 1000 / (sqrt(3) * 480)) / .12 / 1000
    load.values["wcr_ka"].value = current / rules.PASS_FRACTION
    assert rules.generator_ats(source, load).state == "PASS"
    load.values["wcr_ka"].value -= .00001
    assert rules.generator_ats(source, load).state == "INVESTIGATE"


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
    assert "solidly grounded assumed from the wye rating" in out.assumptions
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
    # NEC 2020 onward: more than 150 V to ground, not exceeding 1000 V phase-to-phase.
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
    assert wye.assumptions and "4-wire" in wye.assumptions[0]
    assert rules.ups_bypass(transformer(secondary_ln_v=277), ups(3)).state == "PASS"  # neutral simply unused
    assert rules.ups_bypass(transformer(wires=3), ups(4)).state == "INVESTIGATE"  # UPS needs a neutral
    assert rules.ups_bypass(transformer(), ups(4)).needs == ["wires"]
    assert "secondary_ln_v" in rules.RULE_INPUTS["ups_bypass"]["from"]
