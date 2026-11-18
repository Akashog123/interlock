"""Shared, audited tool wiring for MCP, CLI and future HTTP callers.

Project manifests use this format (document paths are relative to the manifest):
{"project": "name", "spec": {"doc": "path or id", "first_page": 1, "last_page": 9},
 "packages": [{"name": "t1", "type": "transformer", "spec_section": "transformer", "submittal": "path"},
              {"name": "msb1", "type": "switchboard", "spec_section": "switchboard", "submittal": "path"}],
 "links": [{"from": "t1", "to": "msb1"}],
 "series_forbidden": true, "changes": [{"old": "path", "new": "path", "package": "t1"}],
 "bids": {"package": "t1", "bids": [{"bidder": "A", "doc": "path", "price": 182000,
          "currency": "USD", "price_page": 1, "price_quote": "..."}]},
 "dates": [{"item": "t1", "required_on_site": "2027-03-15", "lead_time_weeks_min": 30,
            "lead_time_weeks_max": 40, "review_days": 14}]}

build_package preserves the requested (record, notes) service API. Its MCP
adapter uses build_package_result to expose the existing SubmittalResult envelope.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from interlock import (
    changes,
    dates,
    docs,
    evidence,
    interfaces,
    leveling,
    submittal,
    units,
)
from interlock import extract as extraction
from interlock.llm import LLM
from interlock.reverify import reverify
from interlock.schema import (
    PARAMS,
    Bid,
    ChangeResult,
    Cite,
    Coverage,
    DateItem,
    DateRun,
    ExtractResult,
    Finding,
    InterfaceResult,
    InterfaceRun,
    LevelResult,
    Link,
    PackageRecord,
    PackageValue,
    Requirement,
    RunInfo,
    SubmittalResult,
)

_folder: ContextVar[Path | None] = ContextVar("manifest_folder", default=None)
_audit_lock = threading.Lock()


class InputError(ValueError):
    """An intentionally plain input error that can be returned to callers."""


def _json(value: object) -> str:
    """Serialize models and ordinary tool inputs consistently for hashes and files."""
    def default(item: object) -> object:
        if isinstance(item, BaseModel):
            return item.model_dump(mode="json", by_alias=True)
        if isinstance(item, (Path, date)):
            return str(item)
        raise TypeError("unsupported JSON input")
    return json.dumps(value, default=default, sort_keys=True, ensure_ascii=False)


def _plain(text: str) -> str:
    """Remove configured credentials and verdict words from operational messages."""
    for name, value in os.environ.items():
        if value and name.endswith(("KEY", "TOKEN", "SECRET")):
            text = text.replace(value, "[redacted]")
    return re.sub(r"\b(unsafe|fails|violation|non-compliant)\b", "requires review", text, flags=re.IGNORECASE)


def _call[T: BaseModel](tool: str, inputs: dict, output: T, action: Callable[[], T]) -> T:
    """Contain tool exceptions and write one metadata-only audit line per call."""
    started = time.perf_counter()
    run_id = uuid4().hex
    try:
        output = action()
    except Exception as exc:  # noqa: BLE001 - the public contract contains every tool exception
        output.error = str(exc) if isinstance(exc, InputError) else f"tool error ({type(exc).__name__})"
        if hasattr(output, "needs_human"):
            output.needs_human.append(output.error)
    output.error = _plain(output.error) if output.error else None
    output.run.tool, output.run.log_id = tool, run_id
    output.run.seconds = time.perf_counter() - started
    try:
        _audit(tool, inputs, output, run_id, output.run.cost_usd, output.run.seconds, output.error)
    except Exception:  # noqa: BLE001 - audit storage must not crash a tool caller
        output.error = "call audit could not be written"
    return output


def _audit(tool: str, inputs: dict, output: object, run_id: str,
           cost: float, seconds: float, error: str | None) -> None:
    """Hash the actual public output, including dict-valued project summaries."""
    line = {"time": datetime.now(UTC).isoformat(), "run_id": run_id, "tool": tool,
            "input_sha256": hashlib.sha256(_json(inputs).encode("utf-8")).hexdigest(),
            "output_sha256": hashlib.sha256(_json(output).encode("utf-8")).hexdigest(),
            "cost_usd": cost, "seconds": seconds, "error": error}
    path = Path("logs/calls.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _audit_lock, path.open("a", encoding="utf-8") as stream:
        stream.write(_json(line) + "\n")


def resolve_doc(doc: str | Path) -> str:
    """Allow bare ids or resolved paths inside the configured and manifest roots."""
    if not isinstance(doc, (str, Path)) or not str(doc).strip():
        raise InputError("document is missing")
    path = Path(doc)
    roots = [Path(os.environ.get("INTERLOCK_DATA", "data")).resolve()]
    roots.extend(Path(p).resolve() for p in os.environ.get("INTERLOCK_ALLOWED_DIRS", "").split(os.pathsep) if p)
    if _folder.get() is not None:
        roots.append(_folder.get())
    if len(path.parts) == 1 and not path.suffix and str(path) not in (".", "..") and not path.drive:
        return str(path)
    # Resolve before checking containment, including symlinks and parent segments.
    resolved = (path if path.is_absolute() else (_folder.get() or Path.cwd()) / path).resolve()
    if not any(resolved.is_relative_to(root) for root in roots):
        raise InputError("document outside allowed folders")
    if path.suffix.lower() not in (".pdf", ".json"):
        raise InputError("document must be a PDF, page JSON, or bare id")
    return str(resolved)


def resolve_out_dir(out_dir: str | Path) -> Path:
    """Tools may write only under the runs folder or an allowed folder (MCP callers pick the path)."""
    roots = [Path(os.environ.get("INTERLOCK_RUNS", "runs")).resolve()]
    roots.extend(Path(p).resolve() for p in os.environ.get("INTERLOCK_ALLOWED_DIRS", "").split(os.pathsep) if p)
    resolved = Path(out_dir).resolve()
    if not any(resolved.is_relative_to(root) for root in roots):
        raise InputError("output folder must be inside the runs folder (INTERLOCK_RUNS) or INTERLOCK_ALLOWED_DIRS")
    return resolved


def _load(doc: str | Path) -> tuple[str, list[str]]:
    """Resolve documents once and reject malformed page caches before tool code."""
    resolved = resolve_doc(doc)
    try:
        pages = docs.load(resolved)
    except FileNotFoundError:
        raise InputError("document not found") from None
    if not isinstance(pages, list) or not pages or not all(isinstance(p, str) for p in pages):
        raise InputError("document must contain a nonempty list of page strings")
    return resolved, pages


def _cite(cite: Cite, value: str | None = None, unit: str | None = None) -> Cite:
    """Recheck evidence at the service boundary; never trust a supplied flag."""
    doc, pages = _load(cite.doc)
    check = evidence.check_cite(cite, pages, value, unit)
    if not check.ok:
        raise InputError(check.reason)
    return cite.model_copy(update={"doc": doc, "page": check.page, "verified": True})


def _price_cite(cite: Cite, value: float, currency: str) -> Cite:
    """Verify the page and printed price; engineering unit conversion cannot parse currencies."""
    checked = _cite(cite)
    matches = [q for q in units.parse(cite.quote) if q.extra.get("number", q.value) == value]
    if not matches:
        raise InputError("quote does not contain the value")
    if not any(q.unit is None or q.unit.upper() == currency.upper() for q in matches):
        raise InputError("price currency does not match the quote")
    return checked


def _requirements(items: list[Requirement]) -> list[Requirement]:
    """Check source quotes before passing requirements to another tool."""
    result = []
    for raw in items:
        item = Requirement.model_validate(raw)
        cite = Cite(doc=item.doc, page=item.page, quote=item.quote)
        checked = _cite(cite, item.value if item.kind == "numeric" else None, item.unit)
        if item.value_max is not None:
            _cite(cite, item.value_max, item.unit)
        result.append(item.model_copy(update={"doc": checked.doc, "page": checked.page, "verified": True}))
    return result


def _packages(items: list[PackageRecord]) -> list[PackageRecord]:
    """Recheck package evidence while leaving missing ratings for rule needs lists."""
    result = []
    for raw in items:
        item = PackageRecord.model_validate(raw).model_copy(deep=True)
        item.doc, pages = _load(item.doc)
        for name, value in item.values.items():
            if value is not None:
                if resolve_doc(value.cite.doc) != item.doc:
                    raise InputError("package value cites a different document")
                if PARAMS[item.type].get(name) == "bool":
                    if value.unit != "bool":
                        raise InputError("boolean rating needs unit bool")
                    checked = submittal._rating_value(name, submittal.Candidate(
                        page=value.cite.page, quote=value.cite.quote), "bool", item.doc, pages)
                    if checked.value != value.value:
                        raise InputError("boolean rating does not match the quote")
                    item.values[name] = checked
                    continue
                unit = value.unit if units.canonical_unit(value.unit) else None
                value.cite = _cite(value.cite, str(value.value), unit)
        result.append(item)
    return result


def _links(items: list[Link]) -> list[Link]:
    """Document links need evidence; caller links explicitly declare their source."""
    result = [Link.model_validate(item).model_copy(deep=True) for item in items]
    for item in result:
        if item.source == "document":
            if item.cite is None:
                raise InputError("document link needs a quote")
            item.cite = _cite(item.cite)
    return result


def extract(doc: str, first_page: int | None = None, last_page: int | None = None) -> ExtractResult:
    """Extract a bounded spec range with structured errors and call accounting."""
    empty = ExtractResult(doc=str(doc), first_page=1, last_page=1,
                          coverage=Coverage(units=0, accounted=0), run=RunInfo(tool="extract_requirements"))
    def action() -> ExtractResult:
        resolved, pages = _load(doc)
        first, last = first_page if first_page is not None else 1, last_page if last_page is not None else len(pages)
        if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(pages):
            raise InputError("page range is outside the document or reversed")
        return extraction.extract_requirements(resolved, first, last)
    return _call("extract_requirements", {"doc": doc, "first_page": first_page, "last_page": last_page}, empty, action)


def check_submittal(requirements: list[Requirement], doc: str, package: str, package_type: str) -> SubmittalResult:
    """Check supplier evidence against verified requirements."""
    inputs = {"requirements": requirements, "doc": doc, "package": package, "package_type": package_type}
    def action() -> SubmittalResult:
        resolved, _ = _load(doc)
        return submittal.check_submittal(_requirements(requirements), resolved, package, package_type)
    return _call("check_submittal", inputs, SubmittalResult(doc=str(doc), run=RunInfo(tool="check_submittal")), action)


def build_package_result(doc: str, package: str, package_type: str, supplier_doc: bool = True,
                         first_page: int | None = None, last_page: int | None = None) -> SubmittalResult:
    """Expose the tuple builder in an existing schema envelope for MCP and reports."""
    inputs = {"doc": doc, "package": package, "package_type": package_type, "supplier_doc": supplier_doc,
              "first_page": first_page, "last_page": last_page}
    def action() -> SubmittalResult:
        resolved, pages = _load(doc)
        if not package.strip() or package_type not in PARAMS:
            raise InputError("package name or type is missing or unknown")
        section = None
        if first_page is not None or last_page is not None:
            first, last = first_page or 1, last_page or len(pages)
            if type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(pages):
                raise InputError("page range is outside the document or reversed")
            section = (first, last)
        model = LLM()
        record, notes = submittal.build_package(resolved, package, package_type, llm=model,
                                                supplier_doc=supplier_doc, section=section)
        return SubmittalResult(doc=resolved, package=record, needs_human=notes, run=model.run_info("build_package"))
    return _call("build_package", inputs, SubmittalResult(doc=str(doc), run=RunInfo(tool="build_package")), action)


def build_package(doc: str, package: str, package_type: str, supplier_doc: bool = True) -> tuple[PackageRecord, list[str]]:
    """Return the requested tuple; fatal errors are notes because the contract is frozen."""
    result = build_package_result(doc, package, package_type, supplier_doc)
    record = result.package or PackageRecord(package=package, type=package_type if package_type in PARAMS else "other",
                                              doc=str(doc), supplier_doc=supplier_doc)
    return record, [*result.needs_human, *([result.error] if result.error and result.error not in result.needs_human else [])]


def check_interfaces(packages: list[PackageRecord], links: list[Link], utility: PackageRecord | None = None,
                     series_forbidden: bool = False, iec: bool = False, project: str = "") -> InterfaceRun:
    """Screen cited connected packages and draft a study request when investigation is needed."""
    inputs = {"packages": packages, "links": links, "utility": utility, "series_forbidden": series_forbidden, "iec": iec, "project": project}
    def action() -> InterfaceRun:
        results = interfaces.check_interfaces(_packages(packages), _links(links),
                                             _packages([utility])[0] if utility else None, series_forbidden, iec)
        output = InterfaceRun(results=results, run=RunInfo(tool="check_interfaces"))
        if any(item.state == "INVESTIGATE" for item in results):
            from interlock.export import study_update_request
            output.study_update_request = study_update_request(results, project)
        return output
    return _call("check_interfaces", inputs, InterfaceRun(run=RunInfo(tool="check_interfaces")), action)


def _key(result: InterfaceResult) -> str:
    """Use the shared change-rule key format."""
    return f"{result.rule}:{result.from_package}->{result.to_package}"


def _change_report(results: list[ChangeResult]) -> ChangeResult | None:
    """Combine multiple revisions into the single changes envelope expected by Excel."""
    if not results:
        return None
    return ChangeResult(
        same_document=all(r.same_document for r in results), addendum_like=any(r.addendum_like for r in results),
        changes=[c for r in results for c in r.changes], repointed=[p for r in results for p in r.repointed],
        rerun=[i for r in results for i in r.rerun], untouched=[k for r in results for k in r.untouched],
        study_update_request=next((r.study_update_request for r in reversed(results)
                                   if r.study_update_request is not None), None),
        counts=dict(sum((Counter(r.counts) for r in results), Counter())),
        needs_human=[n for r in results for n in r.needs_human],
        run=RunInfo(tool="check_changes", seconds=sum(r.run.seconds for r in results),
                    cost_usd=sum(r.run.cost_usd for r in results), cost_known=all(r.run.cost_known for r in results)))


def _previous_settings(previous: list[InterfaceResult]) -> tuple[bool, bool, PackageRecord | None]:
    """The fault-duty settings an earlier screening used, read from its own inputs and assumptions:
    series_rated read or asked for, the IEC tolerance named, a utility fault level quoted."""
    faults = [r for r in (InterfaceResult.model_validate(item) for item in previous) if r.rule == "fault_duty"]
    series = any(i.name == "series_rated" for r in faults for i in r.inputs) or any(
        "series_rated" in r.needs for r in faults)
    iec = any("IEC 60076-1" in text for r in faults for text in r.assumptions)
    mva = next((i for r in faults for i in r.inputs if i.name == "fault_mva"), None)
    utility = None if mva is None else PackageRecord(
        package=mva.package, type="utility", doc=mva.cite.doc,
        values={"fault_mva": PackageValue(value=mva.value, unit=mva.unit, cite=mva.cite)})
    return series, iec, utility


def check_changes(old_doc: str, new_doc: str, findings: list[dict] | None = None,
                  old_packages: list[PackageRecord] | None = None, new_packages: list[PackageRecord] | None = None,
                  links: list[Link] | None = None, previous: list[InterfaceResult] | None = None,
                  series_forbidden: bool | None = None, iec: bool | None = None,
                  utility: PackageRecord | None = None, project: str = "") -> ChangeResult:
    """Diff the text unless it is an instruction addendum or unrelated; re-screen touched rules.

    The text diff and the interface re-run are independent: package snapshots carry their own
    verified quotes, so a substitution on another manufacturer's data sheet is still screened.
    A setting left out (None) is the one the previous results show, so a re-run matches the screening
    it replaces; a utility is re-verified from its quoted fault level. An explicit value wins."""
    inputs = {"old_doc": old_doc, "new_doc": new_doc, "findings": findings, "old_packages": old_packages,
                  "new_packages": new_packages, "links": links, "previous": previous,
                  "series_forbidden": series_forbidden, "iec": iec, "utility": utility, "project": project}
    empty = ChangeResult(same_document=False, run=RunInfo(tool="check_changes"))
    def action() -> ChangeResult:
        _, old = _load(old_doc)
        _, new = _load(new_doc)
        output = empty.model_copy(deep=True)
        if (old_packages is None) != (new_packages is None):
            raise InputError("both old and new package snapshots are required")
        if changes.addendum_like(new):
            output.addendum_like = True
            output.needs_human.append("addendum written as instructions: apply it by hand (Round 1 limit)")
        elif docs.empty_pages(old) or docs.empty_pages(new):
            output.needs_human.append("page has no text layer; confirm document changes by hand")
        else:
            output.same_document = changes.same_document(old, new)
            if not output.same_document:
                output.needs_human.append("not versions of the same document")
            else:
                items = findings or []
                output.changes = changes.link_findings(changes.diff_versions(old, new), items)
                output.repointed = changes.repoint(items, old, new)
        if old_packages and new_packages:
            before = {p.package: p for p in _packages(old_packages)}
            after = _packages(new_packages)
            changed = {p.package: changes.changed_values(before[p.package], p) if p.package in before else set(p.values)
                       for p in after}
            changed.update({name: set(p.values) for name, p in before.items() if name not in {p.package for p in after}})
            keys = [(r.rule, r.from_package, r.to_package) for r in previous or []]
            rerun, output.untouched = changes.affected_rules(changed, interfaces.RULE_INPUTS, keys)
            was_series, was_iec, was_utility = _previous_settings(previous or [])
            source = utility if utility is not None else was_utility
            candidates = interfaces.check_interfaces(
                after, _links(links or []), _packages([source])[0] if source else None,
                was_series if series_forbidden is None else series_forbidden, was_iec if iec is None else iec)
            known = {name for _, frm, to in keys for name in (frm, to)}
            output.rerun = [r for r in candidates if _key(r) in rerun or
                            any(changed.get(name) and name not in known for name in (r.from_package, r.to_package))]
            for change in output.changes:
                if change.class_ != "layout":
                    change.affected_interfaces = [_key(r) for r in output.rerun]
        if any(item.state == "INVESTIGATE" for item in output.rerun):
            from interlock.export import study_update_request
            output.study_update_request = study_update_request(output.rerun, project)
        output.counts = dict(Counter(c.class_ for c in output.changes) + Counter(r.status for r in output.repointed))
        return output
    return _call("check_changes", inputs, empty, action)


def level_bids(requirements: list[Requirement], bids: list[Bid], findings_by_bidder: dict[str, list[Finding]]) -> LevelResult:
    """Level verified bid prices and findings, preserving a human award handoff."""
    inputs = {"requirements": requirements, "bids": bids, "findings_by_bidder": findings_by_bidder}
    def action() -> LevelResult:
        checked = [Bid.model_validate(bid).model_copy(deep=True) for bid in bids]
        for bid in checked:
            bid.doc, _ = _load(bid.doc)
            if bid.price:
                try:
                    if resolve_doc(bid.price.cite.doc) != bid.doc:
                        raise InputError("price cites a different bid document")
                    bid.price.cite = _price_cite(bid.price.cite, bid.price.value, bid.price.unit)
                except InputError:
                    # Never trust the supplied flag; leveling lists "price cite is not verified" and blocks the award.
                    bid.price.cite = bid.price.cite.model_copy(update={"verified": False})
            bid.qualifications = [_cite(cite) for cite in bid.qualifications]
        found = {}
        for bidder, items in findings_by_bidder.items():
            found[bidder] = []
            for raw in items:
                item = Finding.model_validate(raw).model_copy(deep=True)
                item.doc, _ = _load(item.doc)
                if item.evidence:
                    item.evidence = item.evidence.model_copy(update=_cite(
                        item.evidence, item.evidence.value, item.evidence.unit).model_dump())
                found[bidder].append(item)
        rows, award = leveling.level_bids(_requirements(requirements), checked, found)
        return LevelResult(rows=rows, award=award, run=RunInfo(tool="level_bids"))
    return _call("level_bids", inputs, LevelResult(run=RunInfo(tool="level_bids")), action)


def date_consequence(items: list[DateItem], today: date | None = None) -> DateRun:
    """Calculate calendar ranges, returning invalid ranges as structured errors."""
    def action() -> DateRun:
        checked = [DateItem.model_validate(item).model_copy(deep=True) for item in items]
        for item in checked:
            if item.cite:
                item.cite = _cite(item.cite)
        try:
            results = dates.date_consequence(checked, today or date.today())
        except ValueError:
            raise InputError("invalid lead-time range or order-by date") from None
        return DateRun(results=results, run=RunInfo(tool="date_consequence"))
    return _call("date_consequence", {"items": items, "today": today}, DateRun(run=RunInfo(tool="date_consequence")), action)


def _post_steps(dest: Path, manifest: Path | None, config: dict, summary: dict) -> None:
    """Persist independent run proof; unavailable scoring never stops a project."""
    def save(name: str, report: dict) -> None:
        """Create a report while retaining proof saved by earlier runs."""
        text = _json(report)
        number = 1
        while True:
            path = dest / (f"{name}.json" if number == 1 else f"{name}_{number}.json")
            try:
                with path.open("x", encoding="utf-8") as stream:
                    stream.write(text)
                summary["paths"].append(str(path))
                return
            except FileExistsError:
                number += 1

    step = {"step": "reverify", "tool": "reverify", "error": None}
    try:
        save("reverify", reverify(dest, files=[Path(p) for p in summary["paths"]]))
    except Exception as exc:  # noqa: BLE001 - post-step errors must not escape to callers
        step["error"] = f"quote reverification could not finish ({type(exc).__name__})"
    summary["steps"].append(step)

    step = {"step": "scorecard", "tool": "scorecard"}
    try:
        if "gold" not in config:
            step["skipped"] = "no labelled set for this project"
        elif not isinstance(config["gold"], str) or not config["gold"].strip():
            step["skipped"] = "labelled folder is missing"
        else:
            gold = (manifest.parent / config["gold"]).resolve()
            if not gold.is_dir():
                step["skipped"] = f"labelled folder not found: {gold.name}"
            else:
                # ponytail: repository-only grader; package it if installed runs need scoring.
                # The CLI, the UI server and the Docker image all run from a checkout whose root is
                # not on sys.path, so the checkout's eval/ is made importable when it is there.
                import sys
                root = Path(__file__).resolve().parents[2]
                if (root / "eval" / "scorecard.py").is_file() and str(root) not in sys.path:
                    sys.path.append(str(root))
                from eval.scorecard import score_set

                report = score_set(gold, dest, summary.get("revisions"))
                if any(issue.startswith("gold labels could not be read") for issue in report["issues"]):
                    step["skipped"] = "labelled set could not be read"
                else:
                    save("scorecard", report)
                    step["error"] = None
    except ImportError:
        step["skipped"] = "scorecard is unavailable outside the repository"
    except Exception as exc:  # noqa: BLE001 - labels or storage errors only skip scoring
        step["skipped"] = f"scorecard could not be written ({type(exc).__name__})"
    summary["steps"].append(step)


def _manifest_fields(config: dict) -> None:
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
    names = set()
    for index, entry in enumerate(config.get("packages", [])):
        where = f"package '{entry['name']}'" if isinstance(entry, dict) and "name" in entry else f"package {index + 1}"
        fields(entry, where, {"name": str, "type": str, "spec_section": str}, {"submittal": str})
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


def _project_reason(exc: Exception) -> str:
    """Expose input field problems while keeping unexpected implementation details private."""
    if isinstance(exc, InputError):
        return _plain(str(exc))
    if isinstance(exc, KeyError):
        return _plain(f"manifest is missing '{exc.args[0]}'")
    if isinstance(exc, ValidationError):
        error = exc.errors(include_url=False, include_input=False)[0]
        field = ".".join(str(part) for part in error["loc"]) or "value"
        return _plain(f"manifest field '{field}': {error['msg']}")
    return "project could not finish; check the manifest and document files"


def run_project(manifest_path: str | Path, out_dir: str | Path) -> dict:
    """Save each project step, a workbook and an audited summary without raising."""
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context

    started = time.perf_counter()
    summary = {"paths": [], "steps": [], "counts": {}, "cost_usd": 0.0, "cost_known": True, "seconds": 0.0, "error": None}
    token = None
    dest = None
    manifest = None
    config = {}
    extracted = interface_run = combined = level = None
    checked = []
    outputs: list[BaseModel] = []

    def skip(step: str, tool: str, reason: str) -> None:
        """Name a missing prerequisite without stopping independent work."""
        summary["steps"].append({"step": step, "tool": tool, "skipped": reason})

    def attempt[T: BaseModel](empty: T, action: Callable[[], T]) -> T:
        """Contain preparation errors just like public tool errors."""
        try:
            return action()
        except Exception as exc:  # noqa: BLE001 - one malformed step must not stop the project
            empty.error = _project_reason(exc)
            return empty

    try:
        dest = resolve_out_dir(out_dir)
        dest.mkdir(parents=True, exist_ok=True)
        manifest = Path(manifest_path).resolve()
        try:
            config = json.loads(manifest.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise InputError("manifest file was not found") from None
        except (UnicodeError, json.JSONDecodeError):
            raise InputError("manifest is not UTF-8 JSON") from None
        if not isinstance(config, dict):
            config = {}
            raise InputError("manifest must be an object")
        _manifest_fields(config)
        summary["project"] = str(config.get("project", ""))[:200]
        # The revisions in manifest order, so a reader can title each changes_<i> file.
        summary["revisions"] = [{"old": Path(str(c.get("old", ""))).name, "new": Path(str(c.get("new", ""))).name,
                                 "package": c.get("package")} for c in config.get("changes", [])]
        token = _folder.set(manifest.parent)

        def save(name: str, result: BaseModel) -> BaseModel:
            path, n = dest / f"{name}.json", 1
            while str(path) in summary["paths"]:  # same document checked twice (e.g. as submittal and bid)
                n += 1
                path = dest / f"{name}_{n}.json"
            path.write_text(_json(result), encoding="utf-8")
            summary["paths"].append(str(path))
            outputs.append(result)
            if result.error:
                summary["steps"].append({"step": path.stem, "tool": result.run.tool, "error": result.error})
            return result

        spec = config["spec"]
        extracted = save("extract", extract(spec["doc"], spec.get("first_page"), spec.get("last_page")))
        if extracted.error:
            raise InputError(extracted.error)
        definitions = {p["name"]: p for p in config.get("packages", [])}
        if len(definitions) != len(config.get("packages", [])):
            raise InputError("duplicate package names")
        requirements = {name: [r for r in extracted.requirements if docs.norm(p["spec_section"]) and
                              docs.norm(p["spec_section"]) in docs.norm(r.package)] for name, p in definitions.items()}
        bidding = config.get("bids") or {}
        bid_name = bidding.get("package")
        bid_entries = bidding.get("bids", [])
        try:
            workers = max(1, int(os.environ.get("INTERLOCK_PROJECT_CONCURRENCY", "3")))
        except ValueError:
            workers = 3
        # ContextVars do not propagate to threads; each check needs the manifest's document root.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            def submit(name: str, doc: str):
                return pool.submit(copy_context().run, check_submittal, requirements[name], doc, name, definitions[name]["type"])

            pending = {name: submit(name, entry["submittal"]) for name, entry in definitions.items()
                       if entry.get("submittal") and requirements[name]}
            bid_pending = [submit(bid_name, entry["doc"]) for entry in bid_entries] if requirements.get(bid_name) else []
            results = {name: future.result() for name, future in pending.items()}
            bid_results = [future.result() for future in bid_pending]
        packages = []
        missing = []
        for name, entry in definitions.items():
            record = None
            if not entry.get("submittal"):  # a submittal's own ratings replace the spec's, so read the spec only here
                baseline = save(f"package_{name}", build_package_result(
                    spec["doc"], name, entry["type"], False, spec.get("first_page"), spec.get("last_page")))
                record = baseline.package if not baseline.error else None
            else:
                step = f"submittal_{Path(entry['submittal']).stem}"
                if name in results:
                    result = save(step, results[name])
                    checked.append(result)
                    record = result.package if not result.error else None
                else:
                    skip(step, "check_submittal", f"no requirements for package {name}")
                    record = None
            if record is None:
                missing.append(name)
                skip(f"package_{name}", "check_interfaces", f"package record is missing for {name}; interface inputs unavailable")
            else:
                packages.append(record)
        links = [Link(from_package=p["from"], to_package=p["to"], source="caller") for p in config.get("links", [])]
        def screen_records(records: list[PackageRecord]) -> list[PackageRecord]:
            """Keep declared pairs indeterminate when their supplier ratings are unavailable."""
            by_name = {p.package: p for p in records}
            return [by_name.get(name) or PackageRecord(package=name, type=entry["type"], doc=extracted.doc, values={})
                    for name, entry in definitions.items()]

        def same_doc(left: str, right: str) -> bool:
            """Leave rejected document paths for the public tool's structured error."""
            try:
                return resolve_doc(left) == resolve_doc(right)
            except InputError:
                return False

        interface_run = save("interfaces", check_interfaces(screen_records(packages), links, series_forbidden=config.get("series_forbidden", False),
                                                           iec=config.get("iec", False), project=config.get("project", "")))
        revisions = []
        previous = interface_run.results
        for index, entry in enumerate(config.get("changes", [])):
            after = None
            if entry.get("package"):
                name = entry["package"]
                if not requirements.get(name):
                    skip(f"submittal_{Path(entry['new']).stem}", "check_submittal", f"no requirements for package {name}")
                    skip(f"changes_{index}", "check_changes", f"no requirements for package {name}")
                    continue
                # A substitution gets its own full spec check (it may pass alone and still break an
                # interface), and its cited ratings replace the package's for the interface re-run.
                built = save(f"submittal_{Path(entry['new']).stem}",
                             check_submittal(requirements[name], entry["new"], name, definitions[name]["type"]))
                checked.append(built)
                if built.error or built.package is None:
                    skip(f"changes_{index}", "check_changes", f"new package record is missing for {name}")
                    continue
                after = [p for p in packages if p.package != name] + [built.package]
                # Keep snapshot order stable for downstream rule ordering.
                after.sort(key=lambda p: list(definitions).index(p.package))
            findings = [{"id": f.requirement_id, "page": f.evidence.page, "quote": f.evidence.quote}
                        for result in checked if not result.error and same_doc(result.doc, entry["old"])
                        for f in result.findings if f.evidence]
            if same_doc(entry["old"], spec["doc"]):
                # A spec reissue: re-point every extracted requirement, so stale ones are named.
                findings = [{"id": r.id, "page": r.page, "quote": r.quote} for r in extracted.requirements]
            revision = save(f"changes_{index}", check_changes(entry["old"], entry["new"], findings,
                            screen_records(packages) if after else None, screen_records(after) if after else None, links, previous,
                            config.get("series_forbidden", False), config.get("iec", False), project=config.get("project", "")))
            revisions.append(revision)
            if after and not revision.error:  # the substitution's ratings stand even when its text is a new document
                packages = after
                previous = [r for r in previous if _key(r) in revision.untouched] + revision.rerun
        combined = _change_report(revisions)
        if combined is not None:  # one file for the scorecard; not added to outputs, so cost is not counted twice
            (dest / "changes.json").write_text(_json(combined), encoding="utf-8")
            summary["paths"].append(str(dest / "changes.json"))
        level = None
        if bidding and not requirements.get(bid_name):
            skip("level", "level_bids", f"no requirements for package {bid_name}")
        elif bidding:
            name = bid_name
            bids, found = [], {}
            bid_error = False
            for entry, result in zip(bid_entries, bid_results):
                save(f"submittal_{Path(entry['doc']).stem}", result)
                if result.error:
                    bid_error = True
                found[entry["bidder"]] = result.findings
            if bid_error:
                skip("level", "level_bids", "bid check output is missing; confirm every bid before leveling")
            else:
                def build_level() -> LevelResult:
                    for entry, result in zip(bid_entries, bid_results):
                        price = None
                        if entry.get("price") is not None:
                            cite = Cite(doc=entry["doc"], page=entry["price_page"], quote=entry["price_quote"])
                            try:  # verified here so bids.json carries checked prices; level_bids checks again
                                cite = _price_cite(cite, entry["price"], entry["currency"])
                            except InputError:
                                pass  # stays unverified: level_bids then lists the bid's price as not verified
                            price = PackageValue(value=entry["price"], unit=entry["currency"], cite=cite)
                        bids.append(Bid(bidder=entry["bidder"], doc=result.doc, price=price))
                    # The bids as levelled, for people and the UI (prices are otherwise only in reason text).
                    (dest / "bids.json").write_text(_json(bids), encoding="utf-8")
                    summary["paths"].append(str(dest / "bids.json"))
                    return level_bids(requirements[name], bids, found)
                level = save("level", attempt(LevelResult(run=RunInfo(tool="level_bids")), build_level))
        if config.get("dates"):
            save("dates", attempt(DateRun(run=RunInfo(tool="date_consequence")),
                                  lambda: date_consequence([DateItem.model_validate(p) for p in config["dates"]])))
    except Exception as exc:  # noqa: BLE001 - manifest errors use the summary error field
        summary["error"] = _project_reason(exc)
    finally:
        if dest is not None:
            try:
                from interlock.export import to_xlsx
                workbook = to_xlsx(dest / "interlock_report.xlsx", extract=extracted, submittals=checked,
                                   interfaces=interface_run, changes=combined, level=level)
                summary["paths"].append(str(workbook))
            except Exception:  # noqa: BLE001 - report storage must not crash a tool caller
                summary["steps"].append({"step": "interlock_report", "tool": "to_xlsx", "error": "workbook could not be written"})
            _post_steps(dest, manifest, config, summary)
        if token is not None:
            _folder.reset(token)
    summary["counts"] = dict(Counter(type(p).__name__ for p in outputs))
    summary["cost_usd"] = sum(p.run.cost_usd for p in outputs)
    summary["cost_known"] = all(p.run.cost_known for p in outputs)
    summary["seconds"] = time.perf_counter() - started
    try:
        dest = resolve_out_dir(out_dir)
    except InputError as exc:  # never write anything outside the allowed folders
        summary["error"] = summary["error"] or str(exc)
        return summary
    try:
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / "summary.json"
        summary["paths"].append(str(path))
        _audit("run_project", {"manifest_path": manifest_path, "out_dir": out_dir}, summary,
               uuid4().hex, summary["cost_usd"], summary["seconds"], summary["error"])
        path.write_text(_json(summary), encoding="utf-8")
    except Exception:  # noqa: BLE001 - report storage must not crash a tool caller
        summary["error"] = "project summary could not be written"
    return summary
