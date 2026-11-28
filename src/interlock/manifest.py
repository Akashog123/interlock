"""Manifest validation, routing and serialization shared by project entry points."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from pydantic import ValidationError

from interlock import docs
from interlock.paths import PACKAGE_NAME, InputError, resolve_doc
from interlock.plain import plain
from interlock.schema import PARAMS, Requirement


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
            if type(value[name]) is not kind:
                description = {dict: "an object", list: "a list", str: "text", int: "an integer", bool: "true or false"}
                raise InputError(f"{where} '{name}' must be {description[kind]}")

    fields(config, "manifest", {"spec": dict}, {"project": str, "packages": list, "links": list,
           "changes": list, "bids": dict, "dates": list, "series_forbidden": bool, "iec": bool})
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
            found += [entry[key] for key in ("lead_time_doc", "review_doc") if key in entry]
    return found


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
