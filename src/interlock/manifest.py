"""Manifest validation, routing and serialization shared by project entry points."""
from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date
from pathlib import Path, PureWindowsPath
from typing import Any, NotRequired, TypedDict

from pydantic import ValidationError

from interlock import docs
from interlock.paths import MAX_SIDE_FILE, PACKAGE_NAME, InputError, resolve_doc
from interlock.plain import plain
from interlock.schema import (
    PARAMS,
    Cite,
    FxRate,
    PackageValue,
    RecoveryOffer,
    Requirement,
)

MAX_SUBSTITUTES = 5


def route_requirements(requirements: list[Requirement], sections: dict[str, str]
                       ) -> tuple[dict[str, list[Requirement]], list[Requirement]]:
    """Give each package the requirements of its spec section, and return the ones no section owns.

    A requirement's package is its nearest heading, often a subheading ("Engine", "B. Battery
    charger") that names no package. Specs run section by section, so such a requirement belongs
    to the section matched last before it. When every package names the same section, the whole
    page range is that section. Requirements before the first matched heading stay unrouted and
    are reported, never dropped silently.
    """
    keys = {name: docs.norm(section) for name, section in sections.items()}
    routed: dict[str, list[Requirement]] = {name: [] for name in sections}
    distinct = {key for key in keys.values() if key}
    if len(distinct) == 1:
        for name, key in keys.items():
            routed[name] = list(requirements) if key else []
        return routed, []
    unrouted: list[Requirement] = []
    current: set[str] = set()
    for r in requirements:
        matched = {key for key in distinct if key in docs.norm(r.package)}
        current = matched or current
        if not current:
            unrouted.append(r)
            continue
        for name, key in keys.items():
            if key in current:
                routed[name].append(r)
    return routed, unrouted


SCHEDULE_HEADER = ["activity", "need_by", "item"]
MAX_SCHEDULE_ROWS = 500
MAX_SCHEDULE_TEXT = 200
_SHOWN_ERRORS = 20
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class ScheduleRow(TypedDict):
    row: int  # the spreadsheet's row number: the header is row 1, so the first record is row 2
    activity: str  # stored raw: a leading =, +, - or @ is kept as typed and never evaluated
    need_by: str  # YYYY-MM-DD
    item: str


class ScheduleError(InputError):
    """A schedule CSV that cannot be used, with one message per bad row."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        shown = "; ".join(errors[:_SHOWN_ERRORS])
        more = len(errors) - _SHOWN_ERRORS
        super().__init__(shown + (f"; and {more} more rows with problems" if more > 0 else ""))


def schedule_path(value: object) -> None:
    """A manifest's schedule is a relative .csv path; containment is checked again when it is read."""
    text = value if isinstance(value, str) else ""
    path = PureWindowsPath(text)  # reads both separators, and drive or UNC prefixes, on every platform
    if not text.strip() or path.drive or path.root or ".." in path.parts or path.suffix.lower() != ".csv":
        raise InputError("manifest 'schedule' must be a relative path to a .csv file in the manifest's folder")


def library_path(value: object) -> None:
    """A manifest's equivalents library is a relative folder beneath the manifest's folder; run_project resolves
    it again, after links, strictly within that folder (K1 §3.8)."""
    text = value if isinstance(value, str) else ""
    path = PureWindowsPath(text)  # reads both separators, and drive or UNC prefixes, on every platform
    if (not text.strip() or path.drive or path.root or not path.parts
            or any(part in (".", "..") for part in path.parts)):
        raise InputError("manifest 'equivalents' library must be a relative folder inside the manifest's folder")


def parse_schedule(text: str) -> list[ScheduleRow]:
    """Read a schedule CSV (header activity,need_by,item; UTF-8, BOM allowed). Pure: the same parser serves
    local manifests and UI uploads. Raises ScheduleError naming every bad row; nothing is evaluated."""
    if not isinstance(text, str):
        raise ScheduleError(["schedule must be text"])
    if len(text.encode("utf-8", "replace")) > MAX_SIDE_FILE:
        raise ScheduleError([f"schedule is larger than {MAX_SIDE_FILE} bytes"])
    reader = csv.reader(io.StringIO(text.removeprefix("﻿"), newline=""), strict=True)
    rows: list[ScheduleRow] = []
    errors: list[str] = []
    number = 0
    try:
        header = next(reader, None)
        if header is None:
            raise ScheduleError(["schedule is empty; its first line must be activity,need_by,item"])
        if header != SCHEDULE_HEADER:
            raise ScheduleError(["schedule's first line must be exactly activity,need_by,item"])
        number = 1  # the header; row numbers match what a spreadsheet shows
        for cells in reader:
            number += 1
            if not any(cell.strip() for cell in cells):
                continue  # a blank line, or a spreadsheet's empty ",," row
            if len(rows) + len(errors) >= MAX_SCHEDULE_ROWS:
                raise ScheduleError([f"schedule has more than {MAX_SCHEDULE_ROWS} rows"])
            if len(cells) != len(SCHEDULE_HEADER):
                errors.append(f"schedule row {number}: needs exactly 3 cells: activity, need_by, item")
                continue
            activity, need_by, item = cells
            problems = []
            if not activity.strip() or len(activity) > MAX_SCHEDULE_TEXT:
                problems.append(f"activity must be 1 to {MAX_SCHEDULE_TEXT} characters")
            elif _CONTROL.search(activity):
                problems.append("activity must be one line of text")
            if not _ISO_DATE.fullmatch(need_by) or not _valid_date(need_by):
                problems.append("need_by must be a date written YYYY-MM-DD")
            if not item or len(item) > MAX_SCHEDULE_TEXT or _CONTROL.search(item):
                problems.append(f"item must be 1 to {MAX_SCHEDULE_TEXT} characters on one line")
            elif item.strip() != item:
                problems.append("item must not start or end with a space")
            if problems:
                errors.append(f"schedule row {number}: " + "; ".join(problems))
                continue
            rows.append(ScheduleRow(row=number, activity=activity, need_by=need_by, item=item))
    except csv.Error:
        raise ScheduleError([f"schedule row {number + 1}: could not be read as CSV"]) from None
    if errors:
        raise ScheduleError(errors)
    if not rows:
        raise ScheduleError(["schedule has no rows under its header"])
    return rows


def _valid_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _citation(row: dict, prefix: str = "") -> Cite:
    return Cite(doc=row["doc"], page=row[prefix + "page"], quote=row[prefix + "quote"])


def manifest_offer(row: dict) -> RecoveryOffer:
    values = {key: row[key] for key in RecoveryOffer.model_fields if key in row}
    for prefix in ("lead_time", "premium", "valid"):
        if prefix + "_page" in row:
            values[prefix + "_cite"] = _citation(row, prefix + "_")
    return RecoveryOffer.model_validate(values)


def manifest_rate(row: dict) -> FxRate:
    values = {key: row[key] for key in FxRate.model_fields if key in row}
    return FxRate.model_validate(values | {"source": _citation(row) if "doc" in row else None})


def manifest_ld(row: dict) -> PackageValue:
    return PackageValue(value=row["value"], unit=row["currency"], cite=_citation(row))


def manifest_fields(config: dict) -> None:
    """Name malformed manifest fields before orchestration dereferences them."""
    def fields(value: object, where: str, required: dict, optional: dict | None = None) -> None:
        if not isinstance(value, dict):
            raise InputError(f"{where} must be an object")
        for name, kind in (required | (optional or {})).items():
            if name not in value:
                if name in required:
                    verb = "is missing" if where == "manifest" else "has no"
                    raise InputError(f"{where} {verb} '{name}'")
                continue
            if kind is float:
                if type(value[name]) not in (int, float):
                    raise InputError(f"{where} '{name}' must be a number")
                try:
                    finite = math.isfinite(value[name])
                except OverflowError:
                    finite = False
                if not finite:
                    raise InputError(f"{where} '{name}' must be finite")
                if name in ("premium", "lead_time_weeks_max") and value[name] < 0:
                    raise InputError(f"{where} '{name}' must be non-negative")
            elif type(value[name]) is not kind:
                description = {dict: "an object", list: "a list", str: "text", int: "an integer", bool: "true or false"}
                raise InputError(f"{where} '{name}' must be {description[kind]}")
            elif name in ("currency", "from_ccy", "to_ccy", "base_currency") and not value[name].strip():
                raise InputError(f"{where} '{name}' must not be blank")

    fields(config, "manifest", {"spec": dict}, {"project": str, "packages": list, "links": list,
           "changes": list, "bids": dict, "dates": list, "series_forbidden": bool, "iec": bool,
           "offers": list, "ld_per_day": dict, "fx_rates": list, "decision_date": str, "base_currency": str,
           "schedule": str, "equivalents": dict})
    if "schedule" in config:
        schedule_path(config["schedule"])
    fields(config["spec"], "spec", {"doc": str}, {"first_page": int, "last_page": int})
    if "as_of" in config:
        try:
            date.fromisoformat(config["as_of"])
        except (TypeError, ValueError):
            raise InputError("manifest 'as_of' must be a date written YYYY-MM-DD") from None
    names = set()
    for index, entry in enumerate(config.get("packages", [])):
        where = f"package '{entry['name']}'" if isinstance(entry, dict) and "name" in entry else f"package {index + 1}"
        fields(entry, where, {"name": str, "type": str, "spec_section": str}, {"submittal": str})
        if not PACKAGE_NAME.fullmatch(entry["name"]) or entry["name"] in {".", ".."}:
            raise InputError(f"{where} name must be 1-40 letters, digits, dot, dash or underscore")
        if entry["type"] not in PARAMS:
            raise InputError(f"{where} has unknown type '{entry['type']}'")
        names.add(entry["name"])
    schedule = {}
    for entry in config.get("dates", []):
        if isinstance(entry, dict) and isinstance(entry.get("item"), str):
            item = entry["item"]
            if item in schedule:
                raise InputError(f"duplicate dates item '{item}'")
            schedule[item] = entry.get("package", item)

    def exact(row: dict, where: str, required: dict, optional: dict) -> None:
        fields(row, where, required, optional)
        if extra := sorted(set(row) - required.keys() - optional.keys()):
            raise InputError(f"{where} has unknown field '{extra[0]}'")

    source = {"doc": str, "page": int, "quote": str}
    approval = {"approved_by": str, "approved_on": str}
    try:
        if "decision_date" in config:
            try:
                date.fromisoformat(config["decision_date"])
            except ValueError:
                raise InputError("manifest 'decision_date' must be a date written YYYY-MM-DD") from None
        substitutes = 0
        for number, row in enumerate(config.get("offers", []), 1):
            where = f"offer {number}"
            exact(row, where, {"item": str, "kind": str, "party": str, "doc": str,
                               "lead_time_weeks_min": float, "lead_time_weeks_max": float,
                               "lead_time_page": int, "lead_time_quote": str},
                  approval | {"premium": float, "currency": str, "premium_page": int, "premium_quote": str,
                              "valid_until": str, "valid_page": int, "valid_quote": str, "substitute_doc": str,
                              "substitute_findings": list, "substitute_screens": list})
            for prefix in ("premium", "valid"):
                if (prefix + "_page" in row) != (prefix + "_quote" in row):
                    raise InputError(f"{where} needs both '{prefix}_page' and '{prefix}_quote'")
            if row["item"] not in schedule:
                raise InputError(f"{where} item '{row['item']}' is not in the schedule")
            if row["kind"] == "substitute":
                substitutes += 1
                if substitutes > MAX_SUBSTITUTES:
                    raise InputError(f"manifest allows at most {MAX_SUBSTITUTES} substitutes")
                if not row.get("substitute_doc", "").strip():
                    raise InputError(f"{where} has no 'substitute_doc'")
                package = schedule[row["item"]]
                if not isinstance(package, str) or package not in names:
                    raise InputError(f"{where} names unknown package '{package}'")
            else:
                for field in ("substitute_doc", "substitute_findings", "substitute_screens"):
                    if field in row:
                        raise InputError(f"{where} '{field}' requires kind 'substitute'")
            manifest_offer(row)
        if "ld_per_day" in config:
            where = "ld_per_day"
            exact(config[where], where, source | {"value": float, "currency": str}, {})
            if config[where]["value"] <= 0:
                raise InputError("ld_per_day 'value' must be positive")
            manifest_ld(config[where])
        for number, row in enumerate(config.get("fx_rates", []), 1):
            where = f"fx rate {number}"
            exact(row, where, {"from_ccy": str, "to_ccy": str, "rate": float, "rate_date": str},
                  source | approval | {"source_url": str})
            if source.keys() & row.keys() and not source.keys() <= row.keys():
                raise InputError(f"{where} needs 'doc', 'page' and 'quote' together")
            manifest_rate(row)
    except ValidationError as exc:
        raise InputError(f"{where}: {project_reason(exc)}") from None
    if "equivalents" in config:
        exact(config["equivalents"], "equivalents", {"package": str, "library": str}, {})
        if config["equivalents"]["package"] not in names:
            raise InputError(f"equivalents names unknown package '{config['equivalents']['package']}'")
        library_path(config["equivalents"]["library"])
    for index, entry in enumerate(config.get("links", [])):
        fields(entry, f"link {index + 1}", {"from": str, "to": str})
        for name in (entry["from"], entry["to"]):
            if name not in names:
                raise InputError(f"link {index + 1} names unknown package '{name}'")
    for index, entry in enumerate(config.get("changes", [])):
        fields(entry, f"change {index + 1}", {"old": str, "new": str}, {"package": str})
    if config.get("bids"):
        fields(config["bids"], "bids", {"package": str, "bids": list})
        for index, entry in enumerate(config["bids"]["bids"]):
            where = f"bid {index + 1}"
            fields(entry, where, {"bidder": str, "doc": str})
            if entry.get("price") is not None:
                if type(entry["price"]) not in (int, float):
                    raise InputError(f"{where} 'price' must be a number")
                fields(entry, where, {"currency": str, "price_page": int, "price_quote": str})
            if entry.get("lead_time_weeks_min") is not None:
                for key in ("lead_time_weeks_min", "lead_time_weeks_max"):
                    if type(entry.get(key)) not in (int, float):
                        raise InputError(f"{where} '{key}' must be a number")
                fields(entry, where, {"lead_time_page": int, "lead_time_quote": str}, {"lead_time_basis": str})
                if entry.get("lead_time_basis", "unknown") not in ("approval", "order", "unknown"):
                    raise InputError(f"{where} 'lead_time_basis' must be approval, order or unknown")


def validate_manifest(config: object) -> None:
    """Public check of a manifest's shape: the same one run_project applies before reading any document."""
    if not isinstance(config, dict):
        raise InputError("manifest must be an object")
    manifest_fields(config)


def project_reason(exc: Exception) -> str:
    """Expose input field problems while keeping unexpected implementation details private."""
    if isinstance(exc, InputError):
        return plain(str(exc))
    if isinstance(exc, KeyError):
        return plain(f"manifest is missing '{exc.args[0]}'")
    if isinstance(exc, ValidationError):
        error = exc.errors(include_url=False, include_input=False)[0]
        field = ".".join(str(part) for part in error["loc"]) or "value"
        return plain(f"manifest field '{field}': {error['msg']}")
    return "project could not finish; check the manifest and document files"


class DocumentPackage(TypedDict):
    name: str
    type: str
    submittal: NotRequired[str]
    spec_section: NotRequired[str]


class PackageLink(TypedDict):
    from_package: str
    to_package: str

def _cite_doc(value: object) -> list[object]:
    """The document a nested cite object names, when it names one."""
    if isinstance(value, dict) and "doc" in value:
        return [value["doc"]]
    return []


def manifest_docs(manifest: dict) -> list[object]:
    """Every document field a manifest can name, so none can point outside the project's uploads."""
    spec = manifest.get("spec")
    found: list[object] = [spec.get("doc") if isinstance(spec, dict) else None]
    packages = manifest.get("packages")
    found += [p.get("submittal") for p in packages if isinstance(p, dict) and "submittal" in p] \
        if isinstance(packages, list) else []
    changes = manifest.get("changes")
    for change in changes if isinstance(changes, list) else []:
        if isinstance(change, dict):
            found += [change.get("old"), change.get("new")]
    bids = manifest.get("bids")
    if isinstance(bids, dict) and isinstance(bids.get("bids"), list):
        for bid in bids["bids"]:
            if isinstance(bid, dict):
                found += [bid.get("doc")] + [bid[key] for key in ("price_doc", "lead_time_doc") if key in bid]
    dates = manifest.get("dates")
    for entry in dates if isinstance(dates, list) else []:
        if isinstance(entry, dict):
            # date_item copies cite and review_cite; the flat keys are the other pair.
            found += [entry[key] for key in ("lead_time_doc", "review_doc") if key in entry]
            found += _cite_doc(entry.get("cite")) + _cite_doc(entry.get("review_cite"))
    for key in ("offers", "fx_rates"):
        rows = manifest.get(key)
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict):
                if "doc" in row:
                    found.append(row["doc"])
                if key == "offers":
                    # manifest_offer copies these when present; the flat page/quote form uses doc.
                    for cite_key in ("lead_time_cite", "premium_cite", "valid_cite"):
                        found += _cite_doc(row.get(cite_key))
                    if row.get("kind") == "substitute" and "substitute_doc" in row:
                        found.append(row["substitute_doc"])
    if isinstance(ld := manifest.get("ld_per_day"), dict):
        found.append(ld.get("doc"))
    return found


def manifest_files(manifest: dict) -> list[object]:
    """Every file a manifest names, documents and its schedule CSV: none of them may be removed while
    a run's manifest names it."""
    return manifest_docs(manifest) + ([manifest["schedule"]] if "schedule" in manifest else [])


def write_manifest(path: Path, manifest: dict) -> None:
    """Use the same reproducible manifest JSON from HTTP and document tools."""
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

def build_manifest(spec: str, packages: list[DocumentPackage], links: list[PackageLink] | None,
                   first: int | None, last: int | None, project: str) -> dict[str, Any]:
    """Build and validate a caller's document manifest before creating run files."""
    manifest: dict[str, Any] = {"project": str(project or "")[:200] or Path(str(spec)).stem,
                                "spec": {"doc": resolve_doc(spec)}}
    if first is not None:
        manifest["spec"]["first_page"] = first
    if last is not None:
        manifest["spec"]["last_page"] = last
    manifest["packages"] = []
    for entry in packages or []:
        if not isinstance(entry, dict):
            raise InputError("each package must be an object")
        row = {"name": str(entry.get("name", "")), "type": str(entry.get("type", "")),
               "spec_section": str(entry.get("spec_section") or entry.get("type", ""))}
        if entry.get("submittal"):
            row["submittal"] = resolve_doc(str(entry["submittal"]))
        manifest["packages"].append(row)
    if links:
        if any(not isinstance(link, dict) for link in links):
            raise InputError("each link must be an object")
        manifest["links"] = [{"from": str(link.get("from_package", "")), "to": str(link.get("to_package", ""))}
                             for link in links]
    validate_manifest(manifest)
    return manifest
