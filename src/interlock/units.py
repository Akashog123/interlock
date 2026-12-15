"""Parse and convert engineering quantities without model arithmetic.

Read explicit engineering quantities without inferring missing units or ratings."""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import NamedTuple, TypedDict

from interlock.docs import norm


class QuantityExtra(TypedDict, total=False):
    """Metadata printed alongside a quantity; keys describe distinct parsed forms."""
    number: float
    line_neutral_v: float
    wye: bool
    hz_set: list[float]
    tolerance_pct: tuple[float, float]
    phases: float | None
    wires: float | None
    maximum: bool


@dataclass
class Quantity:
    value: float | None = None
    low: float | None = None
    high: float | None = None
    unit: str | None = None
    dim: str | None = None
    text: str = ""
    extra: QuantityExtra = field(default_factory=QuantityExtra)
    reason: str | None = None


# SI decimal prefixes (BIPM SI Brochure); temperature scales remain separate.
_UNITS = {
    "va": (0.001, "kVA", "apparent_power"),
    "kva": (1, "kVA", "apparent_power"),
    "mva": (1000, "kVA", "apparent_power"),
    "v": (1, "V", "voltage"), "kv": (1000, "V", "voltage"),
    # IEC 60050 distinguishes direct and alternating voltage. Power ratings printed as plain "V"
    # are AC, so VAC is V; a DC voltage is its own unit and never equals an AC one.
    "vdc": (1, "VDC", "voltage_dc"), "kvdc": (1000, "VDC", "voltage_dc"),
    "a": (0.001, "kA", "current"), "ka": (1, "kA", "current"),
    "%": (1, "%", "percent"), "hz": (1, "Hz", "frequency"),
    "w": (0.001, "kW", "real_power"),
    "kw": (1, "kW", "real_power"), "mw": (1000, "kW", "real_power"),
    "degc": (1, "degC", "temperature"),
    "degf": (1, "degF", "temperature"),
    # NIST SP 811: gallon is a volume unit. Keep gallons without assuming US or imperial litres.
    "gal": (1, "gal", "volume"),
    "count": (1, "count", "count"),
    # Time in days. Gregorian mean year 365.2425 d, month = year/12; exact enough for warranty
    # and lead-time comparisons, and "5 years" vs "60 months" compare equal.
    "day": (1, "day", "time"), "week": (7, "day", "time"),
    "month": (365.2425 / 12, "day", "time"), "year": (365.2425, "day", "time"),
    "hour": (1 / 24, "day", "time"), "minute": (1 / 1440, "day", "time"), "second": (1 / 86400, "day", "time"),
    "db": (1, "dB", "sound"),
    # 1 in = 25.4 mm exactly (international yard and pound agreement, 1959).
    "inch": (1, "in", "length"), "mm": (1 / 25.4, "in", "length"), "ft": (12, "in", "length"),
    "mil": (0.001, "in", "length"), "micron": (1 / 25400, "in", "length"),
    # Pressure in kPa. 1 psi = 0.45359237 kg x 9.80665 m/s2 / 0.0254**2 m2 = 6.894757293168 kPa
    # (exact by definition). "bar" and bare "Pa" are left out: "No. 5 bar" is reinforcing bar.
    # Gauge (psig) and unstated pressures are treated
    # alike, as specs state working pressure as gauge; absolute (psia) stays unrecognised.
    "kpa": (1, "kPa", "pressure"), "mpa": (1000, "kPa", "pressure"),
    "psi": (6.894757293168, "kPa", "pressure"),
    # Flow in L/s. US gallon = 3.785411784 L; cubic foot = 28.316846592 L (both exact).
    "l/s": (1, "L/s", "flow"), "gpm": (3.785411784 / 60, "L/s", "flow"),
    "cfm": (28.316846592 / 60, "L/s", "flow"),
    "rpm": (1, "rpm", "rotational_speed"),
    # Mechanical horsepower = 550 ft-lbf/s = 0.745699872 kW (exact); brake horsepower is the same unit.
    "hp": (0.745699872, "kW", "real_power"),
}
_ALIASES = {
    "volts": "v", "volt": "v", "amps": "a", "amp": "a",
    "amperes": "a", "ampere": "a", "kaic": "ka", "ka sccr": "ka",
    "aic": "a", "percent": "%", "°c": "degc", "° c": "degc",
    "c": "degc", "degrees c": "degc", "degree c": "degc",
    "degrees celsius": "degc", "degree celsius": "degc", "deg c": "degc",
    "°f": "degf", "° f": "degf", "deg f": "degf",
    "degrees f": "degf", "degree f": "degf",
    "degrees fahrenheit": "degf", "degree fahrenheit": "degf",
    "v dc": "vdc", "volt dc": "vdc", "volts dc": "vdc", "kv dc": "kvdc",
    "v ac": "v", "volt ac": "v", "volts ac": "v", "kv ac": "kv",
    "kilovolt dc": "kvdc", "kilovolts dc": "kvdc",
    "kilovolt ac": "kv", "kilovolts ac": "kv",
    "gallon": "gal", "gallons": "gal",
    "ph": "count", "phase": "count", "phases": "count",
    "ø": "count", "φ": "count", "wire": "count", "wires": "count",
    "hertz": "hz", "vac": "v", "kvac": "kv", "dba": "db",
    "inches": "inch", "feet": "ft", "foot": "ft",
    "days": "day", "weeks": "week", "wk": "week", "wks": "week",
    "months": "month", "years": "year", "yr": "year", "yrs": "year",
    "hours": "hour", "hr": "hour", "hrs": "hour", "minutes": "minute", "seconds": "second", "sec": "second", "s": "second", "min": "minute",
    "mils": "mil", "microns": "micron", "µm": "micron",
    "psig": "psi", "pounds per square inch": "psi", "lps": "l/s", "r/min": "rpm", "bhp": "hp",
}
# Canonical names resolve to themselves ("in" is how inches are stored), but are not added to the
# text pattern: a bare "in" in prose is the preposition ("3 in series").
_CANONICAL = {norm(c): (1.0, c, d) for _, c, d in _UNITS.values()}
# Words that make "X per <word>" a compound unit when <word> is not itself in the table.
_DENOMINATORS = {"ton", "square", "sq", "cubic", "linear", "lb", "lbs", "pound", "pounds", "kg",
                 "gallon", "gallons", "foot", "feet", "meter", "metre", "liter", "litre"}
NUMBER = r"(?:\d+(?:,\d+)*(?:\.\d+)?|\.\d+)"  # no exponent; _prepare writes 1.5E6 as a plain decimal
# Supplier ceiling qualifiers bind only to the immediately following number.
CEILING_PREFIX = r"(?:\b(?:up\s+to|maximum|not\s+exceeding)\b|\bmax\.|<=|≤)\s*"
_NUMBER_WORDS = {word: str(n) for n, word in enumerate(
    ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"))}
_UNIT = "(?:" + "|".join(
    re.escape(u).replace(r"\ ", r"\s+")
    for u in sorted((_UNITS.keys() | _ALIASES.keys()) - {"s"}, key=len, reverse=True)
) + r")(?![a-z])"
_TOKEN = re.compile(
    rf"(?<![\w.,])(?P<pm>±|\+/-)?\s*(?P<a>[+-]?{NUMBER})"
    # A hyphen joins number and unit only when the following token is a recognised unit.
    rf"(?:\s*-?\s*(?P<u1>{_UNIT}))?"
    # A second unit belongs to a second number; "15 kV phase to phase" keeps its kV.
    rf"(?:\s*(?P<sep>y\s*/|/|to\b|-)\s*(?P<b>[+-]?{NUMBER})(?:\s*(?P<u2>{_UNIT}))?)?", re.IGNORECASE,
)


def _unit(unit: str) -> tuple[float, str, str] | None:
    # SI Brochure: lower-case m is milli, never the mega prefix M.
    if unit.strip().startswith("m") and re.fullmatch(r"m(?:w|va|var)", unit.strip(), re.IGNORECASE):
        return None
    key = norm(unit)
    item = _UNITS.get(_ALIASES.get(key, key)) or _CANONICAL.get(key)
    if item is None:
        # A data sheet's "480 / 277 V Wye": the winding connection names the voltage, not the unit.
        bare = re.sub(r"\s+(?:solidly\s+)?(?:grounded\s+)?(?:wye|delta)$", "", key)
        if bare != key:
            found = _UNITS.get(_ALIASES.get(bare, bare)) or _CANONICAL.get(bare)
            item = found if found and found[2] == "voltage" else None
    return item


def canonical_unit(unit: str) -> str | None:
    """Return the canonical unit, leaving unknown spellings unresolved."""
    item = _unit(unit)
    return item[1] if item else None


def alias_of(unit: str) -> str | None:
    """Table spelling of a printed alias, before prefix folding. "kAIC" is "ka", not "kA"."""
    return _ALIASES.get(norm(unit))


def same_unknown_spelling(printed: str, claimed: str) -> bool:
    """Unknown units match only the same printed spelling. "mVAR" is not "MVAR"."""
    left = printed.strip().rstrip(".")
    if re.fullmatch(r"m(?:w|va|var)", left):
        return False  # a lowercase m prefix is milli, and milli is not a unit here
    return left == claimed.strip().rstrip(".")


def to_canonical(value: float, unit: str) -> tuple[float, str] | None:
    """Apply SI prefixes only to known units and finite numbers."""
    item = _unit(unit)
    if item is None or not math.isfinite(value * item[0]):
        return None
    return value * item[0], item[1]


def convert(value: float, unit_from: str, unit_to: str) -> float | None:
    """Convert compatible dimensions; never treat power as voltage or current."""
    source, target = _unit(unit_from), _unit(unit_to)
    if source is None or target is None or source[2] != target[2]:
        return None
    # Limit: no F<->C conversion (absolute vs rise is ambiguous); add when a caller can say which
    if source[2] == "temperature" and source[1] != target[1]:
        return None
    result = value * source[0] / target[0]
    return result if math.isfinite(result) else None


def _number(text: str) -> float:
    """Interpret the task's comma rule before applying float conversion."""
    if "," in text:
        parts = text.split(",")
        grouped = all(len(p) == 3 for p in parts[1:-1]) and len(parts[-1].split(".")[0]) == 3
        text = "".join(parts) if grouped else text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return math.nan


def _quantity(match: re.Match, text: str, wires: bool) -> Quantity:
    """Keep ranges and alternatives separate from single nominal values."""
    a = _number(match["a"])
    unit = match["u2"] or match["u1"]
    q = Quantity(text=match.group().strip())
    after = re.match(r"\s*(?:per\s+|/\s*)([a-z]+)", text[match.end():], re.IGNORECASE)
    per = _unit(after[1]) if after else None
    # A count ("per phase", "per pole") qualifies; a measure ("per mil", "per ton") divides.
    if unit is not None and after and ((per and per[2] != "count") or after[1].lower() in _DENOMINATORS):
        # "4,000 volts per mil" is a dielectric strength, not 4000 V: a compound unit is never
        # read as its first word. "125 kA per mode" is a qualifier and keeps its unit.
        q.unit, q.reason = unit, "compound unit not supported"
        return q
    if unit is not None and re.match(r"-?\s*(?:pounds?|lbs?|lbf)\b", text[match.end():], re.IGNORECASE):
        # "160 inch-pound" is a torque or impact energy, not a length.
        q.unit, q.reason = unit, "compound unit not supported"
        return q
    if unit is None:
        suffix = re.match(r"\s*([a-z°%]+)\b", text[match.end():], re.IGNORECASE)
        # "480Y" is a wye voltage. The Y is the winding connection, not an unknown unit.
        if suffix and norm(suffix[1]) == "y" and not match["b"]:
            q.value, q.unit, q.dim = a, "V", "voltage"
            q.extra = {"wye": True}
            return q
        # "480Y/277" names both windings and prints no trailing volt unit.
        if match["b"] and match["sep"] and "y" in match["sep"].lower():
            neutral = _number(match["b"])
            if math.isfinite(a) and math.isfinite(neutral):
                q.value, q.unit, q.dim = a, "V", "voltage"
                q.extra = {"line_neutral_v": neutral, "wye": True}
                return q
        q.unit = suffix[1] if suffix else None
        q.extra = {"number": a}
        q.reason = "unit not recognised" if suffix else "unit is missing"
        return q
    item = _unit("count" if wires else unit)
    if item is None:
        q.unit, q.reason = unit, "unit not recognised"
        return q
    factor, q.unit, q.dim = item
    a *= factor
    if not math.isfinite(a):
        q.reason = "number is ambiguous or not finite"
        return q
    if match["u1"] and match["u2"]:
        converted = convert(_number(match["a"]), match["u1"], match["u2"])
        if converted is None:
            q.reason = "range units have different dimensions"
            return q
        a = converted * factor
    b = _number(match["b"]) * factor if match["b"] else None
    if b is not None and not math.isfinite(b):
        q.reason = "number is ambiguous or not finite"
    elif match["pm"]:
        q.low, q.high = -abs(a), abs(a)
        if q.dim == "percent":
            q.extra["tolerance_pct"] = (q.low, q.high)
        q.reason = "tolerance has no nominal value"
    elif b is not None and "/" in match["sep"]:
        if q.dim == "voltage":
            # Balanced wye line/neutral voltages differ by sqrt(3), rounded on labels.
            if "y" in match["sep"].lower() or round(a / math.sqrt(3)) == round(b):
                q.value = a
                q.extra = {"line_neutral_v": b, "wye": True}
            elif round(b / math.sqrt(3)) == round(a):  # written low/high, e.g. 277/480 V
                q.value = b
                q.extra = {"line_neutral_v": a, "wye": True}
            else:
                q.reason = "slash voltage connection is ambiguous"
        elif q.dim == "frequency":
            q.extra = {"hz_set": [a, b]}
            q.reason = "alternative frequencies have no single nominal value"
        else:
            q.reason = "slash values are ambiguous for this unit"
    elif b is not None:
        if a > b:
            q.reason = "range lower bound exceeds upper bound"
        else:
            q.low, q.high = a, b
            if q.dim == "percent":
                q.extra["tolerance_pct"] = (a, b)
            q.reason = "range has no nominal value"
    else:
        q.value = a
    if q.dim == "count":
        q.extra["wires" if wires or "wire" in unit.lower() else "phases"] = q.value
    return q


class _Hit(NamedTuple):
    quantity: Quantity
    match: re.Match[str]
    base: int
    source: str


_SCI = re.compile(r"(?<![\w.,])(\d+(?:\.\d+)?)[eE]([+-]?\d+)(?![\w.])")
def _date_shaped(listed: str, *, unit_follows: bool = False) -> bool:
    """Three parts and a year, and the other two can be a month and a day.

    "12/15/2026" and "3/4/2025" are dates. "60/50/25" is not: 60 is neither a month
    nor a day. "380/400/415" has a 3-digit last part, so it stays a list of ratings.
    A recognised unit after the list is a date only when the last part has 4 digits,
    so "12/24/48 VDC" stays a list of ratings and "12/15/2026 A" stays a date.
    """
    parts = listed.split("/")
    year_len = (4,) if unit_follows else (2, 4)
    if len(parts) != 3 or len(parts[-1]) not in year_len or not all(part.isdigit() for part in parts):
        return False
    first, second = int(parts[0]), int(parts[1])
    return (1 <= first <= 12 and 1 <= second <= 31) or (1 <= first <= 31 and 1 <= second <= 12)


def _slash_list(match: re.Match[str]) -> str:
    """Keep each number when a recognised unit follows; otherwise close the list."""
    listed = match.group("list")
    unit = match.group("unit")
    if listed and _date_shaped(listed, unit_follows=bool(unit and _unit(unit))):
        # "12/15/2026 A" is a date, not 15 A. Drop the numbers and leave the letter.
        return " " + match.group(0)[len(listed):]
    if listed and unit and _unit(unit):
        return " ".join(f"{number} {unit}" for number in listed.split("/"))
    return " " + match.group(0)[len(listed):]


_MULTI_SLASH = re.compile(
    rf"(?<![\w.,])(?P<list>\d+(?:/\d+){{2,}})(?![\w.])(?:[ \t]+(?P<unit>{_UNIT})(?![\w]))?",
    re.IGNORECASE,
)
_BETWEEN = re.compile(
    r"\bbetween\s+([+-]?(?:\d+(?:,\d+)*(?:\.\d+)?|\.\d+))\s+and\s+"
    r"([+-]?(?:\d+(?:,\d+)*(?:\.\d+)?|\.\d+))",
    re.IGNORECASE,
)
# A % that follows a digit belongs to that number ("50% 24"), not to the bare number after it.
_HEADER_UNIT = re.compile(
    r"(?:\(\s*(?P<paren>[A-Za-z°%µ][A-Za-z°%µ/.²³]{0,7})\s*\)|"
    r"(?P<lead>(?<![\d.])(?<![\d.]\s)%[A-Za-z]*))\s*[:=|]*\s*$",
    re.IGNORECASE,
)
_QUALIFIERS = {"nominal", "typical", "approx", "approximately", "rated", "min", "max", "minimum", "maximum"}
_NEXT_CELL = re.compile(
    r"\s+[A-Za-z][A-Za-z°%µ/.²³]{0,24}\s+"
    r"\(\s*[A-Za-z°%µ][A-Za-z°%µ/.²³]{0,7}\s*\)\s*[:=|]*\s*[+-]?(?:\d|\.\d)",
    re.IGNORECASE,
)


def _plain_exponent(match: re.Match[str]) -> str:
    """1.5E6 and 1.2e-3 become plain decimals. Leave a token that still needs an exponent."""
    number = Decimal(match.group(1)) * (Decimal(10) ** int(match.group(2)))
    plain = format(number, "f")
    if "e" in plain.lower():
        return match.group(0)
    if "." in plain:
        plain = plain.rstrip("0").rstrip(".")
    return plain or "0"


def _prepare(text: str) -> str:
    """Normalise one quote so the token scan and the occurrence spans share a string."""
    source = _SCI.sub(_plain_exponent, norm(text, lower=False))
    # Mixed fractions such as "2-1/2" or "2 1/2" (proper fraction only) become decimals.
    source = re.sub(r"\b(\d+)[- ](\d+)/(\d+)\b",
                    lambda m: f"{int(m[1]) + int(m[2]) / int(m[3]):g}" if 0 < int(m[2]) < int(m[3]) else m[0],
                    source)
    # Only a proper fraction directly before % has this meaning (tolerances stay unresolved).
    source = re.sub(r"\b(plus\s+or\s+minus\s+)?(\d+)/(2|3|4|8)(?=\s*%)",
                    lambda m: str(int(m[2]) / int(m[3])) if not m[1] and 0 < int(m[2]) < int(m[3]) else m[0],
                    source, flags=re.IGNORECASE)
    source = re.sub(rf"\b(plus\s+or\s+)?minus\s+(?={NUMBER})",
                    lambda m: m[0] if m[1] else "-", source, flags=re.IGNORECASE)
    # Word counts of objects stay words; only recognised units admit number words.
    source = re.sub(rf"\b({'|'.join(_NUMBER_WORDS)})\s+(?={_UNIT})",
                    lambda m: _NUMBER_WORDS[m[1].lower()] + " ", source, flags=re.IGNORECASE)
    # Shop fractions before a unit ("1/2-inch", "3/8-in"); binary denominators only, so "277/480 V"
    # keeps its wye meaning. A hyphen-attached "in" is inches ("1-in high"); a bare "in" is not.
    source = re.sub(r"(?<![\d/.])(\d+)/(2|4|8|16|32|64)\b(?=\s*-?\s*[a-z\"])",
                    lambda m: f"{int(m[1]) / int(m[2]):g}" if int(m[1]) < int(m[2]) else m[0], source,
                    flags=re.IGNORECASE)
    source = re.sub(r"(\d)-in\b", r"\1 inch", source, flags=re.IGNORECASE)
    # An inch mark right after a number ('6.0" x 18.0"'; norm turns a curly mark straight), unless the
    # number closes a quotation ('see "Table 3"'): an odd count of quote marks not after a digit opens one.
    source = re.sub(r'(?<=\d)"(?![\w"])',
                    lambda m: m[0] if len(re.findall(r'(?<!\d)"', source[:m.start()])) % 2 else " inch", source)
    # "65,000 rms symmetrical amperes": the qualifier sits between number and unit. Symmetrical rms
    # is how short-circuit ratings are stated, so it is dropped. "Asymmetrical" is a different
    # quantity and is left in place, so it does not parse and goes to a person.
    source = re.sub(r"(\d)\s+(?:rms\s+)?(?:symmetrical|sym\.?)?\s*(?:rms\s+)?(?=(?:amperes|ampere|amps|amp|kaic|ka|a)\b)",
                    r"\1 ", source, flags=re.IGNORECASE)
    # Single-letter s is time only in an explicit range, avoiding prose and current qualifiers.
    source = re.sub(rf"({NUMBER}[ \t]*(?:to|-)[ \t]*{NUMBER})[ \t]+s\b",
                    r"\1 seconds", source, flags=re.IGNORECASE)
    # Dual frequency ratings share a unit on one line; other alternatives remain catalogue choices.
    source = re.sub(rf"(?<![\w.,])({NUMBER})[ \t]*(?:Hz[ \t]*)?(?:or|&)[ \t]*({NUMBER})[ \t]*Hz\b",
                    r"\1/\2 Hz", source, flags=re.IGNORECASE)
    # "12/15/2026 A" is a date, so it stays closed. "480/3/60" has no unit, so it stays
    # closed too. "380/400/415 V" is each voltage. "2000/5 A" has one slash and is closed
    # with the slash rule below.
    source = _MULTI_SLASH.sub(_slash_list, source)
    # "between 380 and 415 V" is the same printed range as "380 to 415 V".
    source = _BETWEEN.sub(r"\1 to \2", source)
    # "±0.5 to ±5.0" is the same span as "±0.5 to 5.0". The second sign is not another tolerance.
    source = re.sub(r"\bto\s*±\s*", "to ", source)
    return source


def _hits_prepared(source: str, base: int = 0) -> list[_Hit]:
    """Token scan over one already prepared string. `base` keeps spans inside the parent quote."""
    hits: list[_Hit] = []
    previous, previous_end = None, 0
    for match in _TOKEN.finditer(source):
        # W means wires only immediately after an explicit phase count.
        wires = bool(
            previous and previous.extra.get("phases") is not None
            and not source[previous_end:match.start()].strip(" ,;")
            and (match["u2"] or match["u1"] or "").lower() == "w"
        )
        q = _quantity(match, source, wires)
        if q.value is not None and re.search(CEILING_PREFIX + r"$", source[:match.start()], re.IGNORECASE):
            q.extra["maximum"] = True
        if q.reason == "range units have different dimensions" and match["sep"] and {
                (_unit(match["u1"]) or (0, "", ""))[2], (_unit(match["u2"]) or (0, "", ""))[2]} == {"voltage", "voltage_dc"}:
            # "24 VDC to 120 VAC" names two values (a relay's input and output), not a range.
            added = (_hits_prepared(_prepare(source[match.start():match.start("sep")]), base + match.start())
                     + _hits_prepared(_prepare(source[match.start("b"):match.end()]), base + match.start("b")))
            hits += added
            previous, previous_end = (added[-1].quantity if added else q), match.end()
            continue
        if (q.reason == "slash voltage connection is ambiguous" and match["u1"] and match["u2"]
                and norm(match["u1"]) == norm(match["u2"]) and "y" not in match["sep"].lower()):
            # "8.3 kV/14.4 kV": each number carries the same printed unit, so these are two stated
            # voltages. A mixed pair ("4.16 kV/480 V", primary/secondary) stays unresolved.
            added = (_hits_prepared(_prepare(source[match.start():match.start("sep")]), base + match.start())
                     + _hits_prepared(_prepare(source[match.start("b"):match.end()]), base + match.start("b")))
            hits += added
            previous, previous_end = (added[-1].quantity if added else q), match.end()
            continue
        if q.dim == "current" and re.match(r"\s*(?:rms\s+)?asym(?:metrical|\.)?\b",
                                           source[match.end():], re.IGNORECASE):
            q.value, q.low, q.high = None, None, None
            q.reason = "asymmetrical current is not a symmetrical rating"
        hits.append(_Hit(q, match, base, source))
        previous, previous_end = q, match.end()
    return hits


def parse(text: str) -> list[Quantity]:
    """Return quantities in order, explaining missing or unsupported input."""
    source = _prepare(text)
    found = _hits_prepared(source)
    return [hit.quantity for hit in found] or [Quantity(text=text, reason=source or "input is empty")]


def parse_value(text: str, want_dim: str | None = None) -> Quantity | None:
    """Return the first quantity of the requested dimension, if present."""
    return next((q for q in parse(text) if want_dim is None or q.dim == want_dim), None)

_PHASE_WORDS = {"ph", "phase", "phases", "ø", "φ"}
_WIRE_WORDS = {"wire", "wires"}


def count_family(unit: str | None) -> str | None:
    """'phases' or 'wires' when the word is one of those; a generic count is neither."""
    if not unit:
        return None
    key = norm(unit)
    if key in _PHASE_WORDS:
        return "phases"
    if key in _WIRE_WORDS:
        return "wires"
    return None


def families_match(claimed: str | None, printed: str | None) -> bool:
    """A phase count is not a wire count. Generic 'count' matches either word."""
    left, right = count_family(claimed), count_family(printed)
    return not left or not right or left == right


def percent_agrees(claimed: str | None, printed: str | None) -> bool:
    """A percent value matches only a percent number, and the reverse."""
    left = claimed is not None and canonical_unit(claimed) == "%"
    right = printed is not None and canonical_unit(printed) == "%"
    return left == right if left or right else True


def dimensions_compatible(claimed: str | None, printed: str | None) -> bool:
    """A recognised printed unit matches only a claim of the same dimension.

    An unrecognised spelling, or a number with no unit, does not decide here.
    degC and degF share a dimension name and still do not match.
    """
    if claimed is None or printed is None:
        return True
    if canonical_unit(claimed) is None or canonical_unit(printed) is None:
        return True
    return convert(1, printed, claimed) is not None


def printed_voltage_satisfies(printed: str | None, claimed: str | None) -> bool:
    """A printed VAC or VDC satisfies claimed V. A plain printed V satisfies claimed VDC.

    The boundary check does not use this: V and VDC stay different dimensions there,
    and VAC never satisfies VDC.
    """
    if not printed or not claimed:
        return False
    plain_printed = norm(printed) in {"v", "volt", "volts"}
    plain_claimed = norm(claimed) in {"v", "volt", "volts"}
    if plain_claimed and canonical_unit(printed) == "VDC":
        return True
    return plain_printed and canonical_unit(claimed) == "VDC"


def matches_two_occurrences(occs: tuple[Occurrence, ...], ok: Callable[[Occurrence, Occurrence], bool]) -> bool:
    """A range is two different printed occurrences, not one grouped span. 6-6 is not 5-6."""
    return any(i != j and ok(a, b) for i, a in enumerate(occs) for j, b in enumerate(occs))


@dataclass(frozen=True)
class Occurrence:
    """One printed number and the unit read on that span.

    `number` is the digits on the page after fraction and decimal-comma reading,
    before an SI prefix is applied. `range_id` ties the two ends of one printed range.
    """
    start: int
    end: int
    number: float
    unit: str | None
    text: str
    family: str | None = None
    range_id: int | None = None
    compound: bool = False


_SKIPPED = {
    "compound unit not supported",
    "number is ambiguous or not finite",
    "range units have different dimensions",
    "range lower bound exceeds upper bound",
    "slash voltage connection is ambiguous",
    "slash values are ambiguous for this unit",
    "asymmetrical current is not a symmetrical rating",
}


def _footnote(hit: _Hit) -> bool:
    """'[1]' is a marker. '[1 kA]' would be a rating and is kept."""
    match = hit.match
    if match["b"] or match["u1"] or match["u2"] or match["pm"]:
        return False
    start, end = match.start("a"), match.end("a")
    return hit.source[:start].rstrip().endswith("[") and hit.source[end:].lstrip().startswith("]")


def _family(quantity: Quantity) -> str | None:
    if quantity.extra.get("wires") is not None:
        return "wire"
    if quantity.extra.get("phases") is not None:
        return "phase"
    return None


def _count_token(quantity: Quantity) -> str | None:
    """'3 PH 4 W' is four wires. The letter W is watts only when it is not that count."""
    family = _family(quantity)
    if quantity.dim == "count" and family is not None:
        return family
    return None


def _side_token(hit: _Hit, side: str) -> str | None:
    counted = _count_token(hit.quantity)
    if counted is not None:
        return counted
    match = hit.match
    if side == "b":
        return match["u2"] or match["u1"] or hit.quantity.unit
    return match["u1"] or match["u2"] or hit.quantity.unit


def _one(hit: _Hit, group: str, unit: str | None, range_id: int | None) -> Occurrence | None:
    match = hit.match
    if match[group] is None:
        return None
    start, end = match.start(group), match.end(group)
    number = _number(match[group])
    if not math.isfinite(number):
        return None
    return Occurrence(hit.base + start, hit.base + end, number, unit, hit.source[start:end],
                      _family(hit.quantity), range_id)


def _explicit_sign(text: str | None) -> bool:
    return text is not None and text[:1] in {"+", "-"}


def _header_unit(before: str) -> str | None:
    """Column unit of a bare cell: "(mm):", "(%) |", "(%Z)", "(Z%)", "%Z".

    A parenthesised label that contains % is percent. "Voltage:" names volts.
    The label is the one at this number. "75 typical, 120 max" keeps the label
    that stands before the first sibling.
    """
    def read(text: str) -> str | None:
        found = _HEADER_UNIT.search(text)
        if found is not None:
            paren = found.group("paren")
            if paren is None or "%" in paren:
                return "%"
            return paren
        if re.search(r"\bvoltage\s*[:=]?\s*$", text, re.IGNORECASE):
            return "V"
        return None

    direct = read(before)
    if direct is not None:
        return direct
    qualifiers = "|".join(sorted(_QUALIFIERS, key=len, reverse=True))
    peeled = re.sub(
        rf"(?:(?<![\w.,]){NUMBER}\s+(?:{qualifiers})\s*,\s*)+$",
        "",
        before,
        flags=re.IGNORECASE,
    )
    if peeled == before:
        return None
    return read(peeled)


def _skippable_tail(hit: _Hit) -> bool:
    """A short qualifier, or the next column's label, is not this number's unit."""
    after = hit.source[hit.match.end():]
    if _NEXT_CELL.match(after):
        return True
    rest = after
    skipped = False
    while True:
        word = re.match(r"[ \t]*([A-Za-z]+)\b", rest)
        if word is None:
            return skipped
        token = word.group(1)
        if token.lower() not in _QUALIFIERS or _unit(token) is not None:
            return skipped
        skipped = True
        rest = re.sub(r"^[ \t]*,", "", rest[word.end():])


def _each_end(hit: _Hit) -> list[Occurrence]:
    """Each number of a slash, with the unit printed on that side or the shared trailing unit."""
    match = hit.match
    left = match["u1"] or match["u2"]
    right = match["u2"] or match["u1"]
    return [item for item in (_one(hit, "a", left, None), _one(hit, "b", right, None)) if item is not None]


def _from_hit(hit: _Hit) -> list[Occurrence]:
    if _footnote(hit):
        return []
    quantity, match = hit.quantity, hit.match
    if quantity.reason == "compound unit not supported":
        # "160 inch-pound" is not a length, and evidence keeps that refusal. The independent
        # re-check still sees the printed number with the first unit word, as it always has.
        single = _one(hit, "a", match["u1"] or match["u2"], None)
        return [replace(single, compound=True)] if single is not None else []
    if quantity.reason == "slash voltage connection is ambiguous" and match["b"]:
        # "120/240 V" and "4.16 kV/480 V" each print two voltages. parse() stays unresolved.
        return _each_end(hit)
    if quantity.reason == "slash values are ambiguous for this unit" and match["b"]:
        # "+10 %/-15 %" names a unit on each side. "+10/-15 %" shares the one trailing unit
        # when both ends print a sign. "2000/5 A" has one unit and no signs, and stays closed.
        shared = bool(match["u1"] or match["u2"])
        signed = _explicit_sign(match["a"]) and _explicit_sign(match["b"])
        if (match["u1"] and match["u2"]) or (shared and signed):
            return _each_end(hit)
    if quantity.reason == "range lower bound exceeds upper bound" and match["b"]:
        # "40 to -20 °C" still prints both temperatures. The quantity stays an invalid range.
        ident = hit.base + match.start()
        pair = [_one(hit, "a", _side_token(hit, "a"), ident), _one(hit, "b", _side_token(hit, "b"), ident)]
        return [item for item in pair if item is not None]
    if quantity.reason in _SKIPPED:
        return []
    if quantity.extra.get("wye") and match["b"]:
        token = match["u2"] or match["u1"] or "V"
        pair = [_one(hit, "a", token, None), _one(hit, "b", token, None)]
        return [item for item in pair if item is not None]
    if quantity.extra.get("wye"):
        single = _one(hit, "a", "V", None)
        return [single] if single is not None else []
    if quantity.extra.get("hz_set") and match["b"]:
        token = match["u2"] or match["u1"] or "Hz"
        pair = [_one(hit, "a", token, None), _one(hit, "b", token, None)]
        return [item for item in pair if item is not None]
    if quantity.reason == "range has no nominal value" and match["b"]:
        ident = hit.base + match.start()
        pair = [_one(hit, "a", _side_token(hit, "a"), ident), _one(hit, "b", _side_token(hit, "b"), ident)]
        return [item for item in pair if item is not None]
    if quantity.reason == "tolerance has no nominal value":
        if match["b"]:
            # "±0.5 to 5.0 Hz" prints 0.5 and 5.0. It is not the symmetric band ±0.5.
            ident = hit.base + match.start()
            pair = [_one(hit, "a", _side_token(hit, "a"), ident),
                    _one(hit, "b", _side_token(hit, "b"), ident)]
            return [replace(item, number=abs(item.number)) for item in pair if item is not None]
        # ±7.5% prints one magnitude and means both signs. It is not a 7.5-to-7.5 range.
        single = _one(hit, "a", _side_token(hit, "a"), None)
        if single is None:
            return []
        magnitude = abs(single.number)
        positive = replace(single, number=magnitude)
        return [positive, replace(positive, number=-magnitude)]
    if quantity.reason == "unit not recognised" and match["b"]:
        # "2/0 AWG" is one wire size. A slash with an unknown unit proves neither end.
        # "10-20 kg" prints both ends of one range.
        sep = match["sep"] or ""
        if "/" in sep:
            return []
        ident = hit.base + match.start()
        header = _header_unit(hit.source[:match.start("a")]) if _skippable_tail(hit) else None
        token = header if header is not None else quantity.unit
        pair = [_one(hit, "a", token, ident), _one(hit, "b", token, ident)]
        return [item for item in pair if item is not None]
    if quantity.reason == "unit is missing" or (
            quantity.reason == "unit not recognised" and _skippable_tail(hit)):
        header = _header_unit(hit.source[:match.start("a")])
        if quantity.reason == "unit is missing" or header is not None:
            if quantity.reason == "unit is missing" and match["b"] and "/" not in (match["sep"] or ""):
                # "±10 to 20" prints 20 as well as 10. Neither number carries a unit.
                ident = hit.base + match.start()
                pair = [_one(hit, "a", header, ident), _one(hit, "b", header, ident)]
                return [item for item in pair if item is not None]
            single = _one(hit, "a", header, None)
            return [single] if single is not None else []
    if quantity.reason == "unit not recognised" or quantity.value is not None or quantity.reason is None:
        single = _one(hit, "a", _side_token(hit, "a"), None)
        return [single] if single is not None else []
    return []


def occurrences(text: str) -> tuple[Occurrence, ...]:
    """Each printed number, bound to the unit on its own span.

    The unit is attached while that span is read, and it stays through range and
    fraction rewriting. Another equal number later in the quote does not replace it.
    Page search does not use this list.
    """
    found: list[Occurrence] = []
    for hit in _hits_prepared(_prepare(text)):
        found.extend(_from_hit(hit))
    return tuple(found)


# Compatibility for existing callers and tests.
_NUMBER = NUMBER
