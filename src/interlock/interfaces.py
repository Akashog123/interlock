"""Screen linked equipment using cited canonical quantities and deterministic rules."""
from __future__ import annotations

from math import isfinite, sqrt

from interlock.schema import (
    CONFIDENCE,
    PARAMS,
    InterfaceInput,
    InterfaceResult,
    Link,
    PackageRecord,
)

RULE_INPUTS: dict[str, dict[str, set[str]]] = {
    "fault_duty": {
        "from": {"kva", "secondary_v", "impedance_pct", "impedance_min_pct", "dry_type", "phases"},
        "to": {"sccr_ka", "series_rated"},
    },
    "voltage_match": {
        "from": {"secondary_v", "voltage_v", "phases", "hz"},
        "to": {"voltage_v", "voltage_tol_pct", "phases", "hz"},
    },
    "secondary_protection": {
        "from": {"kva", "secondary_v", "primary_v", "phases"}, "to": {"main_breaker_a"},
    },
    "ups_bypass": {
        "from": {"secondary_v", "voltage_v", "hz", "phases", "wires", "secondary_ln_v"},
        "to": {"bypass_v_min", "bypass_v_max", "bypass_hz_min", "bypass_hz_max", "phases", "wires"},
    },
    "chiller_feeder": {"from": {"ampacity_a", "ocpd_a"}, "to": {"mca_a", "mocp_a"}},
    "generator_ats": {
        "from": {"kva", "voltage_v", "phases", "hz", "subtransient_x_pct", "x_base_kva"},
        "to": {"voltage_v", "phases", "hz", "ampere_a", "wcr_ka"},
    },
    "ground_fault": {
        "from": {"secondary_v", "secondary_ln_v"}, "to": {"main_breaker_a", "gfp"},
    },
}

RULES_FOR: dict[tuple[str, str], list[str]] = {
    ("transformer", board): ["fault_duty", "voltage_match", "secondary_protection", "ground_fault"]
    for board in ("switchboard", "switchgear", "panelboard")
}
RULES_FOR.update({(source, "ups"): ["ups_bypass"]
                  for source in ("transformer", "utility", "generator", "other")})
RULES_FOR[("feeder", "chiller")] = ["chiller_feeder"]
RULES_FOR[("generator", "ats")] = ["generator_ats"]
RULES_FOR.update({(source, load): ["voltage_match"]
                  for source in ("transformer", "switchboard", "switchgear", "panelboard", "generator", "other")
                  for load in ("chiller", "other")})

# Our screening margin, not a standards requirement; motor contribution is omitted.
PASS_FRACTION = 0.90
# ANSI C84.1 / NEMA MG-1 nominal system -> utilization voltages.
UTILIZATION: dict[float, float] = {480: 460, 208: 200, 240: 230, 4160: 4000, 600: 575}
# NEC 240.6(A), standard ampere ratings through 6000 A.
STANDARD_AMPS = (15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 90, 100, 110,
                 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500, 600,
                 700, 800, 1000, 1200, 1600, 2000, 2500, 3000, 4000, 5000, 6000)
# NEC Tables 450.3(A) (primary > 1000 V) / 450.3(B) (<= 1000 V): 125% secondary screen.
SECONDARY_FACTOR = 1.25
# NEC 230.95: 1000 V since 2014; 240.13: 1000 V by 2017; 215.10: 600 V through
# 2020, 1000 V from 2023. These AC thresholds apply in 2023/2026 (2026: 230.95(A)).
GFP_AMPS, GFP_GROUND_VOLTS, GFP_LINE_VOLTS = 1000, 150, 1000
# NEC 240.85: straight voltage ratings are maximums; slash-rating grounding needs review.
EQUIPMENT_VOLTAGE_ASSUMPTION = (
    "equipment voltage rating treated as a maximum; slash ratings (for example 480Y/277 V breakers) not checked"
)
FAULT_ACTION = ("The fault study assumed different values. Update it with this submittal's "
                "values before release for manufacture.")
FAULT_CONFIRM_ACTION = "Confirm whether the fault study used these values; if not, request a study update."
LINK_NEED = "which package feeds which (one-line diagram or caller)"


def _fla(kva: float, volts: float, phases: float = 3) -> float:
    """Full-load amperes from the single/three-phase apparent-power relation (SI units)."""
    return kva * 1000 / (sqrt(3) * volts if phases == 3 else volts)


def _start(rule: str, source: PackageRecord, load: PackageRecord) -> InterfaceResult:
    """Start without a verdict until the required inputs have been checked."""
    return InterfaceResult(rule=rule, from_package=source.package, to_package=load.package,
                           state="INDETERMINATE", confidence=CONFIDENCE["screen_indeterminate"])


def _read(out: InterfaceResult, package: PackageRecord, name: str,
          optional: bool = False) -> float | None:
    """Admit only verified, finite canonical values and retain their evidence."""
    item = package.values.get(name)
    if item is None or not item.cite.verified:
        if not optional:
            out.needs.append(name)
        return None
    # Source wiring/Hz can be supplied in values despite omissions in per-type PARAMS.
    source_units = {"wires": "count", "phases": "count", "hz": "Hz"}
    unit = PARAMS[package.type].get(name, source_units.get(name))
    if unit is None or item.unit != unit:
        out.needs.append(f"unknown unit for {name}: {item.unit} (expected {unit})")
        return None
    value = item.value
    valid = isfinite(value) and (value >= 0 if unit == "bool" or name == "voltage_tol_pct" else value > 0)
    if unit == "bool":
        valid = valid and value in (0, 1)
    if name in {"phases", "wires"}:
        valid = valid and value.is_integer()
    if not valid:
        out.needs.append(f"invalid input {name}")
        return None
    out.inputs.append(InterfaceInput(package=package.package, name=name, value=value,
                                     unit=item.unit, cite=item.cite))
    return value


def _finish(out: InterfaceResult, passed: bool, result: float | None = None,
            limit: float | None = None) -> InterfaceResult:
    """Round display values only after comparison, and use one confidence policy."""
    if result is not None and limit is not None:
        if not isfinite(result) or not isfinite(limit) or result <= 0 or limit <= 0:
            out.needs.append("calculation outside supported numeric range")
        else:
            margin = (limit - result) / limit * 100
            if isfinite(margin):
                out.result, out.limit = round(result, 1), round(limit, 1)
                out.margin_pct = round(margin, 1)
            else:
                out.needs.append("calculation outside supported numeric range")
    if not out.needs:
        out.state = "PASS" if passed else "INVESTIGATE"
        out.action = "" if passed else "Have an engineer review the interface before release for manufacture."
    out.confidence = CONFIDENCE[f"screen_{out.state.lower()}"]
    return out


def fault_duty(source: PackageRecord, load: PackageRecord,
               utility: PackageRecord | None = None, series_forbidden: bool = False,
               iec: bool = False) -> InterfaceResult:
    """Screen transformer current against board rating, including stated tolerances."""
    return _fault_duty([source], load, utility, series_forbidden, iec)


def fault_action(inputs: list[InterfaceInput]) -> str:
    """Claim a discrepancy only for a verified pair of values for the same input."""
    cited = {(item.package, item.name, item.unit): item.value for item in inputs
             if item.cite.verified and item.cite.quote.strip() and isfinite(item.value)}
    for (package, name, unit), value in cited.items():
        if name.startswith("study_"):
            current = cited.get((package, name.removeprefix("study_"), unit))
            if current is not None and current != value:
                return FAULT_ACTION
    return FAULT_CONFIRM_ACTION


def _fault_duty(sources: list[PackageRecord], load: PackageRecord,
                utility: PackageRecord | None, series_forbidden: bool,
                iec: bool) -> InterfaceResult:
    """Sum linked transformer contributions for the conservative tie-closed case."""
    out = _start("fault_duty", sources[0], load)
    out.assumptions = ["motor contribution not included",
                       "three-phase symmetrical only; not valid for arc flash or ground faults",
                       "PASS line is 90% of rating: our screening margin, not a standard requirement; does not cover every motor load",
                       "use the guaranteed minimum %Z when the supplier states one"]
    if len(sources) > 1:
        out.assumptions.append("both sources in parallel (tie operation unknown)")
    mva = _read(out, utility, "fault_mva", optional=True) if utility is not None else None
    out.assumptions.append("utility treated as unlimited" if mva is None else
                           "utility MVA included; reactance-only approximation")
    rating = _read(out, load, "sccr_ka")
    series = _read(out, load, "series_rated") if series_forbidden else None
    currents: list[float] = []
    upper_currents: list[float] = []
    calculations: list[str] = []
    unknown_phases: list[str] = []
    for source in sources:
        kva = _read(out, source, "kva")
        volts = _read(out, source, "secondary_v")
        minimum = _read(out, source, "impedance_min_pct", optional=True)
        nominal = _read(out, source, "impedance_pct", optional=minimum is not None)
        dry_type = _read(out, source, "dry_type", optional=True)
        # IEEE C57.12.00 cl. 9.2: 7.5% above 2.5% Z, otherwise 10% (two-winding liquid units).
        # IEC 60076-1 Table 1: 10% below 10% Z, 7.5% at/above; this screen retains 10%.
        # UL 1561 listed dry-type units, 25 kVA and larger: 10% impedance tolerance.
        tolerance = 0.10
        if minimum is not None:
            basis = "guaranteed minimum %Z used; no tolerance applied" + (" (IEC 60076-1 flag set)" if iec else "")
        elif iec:
            basis = "IEC 60076-1 tolerance -10% (IEC flag set)"
        elif dry_type == 1:
            basis = "UL 1561 listed dry-type tolerance -10% (25 kVA and larger)"
        elif dry_type == 0:
            tolerance = 0.10 if nominal is not None and nominal <= 2.5 else 0.075
            basis = f"IEEE C57.12.00 liquid-immersed two-winding tolerance -{tolerance * 100:g}%"
        else:
            basis = "construction not stated: -10% used, which covers UL 1561 dry-type and IEEE liquid-immersed"
        out.assumptions.append(f"{source.package}: {basis}")
        if out.needs:
            continue
        assert kva is not None and volts is not None
        phases = _read(out, source, "phases", optional=True)
        if phases not in (None, 1, 3):
            out.needs.append("phase count")
        if out.needs:
            continue
        if phases != 3:
            out.assumptions = ["symmetrical current only; not valid for arc flash or ground faults"
                               if text == "three-phase symmetrical only; not valid for arc flash or ground faults"
                               else text for text in out.assumptions]
        if phases is None:
            unknown_phases.append(source.package)
        elif phases == 1:
            out.assumptions.append(f"{source.package}: single-phase (quoted); FLA = kVA x 1000 / V")
        try:
            fla = _fla(kva, volts, 1 if phases == 1 else 3)
            if minimum is not None:
                zmin = minimum
            else:
                assert nominal is not None  # _read records missing impedance in out.needs.
                zmin = nominal * (1 - tolerance)
            zu = 100 * kva / (mva * 1000) if mva is not None else 0.0
            impedance = (zmin + zu) / 100
            current = fla / impedance / 1000
            upper = _fla(kva, volts, 1) / impedance / 1000 if phases is None else current
        except ArithmeticError:
            out.needs.append("calculation outside supported numeric range")
            continue
        if not all(isfinite(value) and value > 0 for value in (fla, zmin, current, upper)) or not isfinite(zu):
            out.needs.append("calculation outside supported numeric range")
            continue
        currents.append(current)
        upper_currents.append(upper)
        zcalc = f"{minimum:g}" if minimum is not None else f"{nominal:g} x {1 - tolerance:g}"
        denominator = f"{volts:g}" if phases == 1 else f"(sqrt(3) x {volts:g})"
        calculations.append(
            f"{source.package}: FLA = {kva:g} x 1000 / {denominator} = {fla:.1f} A; "
            f"Zmin = {zcalc} = {zmin:.4f} % ({basis}); "
            + (f"Zu = 100 x {kva:g} / ({mva:g} x 1000) = {zu:.4f} %; " if mva is not None else "")
            + f"Isc = {fla:.4f} / (({zmin:.4f} + {zu:.4f}) / 100) / 1000 = {current:.1f} kA")
    out.calc = "; ".join(calculations)
    if out.needs:
        return out
    assert rating is not None
    total = sum(currents)
    out.calc += ("; summed Isc = " + " + ".join(f"{v:.4f}" for v in currents)
                 + f" = {total:.1f} kA" if len(currents) > 1 else "")
    pass_line = PASS_FRACTION * rating
    out.calc += f"; PASS line = 0.9 x {rating:g} = {pass_line:.1f} kA"
    series_blocked = series_forbidden and series == 1
    if series_blocked:
        out.assumptions.append("series rating shown; specification requires a fully rated board")
    passed = total <= pass_line and not series_blocked
    if unknown_phases:
        upper = sum(upper_currents)
        if not isfinite(upper):
            out.needs.append("calculation outside supported numeric range")
            return out
        upper_passed = upper <= pass_line and not series_blocked
        out.assumptions.append(
            f"{', '.join(unknown_phases)}: phases not quoted; "
            f"three-phase case {total:.1f} kA ({'PASS' if passed else 'INVESTIGATE'}), "
            f"single-phase case {upper:.1f} kA ({'PASS' if upper_passed else 'INVESTIGATE'}). "
            "The calculation shown uses three-phase for the unquoted sources."
        )
        if passed != upper_passed:
            out.needs.append("phase count")
            out.limit = round(rating, 1)
            return out
    _finish(out, passed, total, rating)
    if out.state == "INVESTIGATE":
        # A caller may include prior study inputs as cited study_<rating> values on the source record.
        by_package = {source.package: source for source in sources}
        for item in list(out.inputs):
            source_record = by_package.get(item.package)
            study = source_record.values.get(f"study_{item.name}") if source_record is not None else None
            if study is not None and study.cite.verified and study.unit == item.unit and isfinite(study.value):
                out.inputs.append(InterfaceInput(package=item.package, name=f"study_{item.name}", value=study.value,
                                                 unit=study.unit, cite=study.cite))
        out.action = fault_action(out.inputs)
    return out


def _voltage_name(source: PackageRecord) -> str:
    """Transformers expose secondary voltage; other sources expose system voltage."""
    return "secondary_v" if source.type == "transformer" else "voltage_v"


def voltage_match(source: PackageRecord, load: PackageRecord) -> InterfaceResult:
    """Compare voltage, phase count and frequency without inferring absent values."""
    out = _start("voltage_match", source, load)
    volts = _read(out, source, _voltage_name(source))
    rated = _read(out, load, "voltage_v")
    tolerance = _read(out, load, "voltage_tol_pct", optional=True)
    phases = _read(out, source, "phases"), _read(out, load, "phases")
    hz = _read(out, source, "hz"), _read(out, load, "hz")
    equipment = load.type in {"switchboard", "switchgear", "panelboard", "ats"}
    out.assumptions = ([EQUIPMENT_VOLTAGE_ASSUMPTION] if equipment else
                       ["ANSI C84.1 / NEMA MG-1 nominal system/utilization voltage table (motors and control)"])
    if out.needs:
        return out
    assert volts is not None and rated is not None
    if equipment:
        # NEC 240.85: conductor-to-conductor voltage must not exceed the straight rating.
        voltage_ok = volts <= rated
        out.calc = f"source = {volts:g} V <= equipment maximum = {rated:g} V: {voltage_ok}"
    elif tolerance is not None:
        low, high = rated * (1 - tolerance / 100), rated * (1 + tolerance / 100)
        if not isfinite(low) or not isfinite(high) or low <= 0:
            out.needs.append("invalid input voltage_tol_pct: band outside supported positive voltage range")
            return out
        voltage_ok = low <= volts <= high
        out.calc = f"voltage band = {rated:g} x (1 +/- {tolerance:g} / 100) = {low:.1f} to {high:.1f} V; source = {volts:g} V"
    else:
        voltage_ok = volts == rated or UTILIZATION.get(volts) == rated
        out.calc = f"source = {volts:g} V; load = {rated:g} V; equal or listed utilization pair = {voltage_ok}"
    out.calc += f"; phases {phases[0]:g} vs {phases[1]:g}; Hz {hz[0]:g} vs {hz[1]:g}"
    return _finish(out, voltage_ok and phases[0] == phases[1] and hz[0] == hz[1])


def secondary_protection(source: PackageRecord, load: PackageRecord) -> InterfaceResult:
    """Compare the main breaker with the next standard size at 125% of FLA."""
    out = _start("secondary_protection", source, load)
    kva, volts = _read(out, source, "kva"), _read(out, source, "secondary_v")
    breaker = _read(out, load, "main_breaker_a")
    primary = _read(out, source, "primary_v", optional=True)
    out.assumptions = ["NEC 450.3(A) for primaries over 1000 V; 450.3(B) for 1000 V or less; 125% secondary FLA screened here",
                       "next size up per Table Note 1, sizes from NEC 240.6(A); under 450.3(B) for fuses and non-adjustable breakers only",
                       "adjustable trip counts at its maximum setting (NEC 240.6(B)); restricted-access settings require review (240.6(C))",
                       "secondary protection is not always required: primary-only protection or supervised-location exceptions may apply; utility-owned transformers are outside NEC 450",
                       "adopted code edition and applicability require engineer review"]
    if primary is not None:
        # NEC Tables 450.3(A)/(B) split at 1000 V primary; the 125% screen is unchanged.
        table = "450.3(A)" if primary > 1000 else "450.3(B)"
        out.assumptions[0] = f"NEC Table {table}: primary {primary:g} V; 125% secondary FLA screened here"
    if out.needs:
        return out
    assert kva is not None and volts is not None and breaker is not None
    try:
        fla = _fla(kva, volts, 1 if _read(out, source, "phases", optional=True) == 1 else 3)
        raw = SECONDARY_FACTOR * fla
    except ArithmeticError:
        out.needs.append("calculation outside supported numeric range")
        return out
    limit = next((size for size in STANDARD_AMPS if size >= raw), None)
    out.calc = f"FLA = {kva:g} x 1000 / (sqrt(3) x {volts:g}) = {fla:.1f} A; 1.25 x {fla:.4f} = {raw:.1f} A"
    if limit is None or not isfinite(raw) or raw <= 0:
        out.needs.append("secondary protection limit above 6000 A or outside supported numeric range")
        return out
    out.calc += f"; next NEC 240.6(A) standard size = {limit:g} A; main breaker = {breaker:g} A"
    return _finish(out, breaker <= limit, breaker, limit)


def ups_bypass(source: PackageRecord, load: PackageRecord) -> InterfaceResult:
    """Check both printed bypass ranges and the stated phase and wire counts."""
    out = _start("ups_bypass", source, load)
    out.assumptions = ["the neutral reaches the UPS through the feeder",
                       "nominal values only; generator frequency excursions and slew rate versus the UPS sync window not screened",
                       "wires counted without the equipment grounding conductor (TSEWG TP-19)"]
    volts, hz = _read(out, source, _voltage_name(source)), _read(out, source, "hz")
    low_v, high_v = _read(out, load, "bypass_v_min"), _read(out, load, "bypass_v_max")
    low_hz, high_hz = _read(out, load, "bypass_hz_min"), _read(out, load, "bypass_hz_max")
    phases = _read(out, source, "phases"), _read(out, load, "phases")
    supplied = source.values.get("wires") is not None  # a supplied but unusable value is reported by _read
    source_wires = _read(out, source, "wires", optional=not supplied)
    if not supplied:
        if source.type == "transformer" and _read(out, source, "secondary_ln_v", optional=True):
            # A quoted line-to-neutral rating (480Y/277 V) is a wye secondary with a neutral: 3-phase 4-wire.
            # PARAMS has no wires value for a transformer, so this is the only cited source of it.
            source_wires = 4
            out.assumptions.append("transformer wye secondary (line-to-neutral rating quoted): neutral available at transformer; 4-wire source assumed; whether the feeder carries it to the UPS is not checked (TSEWG TP-19)")
        else:
            out.needs.append("wires")
    wires = source_wires, _read(out, load, "wires")
    if out.needs:
        return out
    assert low_v is not None and high_v is not None and volts is not None
    assert low_hz is not None and high_hz is not None and hz is not None
    assert wires[0] is not None and wires[1] is not None
    if low_v > high_v or low_hz > high_hz:
        out.needs.append("invalid input bypass range: minimum exceeds maximum")
        return out
    out.calc = (f"{low_v:g} <= {volts:g} <= {high_v:g} V; {low_hz:g} <= {hz:g} <= {high_hz:g} Hz; "
                f"phases {phases[0]:g} vs {phases[1]:g}; UPS wires {wires[1]:g} <= source wires {wires[0]:g}")
    # A 3-wire bypass on a 4-wire source leaves the neutral unused; a 4-wire bypass needs the source's neutral.
    return _finish(out, low_v <= volts <= high_v and low_hz <= hz <= high_hz
                   and phases[0] == phases[1] and wires[1] <= wires[0])


def chiller_feeder(source: PackageRecord, load: PackageRecord) -> InterfaceResult:
    """Keep both feeder comparisons visible, including when only one is complete."""
    out = _start("chiller_feeder", source, load)
    ampacity, mca = _read(out, source, "ampacity_a"), _read(out, load, "mca_a")
    breaker, mocp = _read(out, source, "ocpd_a"), _read(out, load, "mocp_a")
    out.assumptions = ["scheduled ampacity taken as printed; heat, grouping and NEC 110.14(C) terminal temperature corrections are the engineer's",
                       "a 'Max Fuse' marking permits fuses only (NEC 110.3(B)); the chiller's own short-circuit rating is not checked (NEC 440.10)"]
    checks: list[bool] = []
    calculations: list[str] = []
    if ampacity is not None and mca is not None:
        checks.append(ampacity >= mca)
        calculations.append(f"ampacity {ampacity:g} A >= MCA {mca:g} A: {checks[-1]}")
    if breaker is not None and mocp is not None:
        checks.append(breaker <= mocp)
        calculations.append(f"breaker {breaker:g} A <= MOCP {mocp:g} A: {checks[-1]}")
    out.calc = "; ".join(calculations)
    if checks and not all(checks):
        # A half already computed out of range must not be hidden by a missing other half.
        _finish(out, False)
        out.state, out.confidence = "INVESTIGATE", CONFIDENCE["screen_investigate"]
        out.action = "Have an engineer review the interface before release for manufacture."
        return out
    return _finish(out, all(checks))


def generator_ats(source: PackageRecord, load: PackageRecord) -> InterfaceResult:
    """Screen matching ratings, continuous current and UL 1008 withstand current independently."""
    out = _start("generator_ats", source, load)
    out.assumptions = [
        "transfer switch continuous rating compared with generator full-load current (sizing practice, not a code minimum)",
        "X″d -10% tolerance applied (PT-6008)",
        "the withstand rating's basis (time-based, specific breaker or fuse) is not checked",
        "utility-side fault current is not screened here and often governs",
        "motor contribution not included; line-to-ground current can exceed this three-phase value (PT-6008 / IEEE 142)",
        "UL 1008 withstand and closing rating; PASS line is 90% of rating: our screening margin, not a standard requirement",
        EQUIPMENT_VOLTAGE_ASSUMPTION,
    ]
    kva = _read(out, source, "kva")
    volts, rated = _read(out, source, "voltage_v"), _read(out, load, "voltage_v")
    phases, load_phases = _read(out, source, "phases"), _read(out, load, "phases")
    hz, load_hz = _read(out, source, "hz"), _read(out, load, "hz")
    reactance = _read(out, source, "subtransient_x_pct")
    base = _read(out, source, "x_base_kva", optional=True)
    if base is None:
        out.assumptions.append("current is a lower bound because the X″d base is not known")
    elif kva is not None and base < kva:
        out.needs.append("x_base_kva is below the generator rating; check the data sheet basis")
    out.needs = [need.replace("subtransient_x_pct", "subtransient reactance (subtransient_x_pct)") for need in out.needs]
    amps, rating = _read(out, load, "ampere_a"), _read(out, load, "wcr_ka")
    if phases is not None and phases not in (1, 3):
        out.needs.append("generator phases must be 1 or 3 for full-load current")
        phases = None
    checks: list[bool] = []
    calculations: list[str] = []
    for name, actual, expected in (("voltage V", volts, rated), ("phases", phases, load_phases), ("Hz", hz, load_hz)):
        if actual is not None and expected is not None:
            # NEC 240.85: equipment voltage is a maximum; phase count and Hz must match.
            checks.append(actual <= expected if name == "voltage V" else actual == expected)
            comparison = "<= equipment maximum" if name == "voltage V" else "vs"
            calculations.append(f"{name} {actual:g} {comparison} {expected:g}: {checks[-1]}")
    current = None
    if kva is not None and volts is not None and phases in (1, 3):
        # Single/three-phase apparent-power relation; kVA to VA and A to kA are SI conversions.
        fla = _fla(kva, volts, phases)
        if not isfinite(fla) or fla <= 0:
            out.needs.append("full-load current outside supported numeric range")
        else:
            calculations.append(f"FLA = {kva:g} x 1000 / ({'sqrt(3) x ' if phases == 3 else ''}{volts:g}) = {fla:.1f} A")
            if amps is not None:
                checks.append(amps >= fla)
                calculations.append(f"continuous rating {amps:g} A >= FLA {fla:.1f} A: {checks[-1]}")
            if reactance is not None and (base is None or base >= kva):
                try:
                    # Per-unit reactance changes in proportion to the new / stated kVA base (PT-6008).
                    gen_reactance = reactance if base is None else reactance * (kva / base)
                    # PT-6008, Generator reactances: use the worst-case minus 10% X″d tolerance.
                    current = fla / (0.9 * gen_reactance / 100) / 1000
                except ArithmeticError:
                    current = float("inf")
                if not isfinite(current) or current <= 0:
                    out.needs.append("fault current outside supported numeric range")
                    current = None
                else:
                    if base is not None:
                        calculations.append(f"X″d_gen = {reactance:g} x {kva:g} / {base:g} = {gen_reactance:.6f} %; "
                                            f"X″d min = 0.9 x {gen_reactance:.6f} = {0.9 * gen_reactance:.6f} % (PT-6008 -10% tolerance)")
                    label = "I (lower bound)" if base is None else "I"
                    calculations.append(f"{label} = {fla:.4f} / (0.9 x {gen_reactance:g} / 100) / 1000 = {current:.2f} kA")
                    if rating is not None:
                        checks.append(current <= PASS_FRACTION * rating)
                        calculations.append(f"PASS line = {PASS_FRACTION:g} x WCR {rating:g} = {PASS_FRACTION * rating:g} kA (UL 1008)")
                    if base is None and (rating is None or current <= PASS_FRACTION * rating):
                        out.needs.append("kVA base of the printed subtransient reactance (alternator rating); the computed current is a lower bound")
    out.calc = "; ".join(calculations)
    _finish(out, all(checks), current, rating)
    if out.result is not None:
        assert current is not None  # _finish only sets result when this calculation is present.
        out.result = round(current, 2)
    if checks and not all(checks):
        # A computed out-of-range half remains visible even if another half is missing.
        out.state, out.confidence = "INVESTIGATE", CONFIDENCE["screen_investigate"]
        out.action = "Have an engineer review the interface before release for manufacture."
    return out


def ground_fault(source: PackageRecord, load: PackageRecord) -> InterfaceResult:
    """Screen the NEC equipment protection threshold, leaving exceptions to the engineer."""
    out = _start("ground_fault", source, load)
    out.assumptions = [
        "NEC 230.95 (services), 215.10 (feeders) and 240.13 (building disconnects)",
        "solidly grounded assumed; a wye rating does not prove solid grounding; high-resistance grounded systems are exempt (NEC 230.95)",
        "an adjustable breaker counts at its highest setting the installed device can take (NEC 230.95)",
        "exceptions (continuous industrial process, fire pumps, protection provided upstream) are the engineer's",
    ]
    breaker = _read(out, load, "main_breaker_a", optional=True)
    volts = _read(out, source, "secondary_v", optional=True)
    neutral = _read(out, source, "secondary_ln_v", optional=True)
    reason = ""
    if breaker is not None and breaker < GFP_AMPS:
        reason = f"main breaker {breaker:g} A is below {GFP_AMPS} A"
    elif volts is not None and volts > GFP_LINE_VOLTS:
        reason = f"secondary {volts:g} V is above {GFP_LINE_VOLTS} V phase-to-phase"
    elif neutral is not None and neutral <= GFP_GROUND_VOLTS:
        reason = f"secondary {neutral:g} V to ground is at or below {GFP_GROUND_VOLTS} V"
    if reason:
        out.calc = reason + "; protection not required by this screen"
        _finish(out, True)  # a threshold, not a rating: no result/limit pair to compare
        out.margin_pct = None
        return out
    if breaker is None:
        out.needs.append("main_breaker_a")
    if volts is None:
        out.needs.append("secondary_v")
    if neutral is None:
        out.needs.append("whether the transformer secondary is a solidly grounded wye (for example 480Y/277 V)")
    if out.needs:
        return out
    gfp = _read(out, load, "gfp")
    out.needs = [need.replace("gfp", "whether the main has ground-fault protection of equipment") for need in out.needs]
    out.calc = (f"main breaker {breaker:g} A >= {GFP_AMPS} A; secondary {volts:g} V <= {GFP_LINE_VOLTS} V; "
                f"{neutral:g} V to ground > {GFP_GROUND_VOLTS} V; "
                + ("ground-fault protection not stated" if gfp is None else f"ground-fault protection {'provided' if gfp else 'not provided'}"))
    _finish(out, gfp == 1)
    out.margin_pct = None
    if out.state == "INVESTIGATE":
        out.action = "Confirm ground-fault protection of equipment on the main, or the exception that applies, before release for manufacture."
    return out


def check_interfaces(packages: list[PackageRecord], links: list[Link],
                     utility: PackageRecord | None = None, series_forbidden: bool = False,
                     iec: bool = False) -> list[InterfaceResult]:
    """Run only supported directed interfaces, using verified or caller-supplied links."""
    connected = {(link.from_package, link.to_package) for link in links
                 if link.source == "caller" or (link.cite is not None and link.cite.verified)}
    names = [package.package for package in packages]
    duplicate_names = len(names) != len(set(names))
    outputs: list[InterfaceResult] = []
    checks = {"voltage_match": voltage_match, "secondary_protection": secondary_protection,
              "ups_bypass": ups_bypass, "chiller_feeder": chiller_feeder,
              "generator_ats": generator_ats, "ground_fault": ground_fault}
    # A load with at least one linked source is wired; its other unlinked candidates are
    # simply not connected. Only a load with no linked source at all needs the question.
    fed = {to for frm, to in connected
           for p in packages if p.package == frm
           for q in packages if q.package == to and RULES_FOR.get((p.type, q.type))}
    for source in packages:
        for load in packages:
            if source is load:
                continue
            rules = RULES_FOR.get((source.type, load.type), [])
            if not rules:
                continue
            if not duplicate_names and (source.package, load.package) not in connected and load.package in fed:
                continue
            if duplicate_names or (source.package, load.package) not in connected:
                out = _start(rules[0], source, load)
                out.needs = ["ambiguous duplicate package names" if duplicate_names else LINK_NEED]
                outputs.append(out)
                continue
            for rule in rules:
                if rule == "fault_duty":
                    sources = [p for p in packages if p.type == "transformer"
                               and (p.package, load.package) in connected]
                    if source is not sources[0]:
                        continue
                    outputs.append(_fault_duty(sources, load, utility, series_forbidden, iec))
                else:
                    outputs.append(checks[rule](source, load))
    by_name = {package.package: package for package in packages}
    for frm, to in sorted(connected):
        src_pkg, load_pkg = by_name.get(frm), by_name.get(to)
        if src_pkg is None or load_pkg is None or duplicate_names or (src_pkg.type, load_pkg.type) in RULES_FOR:
            continue
        out = _start("not_screened", src_pkg, load_pkg)
        hint = (f"; if {to} feeds {frm}, declare the link that way"
                if (load_pkg.type, src_pkg.type) in RULES_FOR else "")
        out.needs = [f"no screening rule for {src_pkg.type} -> {load_pkg.type}: an engineer checks this connection{hint}"]
        outputs.append(out)
    return outputs
