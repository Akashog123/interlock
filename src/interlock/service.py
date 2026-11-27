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

build_package_result exposes cited package ratings in the SubmittalResult envelope.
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
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, NotRequired, TypedDict
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from interlock import (
    changes,
    dates,
    docs,
    evidence,
    interfaces,
    leveling,
    review,
    submittal,
    trace,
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
    Evidence,
    ExtractResult,
    Finding,
    InterfaceResult,
    InterfaceRun,
    LeadTime,
    LevelResult,
    Link,
    PackageRecord,
    PackageValue,
    Requirement,
    RunInfo,
    SubmittalResult,
)
from interlock.submittal import _plain

_folder: ContextVar[Path | None] = ContextVar("manifest_folder", default=None)
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")  # package names become parts of output file names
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


def _call[T: ToolResult](tool: str, inputs: dict, output: T, action: Callable[[], T]) -> T:
    """Contain tool exceptions and write one metadata-only audit line per call."""
    started = time.perf_counter()
    run_id = uuid4().hex
    parent = trace.call.get()  # a tool called by run_project's step, or by another tool
    token = trace.call.set(run_id)
    try:
        output = action()
    except Exception as exc:  # noqa: BLE001 - the public contract contains every tool exception
        output.error = str(exc) if isinstance(exc, InputError) else f"tool error ({type(exc).__name__})"
        if hasattr(output, "needs_human"):
            output.needs_human.append(output.error)
    finally:
        trace.call.reset(token)
    output.error = _plain(output.error) if output.error else None
    output.run.tool, output.run.log_id = tool, run_id
    output.run.seconds = time.perf_counter() - started
    try:
        _audit(tool, inputs, output, run_id, output.run.cost_usd, output.run.seconds, output.error, parent)
    except Exception:  # noqa: BLE001 - audit storage must not crash a tool caller
        output.error = "call audit could not be written"
    return output


def _audit(tool: str, inputs: dict, output: object, run_id: str,
           cost: float, seconds: float, error: str | None, parent: str | None = None) -> None:
    """Hash the actual public output, including dict-valued project summaries. Model calls made
    during this tool call carry its run_id as their call_id (logs/llm.jsonl and the run trace)."""
    line = {"time": datetime.now(UTC).isoformat(), "run_id": run_id, "parent_id": parent, "tool": tool,
            "input_sha256": hashlib.sha256(_json(inputs).encode("utf-8")).hexdigest(),
            "output_sha256": hashlib.sha256(_json(output).encode("utf-8")).hexdigest(),
            "cost_usd": cost, "seconds": seconds, "error": error}
    path = Path("logs/calls.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _audit_lock, path.open("a", encoding="utf-8") as stream:
        stream.write(_json(line) + "\n")
    trace.write(_json({"kind": "tool", **line}))


def _doc_roots() -> list[Path]:
    """The folders documents may be read from: the data folder, INTERLOCK_ALLOWED_DIRS, the manifest's."""
    roots = [Path(os.environ.get("INTERLOCK_DATA", "data")).resolve()]
    roots.extend(Path(p).resolve() for p in os.environ.get("INTERLOCK_ALLOWED_DIRS", "").split(os.pathsep) if p)
    folder = _folder.get()
    if folder is not None:
        roots.append(folder)
    return roots


def resolve_doc(doc: str | Path) -> str:
    """Allow bare ids or resolved paths inside the configured and manifest roots."""
    if not isinstance(doc, (str, Path)) or not str(doc).strip():
        raise InputError("document is missing")
    if docs.foreign_absolute(doc):
        raise InputError("document outside allowed folders")
    path = docs.doc_path(doc)
    roots = _doc_roots()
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


_TIME_UNIT = {"weeks": r"weeks?|wks?\.?", "days": r"(?:calendar\s+)?days?"}
_OTHER_TIME = r"(?:months?|mos?\.?|years?|yrs?\.?|hours?|hrs?\.?|(?:working|business)\s+days?)"
_SPAN = r"(?<![\d.])(\d+(?:\.\d+)?)(?:\s*(?:-|to|through)\s*(\d+(?:\.\d+)?))?\s*"


def _number_cite(cite: Cite, numbers: list[float], unit: str = "weeks") -> Cite:
    """Verify a cited lead time ("weeks") or review period ("days"): on its page, and printing every
    number it supports with that time unit attached ("30 to 38 weeks", "21 calendar days"). A number
    that is not a time (600 A), or a time in other units (12 months, 10 working days), does not verify:
    converting it would be our guess, so the value then counts as typed by the caller."""
    checked = _cite(cite)
    quote = docs.norm(cite.quote)
    tied = set()
    for match in re.finditer(_SPAN + rf"(?:{_TIME_UNIT[unit]})\b", quote):
        tied |= {float(n) for n in match.groups() if n is not None}
    if all(float(number) in tied for number in numbers):
        return checked
    other = re.search(_SPAN + rf"({_OTHER_TIME})\b", quote)
    if other and any(float(n) == float(number) for n in other.groups()[:2] if n for number in numbers):
        raise InputError(f"quote gives this time in {other[3]}, not {unit}; enter it in {unit} by hand")
    raise InputError(f"quote does not print the value in {unit}")


def _quoted(entry: dict[str, Any], prefix: str, default_doc: str | None, numbers: list[float]) -> Cite | None:
    """A verified cite from manifest keys <prefix>_doc, _page and _quote, or None so the value counts
    as typed by the caller. The document defaults to the package's latest submittal."""
    doc = entry.get(f"{prefix}_doc") or default_doc
    if doc is None or f"{prefix}_page" not in entry or f"{prefix}_quote" not in entry:
        return None
    try:
        return _number_cite(Cite(doc=doc, page=entry[f"{prefix}_page"], quote=entry[f"{prefix}_quote"]), numbers,
                            "days" if prefix == "review" else "weeks")
    except InputError:
        return None


def _manifest_lead_time(entry: dict[str, Any], doc: str) -> LeadTime | None:
    """A bid's lead time from manifest keys; a quote that does not check out stays visible as unverified,
    so leveling blocks the bid instead of trusting it."""
    if entry.get("lead_time_weeks_min") is None:
        return None
    low, high = entry["lead_time_weeks_min"], entry["lead_time_weeks_max"]
    cite = Cite(doc=doc, page=entry["lead_time_page"], quote=entry["lead_time_quote"])
    try:
        cite = _number_cite(cite, [low, high])
    except InputError:
        cite = cite.model_copy(update={"verified": False})
    return LeadTime(weeks_min=low, weeks_max=high, basis=entry.get("lead_time_basis", "unknown"), cite=cite)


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
    """Expose package ratings in the shared schema envelope for MCP and reports."""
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


def change_findings(value: Any) -> list[Finding]:
    """Parse findings, retaining compact quote references from the original MCP client.

    Compact references carry no verdict; the placeholder metadata is never used or emitted.
    Only their id, page and quote feed the deterministic change/repoint functions.
    """
    result = []
    for item in value or []:
        if isinstance(item, dict) and "id" in item:
            item = Finding(requirement_id=item["id"], doc="", verdict="needs_human",
                           confidence=0.0, reason="quote reference only; no verdict assessed", decided_by="none",
                           evidence=Evidence(doc="", page=item["page"], quote=item["quote"]))
        result.append(Finding.model_validate(item))
    return result


def check_changes(old_doc: str, new_doc: str, findings: list[Finding] | None = None,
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
                items = [{"id": f.requirement_id, "page": f.evidence.page, "quote": f.evidence.quote}
                         for f in change_findings(findings) if f.evidence]
                output.changes = changes.link_findings(changes.diff_versions(old, new), items)
                output.repointed = changes.repoint(items, old, new)
        if old_packages and new_packages:
            before = {p.package: p for p in _packages(old_packages)}
            after = _packages(new_packages)
            changed = {p.package: changes.changed_values(before[p.package], p) if p.package in before else set(p.values)
                       for p in after}
            changed.update({name: set(p.values) for name, p in before.items() if name not in {p.package for p in after}})
            keys: list[tuple[str, str, str]] = [(r.rule, r.from_package, r.to_package) for r in previous or []]
            sources = {_key(r): {i.package for i in r.inputs} for r in previous or []}
            rerun, output.untouched = changes.affected_rules(changed, interfaces.RULE_INPUTS, keys, sources)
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


def level_bids(requirements: list[Requirement], bids: list[Bid], findings_by_bidder: dict[str, list[Finding]],
               required_on_site: date | None = None, review_days: int = 0, today: date | None = None,
               spec_gaps: list[str] | None = None, trusted: bool = False) -> LevelResult:
    """Level verified bid prices, findings and, with a required-on-site date, delivery. Findings from
    a caller (MCP) are decided again in code from their evidence, and anything code cannot confirm from
    that evidence goes to a person. `trusted` is only for findings this process just produced with
    check_submittal (run_project): re-deciding them from one cited value would drop the other
    candidates the check already weighed. `spec_gaps` (extract_requirements' needs_human lines)
    blocks an automatic award until a person has checked them."""
    inputs = {"requirements": requirements, "bids": bids, "findings_by_bidder": findings_by_bidder,
              "required_on_site": required_on_site, "review_days": review_days, "today": today,
              "spec_gaps": spec_gaps}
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
            if bid.lead_time and bid.lead_time.cite:
                lead, lead_cite = bid.lead_time, bid.lead_time.cite
                try:
                    if resolve_doc(lead_cite.doc) != bid.doc:
                        raise InputError("lead time cites a different bid document")
                    lead.cite = _number_cite(lead_cite, [lead.weeks_min, lead.weeks_max])
                except InputError:
                    # As for prices: leveling then lists "lead time cite is not verified" and blocks the bid.
                    lead.cite = lead_cite.model_copy(update={"verified": False})
        found: dict[str, list[Finding]] = {}
        by_id = {req.id: req for req in _requirements(requirements)}
        for bidder, items in findings_by_bidder.items():
            found[bidder] = []
            for raw in items:
                item = Finding.model_validate(raw).model_copy(deep=True)
                item.doc, pages = _load(item.doc)
                if item.evidence:
                    item.evidence = item.evidence.model_copy(update=_cite(
                        item.evidence, item.evidence.value, item.evidence.unit).model_dump())
                if not trusted and item.requirement_id in by_id:
                    item = submittal.recheck(by_id[item.requirement_id], item, pages)
                found[bidder].append(item)
        rows, award, delivery = leveling.level_bids(_requirements(requirements), checked, found,
                                                    required_on_site, review_days, today, spec_gaps)
        return LevelResult(rows=rows, award=award, delivery=delivery, run=RunInfo(tool="level_bids"))
    return _call("level_bids", inputs, LevelResult(run=RunInfo(tool="level_bids")), action)


def date_consequence(items: list[DateItem], today: date | None = None) -> DateRun:
    """Calculate calendar ranges, returning invalid ranges as structured errors."""
    def action() -> DateRun:
        checked = [DateItem.model_validate(item).model_copy(deep=True) for item in items]
        for item in checked:
            if item.cite:
                item.cite = _number_cite(item.cite, [item.lead_time_weeks_min, item.lead_time_weeks_max])
            if item.review_cite:
                item.review_cite = _number_cite(item.review_cite, [item.review_days], "days")
        try:
            results = dates.date_consequence(checked, today or date.today())
        except ValueError:
            raise InputError("invalid lead-time range or order-by date") from None
        return DateRun(results=results, run=RunInfo(tool="date_consequence"))
    return _call("date_consequence", {"items": items, "today": today}, DateRun(run=RunInfo(tool="date_consequence")), action)


def _save_proof(dest: Path, summary: ProjectSummary, name: str, report: dict) -> None:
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


def _scorecard(dest: Path, manifest: Path | None, config: dict, summary: ProjectSummary) -> None:
    """Score labelled runs when repository evaluation code is available."""
    step: ProjectStep = {"step": "scorecard", "tool": "scorecard"}
    try:
        if "gold" not in config:
            step["skipped"] = "no labelled set for this project"
        elif not isinstance(config["gold"], str) or not config["gold"].strip():
            step["skipped"] = "labelled folder is missing"
        else:
            assert manifest is not None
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

                report = score_set(gold, dest, [dict(r) for r in summary["revisions"]] if "revisions" in summary else None)
                if any(issue.startswith("gold labels could not be read") for issue in report["issues"]):
                    step["skipped"] = "labelled set could not be read"
                else:
                    _save_proof(dest, summary, "scorecard", report)
                    step["error"] = None
    except ImportError:
        step["skipped"] = "scorecard is unavailable outside the repository"
    except Exception as exc:  # noqa: BLE001 - labels or storage errors only skip scoring
        step["skipped"] = f"scorecard could not be written ({type(exc).__name__})"
    summary["steps"].append(step)


def _post_steps(dest: Path, manifest: Path | None, config: dict, summary: ProjectSummary) -> None:
    """Reverify before scoring, preserving each independent step's error handling."""
    step: ProjectStep = {"step": "reverify", "tool": "reverify", "error": None}
    try:
        _save_proof(dest, summary, "reverify", reverify(dest, files=[Path(p) for p in summary["paths"]]))
    except Exception as exc:  # noqa: BLE001 - post-step errors must not escape to callers
        step["error"] = f"quote reverification could not finish ({type(exc).__name__})"
    summary["steps"].append(step)

    _scorecard(dest, manifest, config, summary)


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
    if "as_of" in config:
        try:
            date.fromisoformat(config["as_of"])
        except (TypeError, ValueError):
            raise InputError("manifest 'as_of' must be a date written YYYY-MM-DD") from None
    names = set()
    for index, entry in enumerate(config.get("packages", [])):
        where = f"package '{entry['name']}'" if isinstance(entry, dict) and "name" in entry else f"package {index + 1}"
        fields(entry, where, {"name": str, "type": str, "spec_section": str}, {"submittal": str})
        if not _NAME.fullmatch(entry["name"]) or entry["name"] in {".", ".."}:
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
    _manifest_fields(config)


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


class ProjectStep(TypedDict):
    step: str
    tool: str
    error: NotRequired[str | None]
    skipped: NotRequired[str]


class ProjectRevision(TypedDict):
    old: str
    new: str
    package: str | None


class ProjectResults(TypedDict):
    """What a caller with no file access needs: screens, compliance counts, open items, award, dates."""
    interfaces: list[dict[str, Any]]
    study_update_request: str | None
    compliance: list[dict[str, Any]]
    open_items: dict[str, Any]
    award: dict[str, Any] | None
    dates: list[dict[str, Any]]
    report: str | None


class ProjectSummary(TypedDict):
    paths: list[str]
    steps: list[ProjectStep]
    counts: dict[str, int]
    cost_usd: float
    cost_known: bool
    seconds: float
    error: str | None
    project: NotRequired[str]
    revisions: NotRequired[list[ProjectRevision]]
    results: NotRequired[ProjectResults]


type ToolResult = ExtractResult | SubmittalResult | InterfaceRun | ChangeResult | LevelResult | DateRun


def _attempt[T: ToolResult](empty: T, action: Callable[[], T]) -> T:
    """Contain preparation errors so independent project steps can continue."""
    try:
        return action()
    except Exception as exc:  # noqa: BLE001 - contain preparation errors at the project boundary
        empty.error = _project_reason(exc)
        return empty


class _Project:
    """State shared by the ordered project steps, including partial runs used by reports."""

    def __init__(self, summary: ProjectSummary) -> None:
        self.summary = summary
        self.config: dict[str, Any] = {}
        self.dest: Path | None = None
        self.manifest: Path | None = None
        self.extracted: ExtractResult | None = None
        self.interface_run: InterfaceRun | None = None
        self.screens: list[InterfaceResult] = []  # latest interface screens, after any revision re-runs
        self.combined: ChangeResult | None = None
        self.level: LevelResult | None = None
        self.checked: list[SubmittalResult] = []
        self.outputs: list[ToolResult] = []
        self.spec: dict[str, Any] = {}
        self.definitions: dict[str, dict[str, Any]] = {}
        self.requirements: dict[str, list[Requirement]] = {}
        self.bidding: dict[str, Any] = {}
        self.bid_name: str | None = None
        self.results: dict[str, SubmittalResult] = {}
        self.bid_entries: list[dict[str, Any]] = []
        self.bid_results: list[SubmittalResult] = []
        self.packages: list[PackageRecord] = []
        self.links: list[Link] = []
        self.today: date = date.today()  # the manifest's as_of replaces it, so a replay gives the same dates
        self.latest: dict[str, SubmittalResult] = {}  # each package's newest submittal check

    def save[T: ToolResult](self, name: str, result: T) -> T:
        """Save once per output name and count tool usage only once."""
        assert self.dest is not None
        path, n = self.dest / f"{name}.json", 1
        while str(path) in self.summary["paths"]:
            n += 1
            path = self.dest / f"{name}_{n}.json"
        if path.resolve().parent != self.dest.resolve():  # second line of defence after name validation
            raise InputError("output name is not allowed")
        path.write_text(_json(result), encoding="utf-8")
        self.summary["paths"].append(str(path))
        self.outputs.append(result)
        if result.error:
            self.summary["steps"].append({"step": path.stem, "tool": result.run.tool, "error": result.error})
        return result

    def skip(self, step: str, tool: str, reason: str) -> None:
        """Name a missing prerequisite without stopping independent work."""
        self.summary["steps"].append({"step": step, "tool": tool, "skipped": reason})

    def extract(self) -> None:
        """Extract the spec and select each package's requirements."""
        self.spec = self.config["spec"]
        self.extracted = self.save(
            "extract", extract(self.spec["doc"], self.spec.get("first_page"), self.spec.get("last_page"))
        )
        if self.extracted.error:
            raise InputError(self.extracted.error)
        self.definitions = {p["name"]: p for p in self.config.get("packages", [])}
        if len(self.definitions) != len(self.config.get("packages", [])):
            raise InputError("duplicate package names")
        self.requirements, unrouted = route_requirements(
            self.extracted.requirements, {name: p["spec_section"] for name, p in self.definitions.items()}
        )
        if unrouted:
            headings = sorted({r.package or "(no heading)" for r in unrouted})
            self.skip("routing", "run_project",
                      f"{len(unrouted)} requirements come before any package's spec section and were not checked "
                      f"({', '.join(r.id for r in unrouted[:20])}{' ...' if len(unrouted) > 20 else ''}); "
                      f"headings: {'; '.join(headings[:10])}")
        self.bidding = self.config.get("bids") or {}
        self.bid_name = self.bidding.get("package")
        self.bid_entries = self.bidding.get("bids", [])

    def checks(self) -> None:
        """Read supplier and bid documents concurrently with the manifest context."""
        try:
            workers = max(1, int(os.environ.get("INTERLOCK_PROJECT_CONCURRENCY", "3")))
        except ValueError:
            workers = 3
        with ThreadPoolExecutor(max_workers=workers) as pool:

            def submit(name: str | None, doc: str) -> Future[SubmittalResult]:
                assert name is not None
                return pool.submit(
                    copy_context().run,
                    check_submittal,
                    self.requirements[name],
                    doc,
                    name,
                    self.definitions[name]["type"],
                )

            pending = {
                name: submit(name, entry["submittal"])
                for name, entry in self.definitions.items()
                if entry.get("submittal") and self.requirements[name]
            }
            bid_pending = (
                [submit(self.bid_name, entry["doc"]) for entry in self.bid_entries]
                if self.requirements.get(self.bid_name or "")
                else []
            )
            self.results = {name: future.result() for name, future in pending.items()}
            self.bid_results = [future.result() for future in bid_pending]
        self.latest = dict(self.results)

    def packages_step(self) -> None:
        """Choose supplier ratings or the cited spec baseline for each package."""
        self.packages = []
        for name, entry in self.definitions.items():
            record = None
            if not entry.get("submittal"):
                baseline = self.save(
                    f"package_{name}",
                    build_package_result(
                        self.spec["doc"],
                        name,
                        entry["type"],
                        False,
                        self.spec.get("first_page"),
                        self.spec.get("last_page"),
                    ),
                )
                record = baseline.package if not baseline.error else None
            else:
                step = f"submittal_{Path(entry['submittal']).stem}"
                if name in self.results:
                    result = self.save(step, self.results[name])
                    self.checked.append(result)
                    record = result.package if not result.error else None
                else:
                    self.skip(step, "check_submittal", f"no requirements for package {name}")
                    record = None
            if record is None:
                self.skip(
                    f"package_{name}",
                    "check_interfaces",
                    f"package record is missing for {name}; interface inputs unavailable",
                )
            else:
                self.packages.append(record)

    def screen_records(self, records: list[PackageRecord]) -> list[PackageRecord]:
        """Keep declared pairs indeterminate when their supplier ratings are unavailable."""
        assert self.extracted is not None
        by_name = {p.package: p for p in records}
        return [
            by_name.get(name) or PackageRecord(package=name, type=entry["type"], doc=self.extracted.doc, values={})
            for name, entry in self.definitions.items()
        ]

    def same_doc(self, left: str, right: str) -> bool:
        """Leave rejected document paths for the public tool's structured error."""
        try:
            return resolve_doc(left) == resolve_doc(right)
        except InputError:
            return False

    def interfaces(self) -> None:
        """Screen declared connections, including placeholders for missing ratings."""
        self.links = [
            Link(from_package=p["from"], to_package=p["to"], source="caller") for p in self.config.get("links", [])
        ]
        self.interface_run = self.save(
            "interfaces",
            check_interfaces(
                self.screen_records(self.packages),
                self.links,
                series_forbidden=self.config.get("series_forbidden", False),
                iec=self.config.get("iec", False),
                project=self.config.get("project", ""),
            ),
        )
        self.screens = self.interface_run.results

    def current_screens(self, chained: list[InterfaceResult]) -> list[InterfaceResult]:
        """After a package revision, screen every connection again on the current packages (code only).

        A screen a revision left untouched keeps its old result object, which cites the replaced document.
        Screening again cites the current documents, and checks the "untouched" claim: a result that differs
        from the carried-forward chain means a changed input was missed, so it is reported, not hidden.
        """
        assert self.interface_run is not None
        current = self.save(
            "interfaces_current",
            check_interfaces(
                self.screen_records(self.packages),
                self.links,
                series_forbidden=self.config.get("series_forbidden", False),
                iec=self.config.get("iec", False),
                project=self.config.get("project", ""),
            ),
        )
        if current.error:
            return chained
        before = {_key(r): (r.state, r.result) for r in chained}
        moved = [_key(r) for r in current.results if before.get(_key(r), (r.state, r.result)) != (r.state, r.result)]
        if moved:
            self.summary["steps"].append({
                "step": "interfaces_current", "tool": "check_interfaces",
                "error": "a revision changed " + ", ".join(moved) + " although its inputs were judged unchanged; "
                         "review it (the current result is shown)"})
        return current.results

    def replacement(self, entry: dict[str, Any], index: int) -> list[PackageRecord] | None:
        """Check a substitution and retain snapshot order for downstream rules."""
        name = entry["package"]
        if not self.requirements.get(name):
            self.skip(f"submittal_{Path(entry['new']).stem}", "check_submittal", f"no requirements for package {name}")
            self.skip(f"changes_{index}", "check_changes", f"no requirements for package {name}")
            return None
        built = self.save(
            f"submittal_{Path(entry['new']).stem}",
            check_submittal(self.requirements[name], entry["new"], name, self.definitions[name]["type"]),
        )
        self.checked.append(built)
        if built.error or built.package is None:
            self.skip(f"changes_{index}", "check_changes", f"new package record is missing for {name}")
            return None
        self.latest[name] = built
        after =[p for p in self.packages if p.package != name] + [built.package]
        after.sort(key=lambda p: list(self.definitions).index(p.package))
        return after

    def revision_findings(self, old_doc: str) -> list[Finding]:
        """Repoint spec requirements or the findings supported by the old supplier document."""
        assert self.extracted is not None
        findings = [
            {"id": f.requirement_id, "page": f.evidence.page, "quote": f.evidence.quote}
            for result in self.checked
            if not result.error and self.same_doc(result.doc, old_doc)
            for f in result.findings
            if f.evidence
        ]
        if self.same_doc(old_doc, self.spec["doc"]):
            findings = [{"id": r.id, "page": r.page, "quote": r.quote} for r in self.extracted.requirements]
        return change_findings(findings)

    def changes(self) -> None:
        """Check revisions in order and retain each accepted package snapshot."""
        assert self.interface_run is not None and self.extracted is not None and (self.dest is not None)
        revisions = []
        previous = self.interface_run.results
        replaced = False
        for index, entry in enumerate(self.config.get("changes", [])):
            after = None
            if entry.get("package"):
                after = self.replacement(entry, index)
                if after is None:
                    continue
            findings = self.revision_findings(entry["old"])
            revision = self.save(
                f"changes_{index}",
                check_changes(
                    entry["old"],
                    entry["new"],
                    findings,
                    self.screen_records(self.packages) if after else None,
                    self.screen_records(after) if after else None,
                    self.links,
                    previous,
                    self.config.get("series_forbidden", False),
                    self.config.get("iec", False),
                    project=self.config.get("project", ""),
                ),
            )
            revisions.append(revision)
            if after and (not revision.error):
                self.packages = after
                previous = [r for r in previous if _key(r) in revision.untouched] + revision.rerun
                replaced = True
        self.screens = self.current_screens(previous) if replaced else previous
        self.combined = _change_report(revisions)
        if self.combined is not None:
            (self.dest / "changes.json").write_text(_json(self.combined), encoding="utf-8")
            self.summary["paths"].append(str(self.dest / "changes.json"))

    def bids(self) -> None:
        """Level checked bids only when all bid outputs are available."""
        assert self.dest is not None
        self.level = None
        if self.bidding and (not self.requirements.get(self.bid_name or "")):
            self.skip("level", "level_bids", f"no requirements for package {self.bid_name}")
        elif self.bidding:
            name = self.bid_name
            found: dict[str, list[Finding]] = {}
            bid_error = False
            for entry, result in zip(self.bid_entries, self.bid_results):
                self.save(f"submittal_{Path(entry['doc']).stem}", result)
                if result.error:
                    bid_error = True
                found[entry["bidder"]] = result.findings
            if bid_error:
                self.skip("level", "level_bids", "bid check output is missing; confirm every bid before leveling")
            else:
                self.level = self.save(
                    "level",
                    _attempt(LevelResult(run=RunInfo(tool="level_bids")), lambda: self.build_level(name, found)),
                )

    def build_level(self, name: str | None, found: dict[str, list[Finding]]) -> LevelResult:
        """Verify prices and persist the bid table before leveling."""
        bids = []
        assert self.dest is not None and name is not None
        for entry, result in zip(self.bid_entries, self.bid_results):
            price = None
            if entry.get("price") is not None:
                cite = Cite(doc=entry["doc"], page=entry["price_page"], quote=entry["price_quote"])
                try:
                    cite = _price_cite(cite, entry["price"], entry["currency"])
                except InputError:
                    pass
                price = PackageValue(value=entry["price"], unit=entry["currency"], cite=cite)
            bids.append(Bid(bidder=entry["bidder"], doc=result.doc, price=price,
                            lead_time=_manifest_lead_time(entry, entry["doc"])))
        (self.dest / "bids.json").write_text(_json(bids), encoding="utf-8")
        self.summary["paths"].append(str(self.dest / "bids.json"))
        when = self.date_entry(name)
        gaps = self.spec_gaps()
        if when is None:
            return level_bids(self.requirements[name], bids, found, spec_gaps=gaps, trusted=True)
        return level_bids(self.requirements[name], bids, found, date.fromisoformat(when["required_on_site"]),
                          when.get("review_days", 0), self.today, gaps, trusted=True)

    def spec_gaps(self) -> list[str]:
        """Spec text the tool could not turn into checked requirements: extraction hand-offs, units not
        accounted for, and requirements before any package's section (not routed to a package)."""
        assert self.extracted is not None
        gaps = list(self.extracted.needs_human)
        gaps += [f"text unit {unit} was not accounted for" for unit in self.extracted.coverage.unaccounted]
        gaps += [str(step.get("skipped")) for step in self.summary["steps"]
                 if isinstance(step, dict) and step.get("step") == "routing" and step.get("skipped")]
        return gaps

    def date_entry(self, package: str | None) -> dict[str, Any] | None:
        """The manifest dates entry for a package: its `package` key, else its `item`."""
        return next((d for d in self.config.get("dates", [])
                     if isinstance(d, dict) and d.get("package", d.get("item")) == package), None)

    def dates(self) -> None:
        """Calculate dates independently, containing malformed date items."""
        if self.config.get("dates"):
            self.save(
                "dates",
                _attempt(
                    DateRun(run=RunInfo(tool="date_consequence")),
                    lambda: date_consequence([self.date_item(p) for p in self.config["dates"]], self.today),
                ),
            )

    def date_item(self, entry: dict[str, Any]) -> DateItem:
        """One dates entry with verified quotes and its package's open findings. The run's own latest
        findings decide what is open; an `open_findings` list in the manifest is ignored."""
        package = entry.get("package", entry.get("item"))
        latest = self.latest.get(package) if isinstance(package, str) else None
        fields = {key: value for key, value in entry.items() if key in DateItem.model_fields and key != "open_findings"}
        item = DateItem.model_validate(fields | {"package": package})
        default_doc = latest.doc if latest else None
        item.cite = _quoted(entry, "lead_time", default_doc, [item.lead_time_weeks_min, item.lead_time_weeks_max]) or item.cite
        item.review_cite = _quoted(entry, "review", default_doc, [item.review_days]) or item.review_cite
        item.open_findings = [f.requirement_id for f in latest.findings if f.verdict != "complies"] if latest else []
        submitted = isinstance(package, str) and bool(self.definitions.get(package, {}).get("submittal"))
        if submitted and (latest is None or latest.error or not latest.findings):
            # A submittal that was not fully checked is not a clean one: it is an open item, never on track.
            item.open_findings.append("submittal check did not finish")
        # A screen that needs the fault study updated, or one missing its inputs, blocks release
        # like an open finding does: either way a person must clear it before the order is released.
        for r in self.screens:
            if package in (r.from_package, r.to_package) and r.state != "PASS":
                label = f"{r.rule.replace('_', ' ')} screen {r.from_package}->{r.to_package}"
                item.open_findings.append(label if r.state == "INVESTIGATE" else f"{label} (inputs missing)")
        return item

    def proof(self) -> None:
        """Write the workbook and independent proof even for a partial project."""
        assert self.dest is not None
        try:
            from interlock.export import to_xlsx

            workbook = to_xlsx(
                self.dest / "interlock_report.xlsx",
                extract=self.extracted,
                submittals=self.checked,
                interfaces=self.interface_run,
                changes=self.combined,
                level=self.level,
            )
            self.summary["paths"].append(str(workbook))
        except Exception:  # noqa: BLE001 - report storage must not crash a tool caller
            self.summary["steps"].append(
                {"step": "interlock_report", "tool": "to_xlsx", "error": "workbook could not be written"}
            )
        _post_steps(self.dest, self.manifest, self.config, self.summary)

    def digest(self) -> None:
        """Put the results in the reply, read back from the step files as written (what the UI reads),
        so an MCP caller without file access can answer from the reply. Never raises."""
        try:
            paths = [Path(p) for p in self.summary["paths"]]
            steps = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in paths if p.suffix == ".json"}
            results = review.agent_results(steps, self.summary.get("project", ""),
                                           [dict(r) for r in self.summary.get("revisions", [])])
            report = next((p.name for p in paths if p.suffix == ".xlsx"), None)  # saved outputs hold no machine paths
            self.summary["results"] = {**results, "report": report}  # type: ignore[typeddict-item]
        except Exception:  # noqa: BLE001 - a summary problem must not crash a tool caller
            self.summary["steps"].append({"step": "results", "tool": "run_project",
                                          "error": "results summary could not be built"})

    def prepare(self, manifest_path: str | Path, out_dir: str | Path) -> None:
        """Validate the manifest before any project document is read."""
        self.dest = resolve_out_dir(out_dir)
        self.dest.mkdir(parents=True, exist_ok=True)
        self.manifest = Path(manifest_path).resolve()
        try:
            self.config = json.loads(self.manifest.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise InputError("manifest file was not found") from None
        except (UnicodeError, json.JSONDecodeError):
            raise InputError("manifest is not UTF-8 JSON") from None
        if not isinstance(self.config, dict):
            self.config = {}
            raise InputError("manifest must be an object")
        _manifest_fields(self.config)
        if "as_of" in self.config:
            self.today = date.fromisoformat(self.config["as_of"])
        self.summary["project"] = str(self.config.get("project", ""))[:200]
        self.summary["revisions"] = [
            {
                "old": Path(str(c.get("old", ""))).name,
                "new": Path(str(c.get("new", ""))).name,
                "package": c.get("package"),
            }
            for c in self.config.get("changes", [])
        ]

    def finish(self, manifest_path: str | Path, out_dir: str | Path, started: float) -> None:
        """Total usage and persist the audited summary after proof is complete."""
        self.summary["counts"] = dict(Counter(type(p).__name__ for p in self.outputs))
        self.summary["cost_usd"] = sum(p.run.cost_usd for p in self.outputs)
        self.summary["cost_known"] = all(p.run.cost_known for p in self.outputs)
        self.summary["seconds"] = time.perf_counter() - started
        try:
            self.dest = resolve_out_dir(out_dir)
        except InputError as exc:
            self.summary["error"] = self.summary["error"] or str(exc)
            return
        try:
            self.dest.mkdir(parents=True, exist_ok=True)
            path = self.dest / "summary.json"
            self.summary["paths"].append(str(path))
            _audit(
                "run_project",
                {"manifest_path": manifest_path, "out_dir": out_dir},
                self.summary,
                uuid4().hex,
                self.summary["cost_usd"],
                self.summary["seconds"],
                self.summary["error"],
            )
            path.write_text(_json(self.summary), encoding="utf-8")
        except Exception:  # noqa: BLE001 - report storage must not crash a tool caller
            self.summary["error"] = "project summary could not be written"
        return


def run_project(manifest_path: str | Path, out_dir: str | Path) -> ProjectSummary:
    """Run ordered specialist steps and save proof without raising to the caller."""
    started = time.perf_counter()
    summary: ProjectSummary = {
        "paths": [],
        "steps": [],
        "counts": {},
        "cost_usd": 0.0,
        "cost_known": True,
        "seconds": 0.0,
        "error": None,
    }
    project = _Project(summary)
    token = trace_token = None
    try:
        project.prepare(manifest_path, out_dir)
        assert project.manifest is not None and project.dest is not None
        token = _folder.set(project.manifest.parent)
        trace_file = project.dest / "trace.jsonl"
        trace_file.write_text("", encoding="utf-8")  # a re-run into the same folder starts a fresh trace
        trace_token = trace.sink.set(trace_file)
        summary["paths"].append(str(trace_file))
        project.extract()
        project.checks()
        project.packages_step()
        project.interfaces()
        project.changes()
        project.bids()
        project.dates()
    except Exception as exc:  # noqa: BLE001 - manifest errors use the summary error field
        summary["error"] = _project_reason(exc)
    finally:
        if project.dest is not None:
            project.proof()
            project.digest()
        if token is not None:
            _folder.reset(token)
        if trace_token is not None:
            trace.sink.reset(trace_token)
    project.finish(manifest_path, out_dir, started)
    return summary


MAX_LISTED = 200  # ponytail: one folder, no recursion; a project folder rarely holds more PDFs


class ListedDocument(TypedDict):
    name: str
    path: str
    pages: int
    empty_pages: list[int]
    title: str


class DocumentList(TypedDict):
    folder: str
    documents: list[ListedDocument]
    more: int
    error: str | None


def list_documents(folder: str) -> DocumentList:
    """The PDFs in one allowed folder, so an agent can map "the supplier's data sheet" to a file.
    Never raises: an unreadable PDF is listed with 0 pages and the reason as its title."""
    out: DocumentList = {"folder": str(folder), "documents": [], "more": 0, "error": None}
    try:
        if not isinstance(folder, str) or not folder.strip() or docs.foreign_absolute(folder):
            raise InputError("folder outside allowed folders")
        path = Path(folder)
        resolved = (path if path.is_absolute() else Path.cwd() / path).resolve()
        if not any(resolved.is_relative_to(root) for root in _doc_roots()):
            raise InputError("folder outside allowed folders")
        if not resolved.is_dir():
            raise InputError("folder not found")
        pdfs = sorted(p for p in resolved.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
        out["folder"], out["more"] = str(resolved), max(0, len(pdfs) - MAX_LISTED)
        for pdf in pdfs[:MAX_LISTED]:
            try:
                pages = docs.load(pdf)
                title = next((line.strip() for line in "\n".join(pages[:1]).splitlines() if line.strip()), "")
                out["documents"].append({"name": pdf.name, "path": str(pdf), "pages": len(pages),
                                         "empty_pages": docs.empty_pages(pages), "title": title[:120]})
            except Exception:  # noqa: BLE001 - one bad file must not hide the others
                out["documents"].append({"name": pdf.name, "path": str(pdf), "pages": 0, "empty_pages": [],
                                         "title": "could not be read as a PDF"})
    except InputError as exc:
        out["error"] = str(exc)
    return out


class DocumentPackage(TypedDict):
    name: str
    type: str
    submittal: NotRequired[str]
    spec_section: NotRequired[str]


class PackageLink(TypedDict):
    from_package: str
    to_package: str


def check_documents(spec: str, packages: list[DocumentPackage], links: list[PackageLink] | None = None,
                    spec_first_page: int | None = None, spec_last_page: int | None = None,
                    project: str = "") -> ProjectSummary:
    """Run a project from PDFs: build and validate the manifest in code (as the UI's New project does),
    save it beside the run as project.json, and run it. Documents must be in allowed folders."""
    started = time.perf_counter()
    failed: ProjectSummary = {"paths": [], "steps": [], "counts": {}, "cost_usd": 0.0, "cost_known": True,
                              "seconds": 0.0, "error": None}
    try:
        manifest: dict[str, Any] = {"project": str(project or "")[:200] or Path(str(spec)).stem,
                                    "spec": {"doc": resolve_doc(spec)}}
        if spec_first_page is not None:
            manifest["spec"]["first_page"] = spec_first_page
        if spec_last_page is not None:
            manifest["spec"]["last_page"] = spec_last_page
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
            manifest["links"] = [{"from": str(link.get("from_package", "")), "to": str(link.get("to_package", ""))}
                                 for link in links]
        validate_manifest(manifest)
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", manifest["project"]).strip("-.")[:40] or "project"
        runs = Path(os.environ.get("INTERLOCK_RUNS", "runs")).resolve()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest, n = runs / f"{slug}-{stamp}", 1
        while dest.exists():  # two calls in one second get two folders
            n += 1
            dest = runs / f"{slug}-{stamp}-{n}"
        dest.mkdir(parents=True)
        manifest_path = dest / "project.json"  # kept so the run can be reproduced with run_project
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    except (InputError, OSError) as exc:
        failed["error"] = _plain(str(exc)) if isinstance(exc, InputError) else "run folder could not be created"
        failed["seconds"] = time.perf_counter() - started
        return failed
    return run_project(manifest_path, dest)
