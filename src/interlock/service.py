"""Audited tool wiring and project orchestration; compatibility seams stay local.

Shared, audited tool wiring for MCP, CLI and future HTTP callers.

Project manifests use this format (document paths are relative to the manifest):
{"project": "name", "spec": {"doc": "path or id", "first_page": 1, "last_page": 9},
 "packages": [{"name": "t1", "type": "transformer", "spec_section": "transformer", "submittal": "path"},
              {"name": "msb1", "type": "switchboard", "spec_section": "switchboard", "submittal": "path"}],
 "links": [{"from": "t1", "to": "msb1"}],
 "series_forbidden": true, "changes": [{"old": "path", "new": "path", "package": "t1"}],
 "bids": {"package": "t1", "bids": [{"bidder": "A", "doc": "path", "price": 182000,
          "currency": "USD", "price_page": 1, "price_quote": "...",
          "adjustments": [{"kind": "add_back", "item": "witness testing", "requirement_id": "R037",
                           "page": 3, "quote": "...", "basis": "unknown"}]}]},
 "dates": [{"item": "t1", "required_on_site": "2027-03-15", "lead_time_weeks_min": 30,
            "lead_time_weeks_max": 40, "review_days": 14}]}

build_package_result exposes cited package ratings in the SubmittalResult envelope.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict, cast
from uuid import uuid4

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from interlock import (
    changes,
    dates,
    discovery,
    docs,
    interfaces,
    lead_time,
    leveling,
    paths,
    recovery,
    review,
    submittal,
    trace,
)
from interlock import config as settings_config
from interlock import extract as extraction
from interlock.inputs import OTHER_TIME as _OTHER_TIME  # noqa: F401
from interlock.inputs import SPAN as _SPAN  # noqa: F401
from interlock.inputs import TIME_UNIT as _TIME_UNIT  # noqa: F401
from interlock.inputs import cite as _cite
from interlock.inputs import date_cite as _date_cite
from interlock.inputs import fx_cite as _fx_cite
from interlock.inputs import links as _links
from interlock.inputs import load as _load
from interlock.inputs import manifest_lead_time as _manifest_lead_time
from interlock.inputs import number_cite as _number_cite
from interlock.inputs import packages as _packages
from interlock.inputs import price_cite as _price_cite
from interlock.inputs import quoted as _quoted
from interlock.inputs import requirements as _requirements
from interlock.inputs import verify_cite
from interlock.llm import LLM
from interlock.manifest import DocumentPackage as DocumentPackage  # noqa: PLC0414
from interlock.manifest import PackageLink as PackageLink  # noqa: PLC0414
from interlock.manifest import build_manifest as build_manifest  # noqa: PLC0414
from interlock.manifest import (
    manifest_docs,
    manifest_ld,
    manifest_offer,
    manifest_rate,
    parse_schedule,
)
from interlock.manifest import manifest_fields as _manifest_fields
from interlock.manifest import project_reason as _project_reason
from interlock.manifest import route_requirements as route_requirements  # noqa: PLC0414
from interlock.manifest import write_manifest as write_manifest  # noqa: PLC0414
from interlock.paths import MAX_SIDE_FILE, input_roots, resolve_file
from interlock.paths import PACKAGE_NAME as _NAME  # noqa: F401
from interlock.paths import InputError as InputError  # noqa: PLC0414
from interlock.paths import folder as _folder
from interlock.paths import inside as inside  # noqa: PLC0414
from interlock.paths import page_range as _page_range
from interlock.paths import resolve_doc as resolve_doc  # noqa: PLC0414
from interlock.paths import resolve_out_dir as resolve_out_dir  # noqa: PLC0414
from interlock.paths import slug as slug  # noqa: PLC0414
from interlock.plain import plain as _plain
from interlock.reverify import reverify
from interlock.runs import load_run as _load_run
from interlock.schema import (
    PARAMS,
    Adjustment,
    Bid,
    ChangeResult,
    Cite,
    Coverage,
    DateItem,
    DateRun,
    EquivalentCandidate,
    EquivalentsResult,
    Evidence,
    ExtractResult,
    Finding,
    FxRate,
    InterfaceResult,
    InterfaceRun,
    LeadTimeRow,
    LeadTimeRun,
    LevelResult,
    Link,
    PackageRecord,
    PackageValue,
    RecoveryOffer,
    Requirement,
    RunInfo,
    SubmittalResult,
)
from interlock.schema import (
    LeadTime as LeadTime,  # noqa: PLC0414
)

_audit_lock = threading.Lock()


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
    except Exception as exc:
        logging.getLogger(__name__).exception("Contained service error")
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
    except Exception:
        logging.getLogger(__name__).exception("Contained service error")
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
    path = (settings_config.logs_dir() / "calls.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _audit_lock, path.open("a", encoding="utf-8") as stream:
        stream.write(_json(line) + "\n")
    trace.write(_json({"kind": "tool", **line}))


def extract(doc: str, first_page: int | None = None, last_page: int | None = None) -> ExtractResult:
    """Extract a bounded spec range with structured errors and call accounting."""
    empty = ExtractResult(doc=str(doc), first_page=1, last_page=1,
                          coverage=Coverage(units=0, accounted=0), run=RunInfo(tool="extract_requirements"))
    def action() -> ExtractResult:
        resolved, pages = _load(doc)
        first, last = _page_range(first_page, last_page, len(pages))
        return extraction.extract_requirements(resolved, first, last)
    return _call("extract_requirements", {"doc": doc, "first_page": first_page, "last_page": last_page}, empty, action)


def check_submittal(requirements: list[Requirement], doc: str, package: str, package_type: str) -> SubmittalResult:
    """Check supplier evidence against verified requirements, with the spec pages as list context."""
    inputs = {"requirements": requirements, "doc": doc, "package": package, "package_type": package_type}
    def action() -> SubmittalResult:
        resolved, _ = _load(doc)
        checked = _requirements(requirements)  # path-guards and resolves every spec document
        spec_pages = {spec: _load(spec)[1] for spec in {req.doc for req in checked}}
        return submittal.check_submittal(checked, resolved, package, package_type, spec_pages=spec_pages)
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
            first, last = _page_range(first_page or 1, last_page or len(pages), len(pages))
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
        output.study_update_request = _study_request(results, project)
        return output
    return _call("check_interfaces", inputs, InterfaceRun(run=RunInfo(tool="check_interfaces")), action)


def _identity(doc: str) -> set[str]:
    """What makes two documents the same one: resolved path (or bare id), file sha256, and sha256 of the
    docs.norm page texts, so a re-rendered copy that differs only in whitespace or typography matches.
    The one identity rule for find_equivalents and the recovery substitute check (_same_document)."""
    resolved, pages = _load(doc)
    path = Path(resolved)
    found = {"path:" + str(path.resolve()) if path.suffix else "id:" + path.name}
    if any(page.strip() for page in pages):  # pages with no text layer say nothing about identity
        text = json.dumps([docs.norm(page) for page in pages], ensure_ascii=False)
        found.add("text:" + hashlib.sha256(text.encode("utf-8")).hexdigest())
    source = path if path.suffix else settings_config.data_dir() / "raw" / f"{path.name}.pdf"
    if source.is_file():
        found.add("bytes:" + docs.sha256(source))
    return found


def find_equivalents(requirements: list[Requirement], library: str, package: str, package_type: str,
                     connected: list[PackageRecord] | None = None, links: list[Link] | None = None,
                     utility: PackageRecord | None = None, series_forbidden: bool = False,
                     iec: bool = False, exclude_docs: list[str] | None = None) -> EquivalentsResult:
    """Check each library sheet of the package's type as if it were the package's submittal, alone, and
    say which one is supported by its own verified findings and declared-link screens (K1 §1).
    exclude_docs: the incumbent's submittal, its revisions and spec revisions; with the spec itself they
    are never offered as an equivalent (compared by path, file bytes and page text). A caller with a
    manifest can derive them with discovery.incumbent_docs (run_project will, K1 §3.8). Without one document that is not the spec, no
    candidate is supported: nothing would stop the incumbent being offered as its own equivalent.
    Trust boundary: the list is trusted. Any listed document that is not the spec and does not repeat most
    of the spec's sentences (discovery.spec_revision) is taken as the incumbent and lifts that guard, even
    an unrelated one; the caller, not this function, vouches that the incumbent is among them.
    The library limit counts candidates kept after the identity skip, so excluded copies take no slot."""
    inputs = {"requirements": requirements, "library": library, "package": package, "package_type": package_type,
              "connected": connected, "links": links, "utility": utility, "series_forbidden": series_forbidden,
              "iec": iec, "exclude_docs": exclude_docs}
    empty = EquivalentsResult(package=str(package), package_type=package_type if package_type in PARAMS else "other",
                              library=docs.doc_name(library) if isinstance(library, str) else "",
                              verdict="no_verified_equivalent", run=RunInfo(tool="find_equivalents"))

    def action() -> EquivalentsResult:
        result = empty.model_copy(deep=True)
        if not isinstance(package, str) or not package.strip() or package_type not in PARAMS:
            raise InputError("package name or type is missing or unknown")
        reqs = [Requirement.model_validate(r) for r in requirements]
        if not reqs:
            raise InputError("no requirements supplied")
        others = [PackageRecord.model_validate(p) for p in connected or []]
        names = [p.package for p in others]
        if len(set(names)) != len(names) or package in names:
            raise InputError("connected package names must be unique and must not include the package")
        declared = _links(links or [])
        folder = discovery.resolve_dir(library)
        result.library = folder.name
        entries = discovery.load_library(folder)
        specs = list(dict.fromkeys(r.doc for r in reqs))
        spec_ids: set[str] = set().union(*(_identity(doc) for doc in specs))
        spec_pages = [_load(doc)[1] for doc in specs]
        excluded = set(spec_ids)
        incumbent_named = False
        for doc in dict.fromkeys(exclude_docs or []):
            found = _identity(doc)
            excluded |= found
            # The spec, or a document repeating most of it (a spec revision), names no incumbent.
            if not (found & spec_ids) and not any(discovery.spec_revision(_load(doc)[1], s) for s in spec_pages):
                incumbent_named = True
        same = sorted((e for e in entries if e.type == package_type), key=lambda e: e.id)
        result.skipped = [f"{e.id}: different equipment type" for e in entries if e.type != package_type]
        if not same:
            result.needs_human.append(f"no verified equivalent: the library holds no {package_type} sheet")
            return result
        ids = [r.id for r in reqs]
        linked = any(package in (link.from_package, link.to_package) for link in declared)
        runs: list[RunInfo] = []
        candidates: list[EquivalentCandidate] = []
        for entry in same:
            if len(candidates) >= discovery.MAX_CANDIDATES:  # counted after the identity skip below
                result.skipped.append(f"{entry.id}: not evaluated: library limit")
                continue
            try:
                path = discovery.candidate_pdf(folder, entry)
            except InputError as exc:
                name = entry.doc if entry.doc.lower().endswith(".pdf") else f"{entry.doc}.pdf"
                candidates.append(discovery.unchecked(entry, name, str(exc)))
                continue
            try:
                resolved, pages = _load(str(path))
                found = _identity(resolved)
            except Exception as exc:  # one unreadable sheet must not stop the others
                logging.getLogger(__name__).exception("Contained service error")
                reason = str(exc) if isinstance(exc, InputError) else "document could not be read"
                candidates.append(discovery.unchecked(entry, path.name, reason))
                continue
            if found & excluded:
                result.skipped.append(f"{entry.id}: {discovery.NOT_A_CANDIDATE}")
                continue
            if "bytes:" + entry.sha256 not in found:
                candidates.append(discovery.unchecked(entry, resolved, discovery.CHANGED, pages[0]))
                continue
            checked = check_submittal(reqs, resolved, package, package_type)
            runs.append(checked.run)
            screened = None
            if linked and checked.package is not None:
                screened = check_interfaces([checked.package, *others], declared, utility, series_forbidden, iec)
                runs.append(screened.run)
                result.needs_human.extend(line for line in discovery.unlinked(screened.results, declared)
                                          if line not in result.needs_human)
            candidates.append(discovery.evaluate(entry, checked, screened, ids, package, declared,
                                                 set(names), pages[0], incumbent_named=incumbent_named))
        result.candidates = discovery.rank(candidates)
        if any(c.state == "supported" for c in result.candidates):
            result.verdict = "equivalent_found"
        if not result.candidates:
            result.needs_human.append(f"no verified equivalent: every {package_type} sheet in the library was skipped")
        result.run.model = next((r.model for r in runs if r.model), None)
        result.run.input_tokens = sum(r.input_tokens for r in runs)
        result.run.output_tokens = sum(r.output_tokens for r in runs)
        result.run.cost_usd = sum(r.cost_usd for r in runs)
        result.run.cost_known = all(r.cost_known for r in runs)
        result.run.cache_hits = sum(r.cache_hits for r in runs)
        return result
    return _call("find_equivalents", inputs, empty, action)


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
            if "page" not in item or "quote" not in item:
                raise ValueError("quote reference needs page and quote")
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
        old_name, old = _load(old_doc)
        new_name, new = _load(new_doc)
        output = empty.model_copy(deep=True)
        if (old_packages is None) != (new_packages is None):
            raise InputError("both old and new package snapshots are required")
        if changes.addendum_like(new):
            output.addendum_like = True
            output.needs_human.append("addendum written as instructions: apply it by hand (Round 1 limit)")
        elif docs.empty_pages(old) or docs.empty_pages(new) or docs.ocr_pages(old_name) or docs.ocr_pages(new_name):
            # OCR'd text is a reading of a picture, not a text layer: a person confirms what changed.
            output.needs_human.append("page has no text layer; confirm document changes by hand")
        else:
            output.same_document = changes.same_document(old, new)
            if not output.same_document:
                output.needs_human.append("not versions of the same document")
            else:
                items = [_finding_ref(f)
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
        output.study_update_request = _study_request(output.rerun, project)
        output.counts = dict(Counter(c.class_ for c in output.changes) + Counter(r.status for r in output.repointed))
        return output
    return _call("check_changes", inputs, empty, action)


def level_bids(requirements: list[Requirement], bids: list[Bid], findings_by_bidder: dict[str, list[Finding]],
               required_on_site: date | None = None, review_days: int = 0, today: date | None = None,
               spec_gaps: list[str] | None = None, trusted: bool = False, fx_rates: list[FxRate] | None = None,
               decision_date: date | None = None, base_currency: str | None = None) -> LevelResult:
    """Level verified bid prices, findings and, with a required-on-site date, delivery. Findings from
    a caller (MCP) are decided again in code from their evidence, and anything code cannot confirm from
    that evidence goes to a person. `trusted` is only for findings this process just produced with
    check_submittal (run_project): re-deciding them from one cited value would drop the other
    candidates the check already weighed. `spec_gaps` (extract_requirements' needs_human lines)
    blocks an automatic award until a person has checked them. `fx_rates`, `decision_date` and
    `base_currency` convert prices in other currencies; each rate quote is re-checked here."""
    inputs = {"requirements": requirements, "bids": bids, "findings_by_bidder": findings_by_bidder,
              "required_on_site": required_on_site, "review_days": review_days, "today": today,
              "spec_gaps": spec_gaps}
    if fx_rates is not None or decision_date is not None or base_currency is not None:
        # Recorded only when used, so the trace of a call without them is unchanged.
        inputs |= {"fx_rates": fx_rates, "decision_date": decision_date, "base_currency": base_currency}
    def action() -> LevelResult:
        checked = [Bid.model_validate(bid).model_copy(deep=True) for bid in bids]
        for bid in checked:
            bid.doc, _ = _load(bid.doc)
            if bid.price:
                try:
                    if resolve_doc(bid.price.cite.doc) != bid.doc:
                        raise InputError("price cites a different bid document")
                    bid.price.cite = _price_cite(bid.price.cite, bid.price.value, bid.price.unit, total=True)
                except InputError:
                    # Never trust the supplied flag; leveling lists "price cite is not verified" and blocks the award.
                    bid.price.cite = bid.price.cite.model_copy(update={"verified": False})
            bid.qualifications = [_cite(cite) for cite in bid.qualifications]
            for adjustment in bid.adjustments:
                _check_adjustment(adjustment, bid)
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
        rates = None if fx_rates is None else [_check_rate(FxRate.model_validate(fx)) for fx in fx_rates]
        rows, award, delivery = leveling.level_bids(_requirements(requirements), checked, found,
                                                    required_on_site, review_days, today, spec_gaps,
                                                    rates, decision_date, base_currency)
        return LevelResult(rows=rows, award=award, delivery=delivery, run=RunInfo(tool="level_bids"))
    return _call("level_bids", inputs, LevelResult(run=RunInfo(tool="level_bids")), action)


def _check_rate(fx: FxRate) -> FxRate:
    """Re-verify a rate quote and that it prints the rate; never trust a supplied flag. A failed quote
    leaves the rate uncited, so it counts only if it was approved."""
    fx = fx.model_copy(deep=True)
    if fx.source is not None:
        try:
            fx.source = _fx_cite(fx.source, fx.rate, fx.from_ccy, fx.to_ccy)
        except InputError:
            fx.source = fx.source.model_copy(update={"verified": False})
    return fx


def _check_adjustment(adjustment: Adjustment, bid: Bid) -> None:
    """Re-verify an adjustment's quotes on the bid's own document; never trust a supplied flag. A failed
    scope quote leaves the line unknown and any blocker it would clear in place; a failed amount quote
    makes a firm amount unknown."""
    try:
        if resolve_doc(adjustment.scope.doc) != bid.doc:
            raise InputError("adjustment cites a different bid document")
        adjustment.scope = _cite(adjustment.scope)
    except InputError:
        adjustment.scope = adjustment.scope.model_copy(update={"verified": False})
    if adjustment.amount_cite is None:
        return
    try:
        if resolve_doc(adjustment.amount_cite.doc) != bid.doc or adjustment.amount is None:
            raise InputError("adjustment amount cites a different bid document")
        currency = adjustment.currency or (bid.price.unit if bid.price else "")
        adjustment.amount_cite = _price_cite(adjustment.amount_cite, adjustment.amount, currency)
    except InputError:
        adjustment.amount_cite = adjustment.amount_cite.model_copy(update={"verified": False})


_ADJUSTMENT_KEYS = {"kind", "item", "requirement_id", "page", "quote", "basis", "amount", "currency",
                    "amount_page", "amount_quote", "approved_by", "approved_on"}


def _manifest_adjustments(entry: dict[str, Any], where: str) -> list[Adjustment]:
    """A bid's adjustments from the manifest. Every quote is on the bid's own document, so the entry takes
    no document key; cites start unverified and level_bids checks them."""
    raw = entry.get("adjustments", [])
    if not isinstance(raw, list):
        raise InputError(f"{where} 'adjustments' must be a list")
    result = []
    for index, item in enumerate(raw, 1):
        name = f"{where} adjustment {index}"
        if not isinstance(item, dict):
            raise InputError(f"{name} must be an object")
        if extra := sorted(set(item) - _ADJUSTMENT_KEYS):
            raise InputError(f"{name} has unknown field '{extra[0]}'; quotes are read from the bid document")
        if ("amount_page" in item) != ("amount_quote" in item):
            raise InputError(f"{name} needs both 'amount_page' and 'amount_quote'")
        try:
            result.append(Adjustment.model_validate({
                **{key: item[key] for key in item if key not in {"page", "quote", "amount_page", "amount_quote"}},
                "scope": {"doc": entry["doc"], "page": item.get("page"), "quote": item.get("quote")},
                "amount_cite": {"doc": entry["doc"], "page": item["amount_page"], "quote": item["amount_quote"]}
                if "amount_page" in item else None,
            }))
        except ValidationError as exc:
            raise InputError(f"{name}: {_project_reason(exc)}") from None
    return result


def date_consequence(items: list[DateItem], today: date | None = None, offers: list[RecoveryOffer] | None = None,
                     findings: list[Finding] | None = None, screens: list[InterfaceResult] | None = None,
                     ld_per_day: PackageValue | None = None, *, offer_evidence: recovery.OfferEvidence | None = None,
                     joint_check: Callable[[list[int]], str] | None = None) -> DateRun:
    """Calculate calendar ranges, returning invalid ranges as structured errors. With offers, also pick
    recovery options for late items; every offer quote is re-checked here and a forged flag is dropped."""
    inputs: dict[str, object] = {"items": items, "today": today}
    if offers is not None or findings is not None or screens is not None or ld_per_day is not None:
        # Recorded only when used, so the trace of a call without them is unchanged.
        inputs |= {"offers": offers, "findings": findings, "screens": screens, "ld_per_day": ld_per_day}

    if offer_evidence is not None:
        inputs["offer_evidence"] = offer_evidence
    if joint_check is not None:
        inputs["joint_check"] = True

    def action() -> DateRun:
        checked = [DateItem.model_validate(item).model_copy(deep=True) for item in items]
        for item in checked:
            if item.cite:
                item.cite = _number_cite(item.cite, [item.lead_time_weeks_min, item.lead_time_weeks_max])
            if item.review_cite:
                item.review_cite = _number_cite(item.review_cite, [item.review_days], "days")
        # R8: one index for cited items and offers. A table-page cite keeps the date math but counts as uncited.
        index = _lead_index() if offers or any(item.cite for item in checked) else None
        # §2.5: lead-time folder absent (no rows, no digests) -> no R8 effect at all.
        published = [_published_lead(index, item.cite) if index and index.active and item.cite else None
                     for item in checked]
        for item, why in zip(checked, published, strict=True):
            if why and item.cite:
                item.cite = _unverified(item.cite)
        when = today or date.today()
        try:
            results = dates.date_consequence(checked, when)
        except ValueError:
            raise InputError("invalid lead-time range or order-by date") from None
        for result, why in zip(results, published, strict=True):
            if why:
                result.drivers.append(why)
        plan = None
        if offers is not None:
            evidence = None if offer_evidence is None else {
                n: ([_check_finding(Finding.model_validate(f)) for f in rows],
                    [_check_screen(InterfaceResult.model_validate(s)) for s in results_for_offer])
                for n, (rows, results_for_offer) in offer_evidence.items()
            }
            checked_ld, ld_reason = _check_ld(ld_per_day)
            plan = recovery.plan(checked, results, when,
                                 [_check_offer(RecoveryOffer.model_validate(o), index) for o in offers],
                                 [_check_finding(Finding.model_validate(f)) for f in findings or []],
                                 [_check_screen(InterfaceResult.model_validate(r)) for r in screens or []],
                                 checked_ld, evidence=evidence, joint=joint_check, ld_reason=ld_reason,
                                 ld_checked=checked_ld is not None and ld_reason is None and checked_ld.cite.verified)
            # Name each failing finding and screen on a plan a person must review. A firm plan carries no
            # open items (recovery.plan: firm = not open_items); its lines already say why a substitute lost.
            # A plan held only so open findings clear, or so the supplier confirms the price, is the same
            # case: the loss stays in the lines.
            owed = [text for text in plan.open_items
                    if not text.startswith(recovery.CLEARANCE) and recovery.WHOLE_PRICE not in text]
            if evidence and plan.state == "needs_human" and owed:
                for n, offer in enumerate(offers, 1):
                    if offer.kind != "substitute" or n not in evidence:
                        continue
                    for finding in evidence[n][0]:
                        if finding.verdict != "complies" and finding.requirement_id in offer.substitute_findings:
                            plan.open_items.append(
                                f"{offer.item}: substitute offer {n}: {finding.requirement_id} is {finding.verdict}")
                    for row in evidence[n][1]:
                        if row.state != "PASS" and _key(row) in offer.substitute_screens:
                            reason = f"{offer.item}: substitute offer {n}: {_key(row)} is {row.state}"
                            plan.open_items.append(reason)
            if offers and index and not index.usable and plan.state != "firm":
                plan.open_items.append(_INDEX_ERROR)
        return DateRun(results=results, run=RunInfo(tool="date_consequence"), recovery=plan)
    return _call("date_consequence", inputs, DateRun(run=RunInfo(tool="date_consequence")), action)


def _same_document(doc: str, originals: list[str]) -> bool:
    """The substitute is one of the originals by path, file bytes or docs.norm page text (_identity)."""
    found = _identity(doc)
    return any(found & _identity(original) for original in originals)


def _applicable(results: list[InterfaceResult], links: list[Link], package: str) -> list[InterfaceResult]:
    declared = {(link.from_package, link.to_package) for link in links}
    return [r for r in results if (r.from_package, r.to_package) in declared
            and (package in (r.from_package, r.to_package) or any(i.package == package for i in r.inputs))]


def _unverified(cite: Cite) -> Cite:
    return cite.model_copy(update={"verified": False})


def _check_offer(offer: RecoveryOffer, index: _LeadIndex | None = None) -> RecoveryOffer:
    """Re-check an offer's quotes: the lead time must print its weeks and the premium its amount.
    A document outside the manifest folder is left unverified and is not opened."""
    offer = offer.model_copy(deep=True)
    if not paths.within_manifest(offer.lead_time_cite.doc):
        offer.lead_time_cite = _unverified(offer.lead_time_cite)
    else:
        try:
            offer.lead_time_cite = _supplier_cite(index or _lead_index(), offer.lead_time_cite,
                                                  offer.lead_time_weeks_min, offer.lead_time_weeks_max)
        except (ValueError, OSError, RuntimeError):
            offer.lead_time_cite = _unverified(offer.lead_time_cite)
    if offer.premium_cite is not None:
        if not paths.within_manifest(offer.premium_cite.doc):
            offer.premium_cite = _unverified(offer.premium_cite)
        else:
            try:
                if offer.premium is None or not offer.currency:
                    raise InputError("no premium to check")
                # A premium is one payment: a rate per week or per unit is not compared as one.
                offer.premium_cite = _price_cite(offer.premium_cite, offer.premium, offer.currency, total=True,
                                                  premium=True)
            except InputError:
                offer.premium_cite = _unverified(offer.premium_cite)
    if offer.valid_cite is not None:
        if not paths.within_manifest(offer.valid_cite.doc):
            offer.valid_cite = _unverified(offer.valid_cite)
        else:
            try:
                if offer.valid_until is None:
                    raise InputError("no validity date to check")
                offer.valid_cite = _date_cite(offer.valid_cite, offer.valid_until)
            except InputError:
                offer.valid_cite = _unverified(offer.valid_cite)
    return offer


def _check_finding(finding: Finding) -> Finding:
    """A substitute's finding counts only with evidence that verifies on its page."""
    finding = finding.model_copy(deep=True)
    if finding.evidence is not None:
        try:
            finding.evidence = finding.evidence.model_copy(update=_cite(
                finding.evidence, finding.evidence.value, finding.evidence.unit).model_dump())
        except InputError:
            finding.evidence = finding.evidence.model_copy(update={"verified": False})
    return finding


def _check_screen(screen: InterfaceResult) -> InterfaceResult:
    """A supplied screen keeps its state only when every input quote verifies; else it is INDETERMINATE."""
    for item in screen.inputs:
        try:
            _cite(item.cite)
        except InputError:
            return screen.model_copy(update={"state": "INDETERMINATE"})
    return screen if screen.inputs else screen.model_copy(update={"state": "INDETERMINATE"})


def _offer_escapes(rows: object) -> frozenset[int]:
    """Offer indexes whose document or substitute document is outside the manifest folder."""
    if not isinstance(rows, list):
        return frozenset()
    found: list[int] = []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            continue
        named = [row.get("doc")]
        if row.get("kind") == "substitute":
            named.append(row.get("substitute_doc"))
        if any(not paths.within_manifest(doc) for doc in named):
            found.append(number)
    return frozenset(found)


def _check_ld(ld: PackageValue | None) -> tuple[PackageValue | None, str | None]:
    """A liquidated-damages rate counts only when its quote prints the amount as a daily rate.

    A document outside the manifest folder is left unverified and is not opened. The second
    value is why a plan withholds the damages line when this check did not pass."""
    if ld is None:
        return None, None
    ld = ld.model_copy(deep=True)
    if not paths.within_manifest(ld.cite.doc):
        ld.cite = _unverified(ld.cite)
        return ld, recovery.OUTSIDE_MANIFEST
    try:
        ld.cite = _price_cite(ld.cite, ld.value, ld.unit, daily=True)
    except InputError as exc:
        ld.cite = _unverified(ld.cite)
        text = str(exc)
        if text.startswith("damages quote "):
            return ld, text
        return ld, "quote not verified"
    return ld, None


_INDEX_ERROR = "lead-time sources could not be indexed"


@dataclass
class _LeadIndex:
    root: Path
    rows: list[LeadTimeRow]
    files: dict[Path, str]
    digests: set[str]
    usable: bool = True
    # R8 page evidence from every indexed PDF: sha256(docs.norm(page)) and the docs.norm page texts.
    pages: set[str] = field(default_factory=set)
    texts: list[str] = field(default_factory=list)

    @property
    def active(self) -> bool:
        """False only when the folder is absent (§2.5): no rows and no digests means no R8 effect."""
        return not self.usable or bool(self.rows or self.digests)


def _page_print(text: str) -> str:
    return hashlib.sha256(docs.norm(text).encode("utf-8")).hexdigest()


def _lead_index() -> _LeadIndex:
    folder = settings_config.data_dir() / "leadtime"
    try:
        try:
            folder.lstat()
        except FileNotFoundError:
            return _LeadIndex(folder.resolve(), [], {}, set())
        root = folder.resolve(strict=True)
        path = resolve_file(root / "table.csv", (".csv",), MAX_SIDE_FILE, within=root)
        rows = lead_time.parse_table(path.read_text(encoding="utf-8"))
        files = {}
        texts: list[str] = []
        pending = [root]
        while pending:
            for entry in pending.pop().iterdir():
                if entry.suffix.lower() == ".pdf":
                    pdf = resolve_file(entry, (".pdf",), paths.MAX_UPLOAD, within=root)
                    files[entry] = docs.sha256(pdf)
                    # R8: every page, read once per build, so a copy that holds no row quote still matches.
                    texts.extend(docs.norm(page) for page in docs.load(pdf))
                elif not entry.is_symlink() and not entry.is_junction() and entry.is_dir():  # never follow a link out
                    pending.append(entry)
        texts = [t for t in texts if t]  # an empty page carries no quote and must not match every empty page
        pages = {hashlib.sha256(t.encode("utf-8")).hexdigest() for t in texts}
        return _LeadIndex(root, rows, files, {r.sha256 for r in rows} | set(files.values()), pages=pages, texts=texts)
    except (ValueError, OSError, RuntimeError):
        return _LeadIndex(folder, [], {}, set(), usable=False)


_PUBLISHED = "published lead time cannot serve as a supplier quote"


def _table_page(index: _LeadIndex, cite: Cite) -> bool:
    """R8 "table page": any page of a PDF in the digest index or inside data/leadtime, a page that
    carries a table row's quote, or a page whose normalized text is a page of an indexed PDF (a renamed,
    re-saved, padded or retyped copy). A quote of 20 or more normalized characters printed on any indexed
    page is published wherever it is cited. The cite has passed number_cite."""
    if not index.active:
        return False
    q = docs.norm(cite.quote)
    if len(q) >= 20 and any(q in t for t in index.texts):
        return True
    doc = resolve_doc(cite.doc)
    pdf = docs._pdf_for(doc)
    if pdf is not None:
        path = pdf.resolve(strict=True)
        if path.stat().st_size > paths.MAX_UPLOAD:
            raise InputError("lead-time quote document is too large to check against published sources")
        if path.is_relative_to(index.root) or docs.sha256(path) in index.digests:
            return True
    elif Path(doc).is_relative_to(index.root):
        return True
    page = _load(doc)[1][cite.page - 1]
    return _page_print(page) in index.pages or any(docs.on_page(r.cite.quote, page) for r in index.rows)


def _published_lead(index: _LeadIndex, cite: Cite) -> str | None:
    """Why a verified DateItem lead-time cite cannot count as a quote (R8), or None when it can."""
    if not index.usable:
        return _INDEX_ERROR
    try:
        if not _table_page(index, cite):
            return None
    except (ValueError, OSError, RuntimeError):
        return "lead time quote could not be checked against published sources"
    return f"lead time is a published estimate ({Path(cite.doc).name} p. {cite.page}), not a supplier quote"


def _supplier_cite(index: _LeadIndex, cite: Cite, low: float, high: float) -> Cite:
    if not index.usable:
        raise InputError(_INDEX_ERROR)
    if not 0 <= low <= high < float("inf"):
        raise InputError("invalid supplier lead-time range")
    # A table row's quote is published, whatever file carries it (cheap text check first).
    q = docs.norm(cite.quote)
    if any((t := docs.norm(r.cite.quote)) in q or (len(q) >= 20 and q in t) for r in index.rows):
        raise InputError(_PUBLISHED)
    checked = _number_cite(cite, [low, high])
    if _table_page(index, checked):
        raise InputError(_PUBLISHED)
    return checked


def _verified_rows(index: _LeadIndex, notes: list[str]) -> list[LeadTimeRow]:
    if not index.usable:
        notes.append(_INDEX_ERROR)
        return []
    if not index.files:
        notes.append("source not on this machine")
    verified = []
    for row in index.rows:
        path = index.root / row.cite.doc
        if path not in index.files:
            if index.files:
                notes.append(f"{row.row_id}: source not on this machine")
            continue
        if index.files[path] != row.sha256:
            notes.append(f"{row.row_id}: source digest mismatch")
            continue
        try:
            doc = str(path.resolve(strict=True))
            cite = _number_cite(row.cite.model_copy(update={"doc": doc}), [row.weeks_min, row.weeks_max])
            if cite.page != row.cite.page:
                raise InputError("wrong lead-time page")
            if row.band_cite:
                band = verify_cite(row.band_cite.model_copy(update={"doc": doc}))
                if band.page != row.band_cite.page:
                    raise InputError("wrong voltage evidence page")
                row.band_cite = band
            row.cite, row.sha256_ok = cite, True
            verified.append(row)
        except (ValueError, OSError, RuntimeError):
            notes.append(f"{row.row_id}: source quote not verified")
    return verified


def estimate_lead_time(package: PackageRecord, quote: LeadTime | None = None,
                       supply: Literal["stock", "custom", "unknown"] = "unknown",
                       required_on_site: date | None = None, review_days: int = 0,
                       today: date | None = None) -> LeadTimeRun:
    inputs = {"package": package, "quote": quote, "supply": supply, "required_on_site": required_on_site,
              "review_days": review_days, "today": today}

    def action() -> LeadTimeRun:
        index = _lead_index()
        notes: list[str] = []
        record = PackageRecord.model_validate(package).model_copy(deep=True)
        for name in ("primary_v", "voltage_v", "kva", "dry_type"):
            value = record.values.get(name)
            # _packages does not enforce the canonical unit; a driver in another unit is unknown.
            if value and name in PARAMS[record.type] and value.unit != PARAMS[record.type][name]:
                record.values[name] = None
                notes.append(f"{name}: confirm the rating in the required unit")
        checked, = _packages([record])
        firm = None
        if quote and index.usable:
            try:
                if not quote.cite:
                    raise InputError("supplier quote has no citation")
                cite = _supplier_cite(index, quote.cite, quote.weeks_min, quote.weeks_max)
                firm = quote.model_copy(update={"cite": cite})
            except InputError as exc:
                notes.append(str(exc))
            except (OSError, ValueError, RuntimeError):
                notes.append("supplier quote not verified")
        # A firm quote skips row matching, so table notes would only be noise on it.
        rows = _verified_rows(index, notes) if firm is None else []
        est = lead_time.estimate(checked, rows, today or date.today(), firm, supply, notes)
        item = lead_time.to_date_item(est, required_on_site, review_days) if required_on_site else None
        return LeadTimeRun(estimates=[est], date_items=[item] if item else [], run=RunInfo(tool="estimate_lead_time"))

    return _call("estimate_lead_time", inputs, LeadTimeRun(run=RunInfo(tool="estimate_lead_time")), action)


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
        elif paths.refused(config["gold"]):  # UNC, device or drive-relative: refused before it is resolved
            step["skipped"] = "labelled folder outside allowed folders"
        else:
            assert manifest is not None
            gold = (manifest.parent / config["gold"]).resolve()
            # Labels may live beside the manifest, in the repository's eval/gold, or in a configured root.
            label_roots = [manifest.parent.resolve(), (settings_config.repo_root() / "eval" / "gold").resolve(),
                           *input_roots()]
            if not inside(gold, label_roots):
                step["skipped"] = "labelled folder outside allowed folders"
            elif not gold.is_dir():
                step["skipped"] = f"labelled folder not found: {gold.name}"
            else:
                # Limit: repository-only grader; package it if installed runs need scoring.
                # The CLI, the UI server and the Docker image all run from a checkout whose root is
                # not on sys.path, so the checkout's eval/ is made importable when it is there.
                import sys
                root = settings_config.repo_root()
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
    except Exception as exc:
        logging.getLogger(__name__).exception("Contained service error")
        step["skipped"] = f"scorecard could not be written ({type(exc).__name__})"
    summary["steps"].append(step)


def _post_steps(dest: Path, manifest: Path | None, config: dict, summary: ProjectSummary) -> None:
    """Reverify before scoring, preserving each independent step's error handling."""
    step: ProjectStep = {"step": "reverify", "tool": "reverify", "error": None}
    try:
        _save_proof(dest, summary, "reverify", reverify(dest, files=[Path(p) for p in summary["paths"]]))
    except Exception as exc:
        logging.getLogger(__name__).exception("Contained service error")
        step["error"] = f"quote reverification could not finish ({type(exc).__name__})"
    summary["steps"].append(step)

    _scorecard(dest, manifest, config, summary)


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
    run: NotRequired[str | None]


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


type ToolResult = ExtractResult | SubmittalResult | InterfaceRun | ChangeResult | LevelResult | DateRun | LeadTimeRun | EquivalentsResult


def _attempt[T: ToolResult](empty: T, action: Callable[[], T]) -> T:
    """Contain preparation errors so independent project steps can continue."""
    try:
        return action()
    except Exception as exc:
        logging.getLogger(__name__).exception("Contained service error")
        empty.error = _project_reason(exc)
        return empty


_QUALIFICATIONS = TypeAdapter(list[Cite])


def _validate_project_manifest(config: dict, uploaded_docs: list[object] | None = None) -> None:
    """Validate the bid citation shape before any of the project documents are opened."""
    _manifest_fields(config)
    for index, bid in enumerate((config.get("bids") or {}).get("bids", []), 1):
        try:
            qualifications = _QUALIFICATIONS.validate_python(bid.get("qualifications", []))
        except ValidationError as exc:
            raise InputError(f"bid {index} 'qualifications': {_project_reason(exc)}") from None
        if uploaded_docs is not None and any(cite.doc not in uploaded_docs for cite in qualifications):
            raise InputError(f"bid {index} 'qualifications' must cite a declared project upload")
        _manifest_adjustments(bid, f"bid {index}")


LOCAL_DISCOVERY = "discovery needs a local manifest"
LOCAL_GOLD = "labelled scoring needs a local manifest"


def validate_manifest(config: object) -> None:
    """Validate a UI manifest, whose document fields have been checked against the project's uploads."""
    if not isinstance(config, dict):
        raise InputError("manifest must be an object")
    if "equivalents" in config:  # K1 §3.8: until a library can live inside a project's uploads
        raise InputError(LOCAL_DISCOVERY)
    if "gold" in config:  # labelled scoring can name the repository's eval/gold; an upload must not
        raise InputError(LOCAL_GOLD)
    _validate_project_manifest(config, uploaded_docs=manifest_docs(config))


# A run claims its output folder with this file, so two runs (UI, MCP, CLI, other processes) never interleave.
RUN_CLAIM = ".running"
# ponytail: a claim older than this is a crashed run and is taken over; a run this long would lose its folder.
RUN_CLAIM_STALE_SECONDS = 6 * 3600


def _claim_folder(dest: Path) -> Path:
    """Claim dest for one run, atomically across threads and processes, or raise InputError."""
    claim = dest / RUN_CLAIM
    for _ in range(2):
        try:
            with claim.open("x", encoding="utf-8") as stream:
                stream.write(f"{os.getpid()} {datetime.now(UTC).isoformat()}\n")
            return claim
        except FileExistsError:
            try:
                age = time.time() - claim.stat().st_mtime
            except FileNotFoundError:
                continue  # released between our attempt and the check: try once more
            if age < RUN_CLAIM_STALE_SECONDS:
                break
            claim.unlink(missing_ok=True)  # left by a crashed run
    raise InputError(f"another run is writing to this output folder; wait for it or choose another folder "
                     f"(a crashed run's claim, {RUN_CLAIM}, expires after {RUN_CLAIM_STALE_SECONDS // 3600} h)")


def _library_within(library: str, root: Path) -> Path:
    """The equivalents library: a folder strictly beneath the manifest's folder after links are resolved.
    manifest.library_path has already refused drives, roots, UNC and parent steps on the spelling."""
    base = root.resolve()
    try:
        folder = (base / library).resolve()
    except (OSError, ValueError):
        raise InputError("folder not found") from None
    if folder == base or not folder.is_relative_to(base):
        raise InputError("folder outside allowed folders")
    if not folder.is_dir():
        raise InputError("folder not found")
    return folder


class _Project:
    """State shared by the ordered project steps, including partial runs used by reports."""

    def __init__(self, summary: ProjectSummary) -> None:
        self.summary = summary
        self.config: dict[str, Any] = {}
        self.dest: Path | None = None
        self.claim: Path | None = None  # set once this run owns dest; nothing is written there before
        self.manifest: Path | None = None
        self.extracted: ExtractResult | None = None
        self.interface_run: InterfaceRun | None = None
        self.screens: list[InterfaceResult] = []  # latest interface screens, after any revision re-runs
        self.combined: ChangeResult | None = None
        self.revision_gaps: list[str] = []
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

    def schedule(self) -> None:
        """Turn the manifest's schedule CSV into each dates entry's required-on-site date (the earliest
        need_by among its rows), before any document is read, so leveling and dates read the same date.
        The rows, activity text raw, are saved as schedule.json for the Schedule screen to join by item."""
        if "schedule" not in self.config:
            return  # no schedule: nothing is read or written, and every later call is unchanged
        assert self.dest is not None and self.manifest is not None
        path = resolve_file(self.config["schedule"], (".csv",), within=self.manifest.parent)
        with path.open("rb") as stream:
            # resolve_file followed links, then this opens by name: a link or junction swapped in between would
            # open a file outside the folder. The open file must still be the checked, link-free path.
            opened = os.fstat(stream.fileno())
            try:
                now = path.lstat()
                same = path.resolve() == path and (now.st_dev, now.st_ino) == (opened.st_dev, opened.st_ino)
            except OSError:
                same = False
            if not same:
                raise InputError("schedule file changed while it was being opened; run again")
            body = stream.read(MAX_SIDE_FILE + 1)  # bounded again: the file may have grown since resolve_file
        if len(body) > MAX_SIDE_FILE:
            raise InputError(f"file is larger than {MAX_SIDE_FILE} bytes")
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            raise InputError("schedule must be UTF-8 text") from None
        rows = parse_schedule(text)
        earliest: dict[str, str] = {}
        for row in rows:
            if row["item"] not in earliest or row["need_by"] < earliest[row["item"]]:  # YYYY-MM-DD sorts as dates
                earliest[row["item"]] = row["need_by"]
        entries = [d for d in self.config.get("dates", []) if isinstance(d, dict) and isinstance(d.get("item"), str)]
        for entry in entries:
            item, typed = entry["item"], entry.get("required_on_site")
            if item not in earliest:
                if typed is None:
                    raise InputError(f"dates item '{item}' has no required_on_site and no schedule row")
                continue
            if typed is not None and typed != earliest[item]:
                raise InputError(f"dates item '{item}' types required_on_site {typed}, but the schedule needs it "
                                 f"by {earliest[item]}; keep one of the two")
            entry["required_on_site"] = earliest[item]
        known = {entry["item"] for entry in entries}
        unused = [row["row"] for row in rows if row["item"] not in known]
        (self.dest / "schedule.json").write_text(_json({"rows": rows}), encoding="utf-8")
        self.summary["paths"].append(str(self.dest / "schedule.json"))
        if unused:
            shown = ", ".join(map(str, unused[:20])) + (" ..." if len(unused) > 20 else "")
            self.skip("schedule", "run_project",
                      f"schedule rows {shown} name an item with no dates entry; they set no date")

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
        by_key: dict[str, list[str]] = {}
        for name, package in self.definitions.items():
            key = docs.norm(package["spec_section"])
            if key:
                by_key.setdefault(key, []).append(name)
        for key, names in sorted(by_key.items()):
            if len(names) >= 2:
                self.skip(
                    "routing_shared",
                    "run_project",
                    f"{', '.join(sorted(names))} share spec section '{key}': each is checked against every "
                    "requirement in it. Right for alternate bids for one item; for different units, check "
                    "unit-specific schedule values by hand",
                )
        self.bidding = self.config.get("bids") or {}
        self.bid_name = self.bidding.get("package")
        self.bid_entries = self.bidding.get("bids", [])

    def checks(self) -> None:
        """Read supplier and bid documents concurrently with the manifest context."""
        workers = settings_config.project_concurrency()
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

    def screen_interfaces(self) -> InterfaceRun:
        """Use identical settings for the initial and revised package screens."""
        return check_interfaces(self.screen_records(self.packages), self.links,
                                series_forbidden=self.config.get("series_forbidden", False),
                                iec=self.config.get("iec", False), project=self.config.get("project", ""))

    def interfaces(self) -> None:
        """Screen declared connections, including placeholders for missing ratings."""
        self.links = [
            Link(from_package=p["from"], to_package=p["to"], source="caller") for p in self.config.get("links", [])
        ]
        self.interface_run = self.save(
            "interfaces",
            self.screen_interfaces(),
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
            self.screen_interfaces(),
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
            _finding_ref(f)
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
        original_spec = spec_issue = self.spec["doc"]
        spec_revision = None
        revision_old = original_spec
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
            if (self.bid_name and not entry.get("package") and not revision.error and revision.same_document
                    and (self.same_doc(entry["old"], original_spec) or self.same_doc(entry["old"], spec_issue))):
                revision_old, spec_issue, spec_revision = entry["old"], entry["new"], revision
            if after and (not revision.error):
                self.packages = after
                previous = [r for r in previous if _key(r) in revision.untouched] + revision.rerun
                replaced = True
        if self.bid_name and spec_revision is not None:
            if not self.same_doc(revision_old, original_spec):
                # Chained changes may undo earlier edits. Compare the latest issue to what the bids used.
                spec_revision = check_changes(original_spec, spec_issue, self.revision_findings(original_spec))
            self.revision_gaps = self.spec_revision_gaps(self.bid_name, spec_issue, spec_revision)
        self.screens = self.current_screens(previous) if replaced else previous
        self.combined = _change_report(revisions)
        if self.combined is not None:
            (self.dest / "changes.json").write_text(_json(self.combined), encoding="utf-8")
            self.summary["paths"].append(str(self.dest / "changes.json"))

    def equivalents(self) -> None:
        """Discovery (K1 §3.8): check each library sheet as if it were the package's submittal, against the
        other current packages. Reads project state and writes none; saved as equivalents.json."""
        if "equivalents" not in self.config:
            return
        assert self.manifest is not None
        name, library = self.config["equivalents"]["package"], self.config["equivalents"]["library"]
        if not self.requirements.get(name):
            self.skip("equivalents", "find_equivalents", f"no requirements for package {name}")
            return
        try:
            folder = _library_within(library, self.manifest.parent)
        except InputError as exc:
            self.skip("equivalents", "find_equivalents", str(exc))
            return
        self.save("equivalents", find_equivalents(
            self.requirements[name], str(folder), name, self.definitions[name]["type"],
            connected=[p for p in self.packages if p.package != name], links=self.links,
            series_forbidden=self.config.get("series_forbidden", False), iec=self.config.get("iec", False),
            # Relative to the manifest folder: resolved by the paths.folder context run_project holds.
            exclude_docs=discovery.incumbent_docs(self.config, name)))

    def spec_revision_gaps(self, name: str, doc: str, revision: ChangeResult) -> list[str]:
        """Turn substantive spec edits into review items for bids checked against the original issue."""
        doc_name = docs.doc_name(doc)
        if revision.error or not revision.same_document:
            return [f"spec revision {doc_name} could not be compared with the earlier issue used for the bids"]
        bid_requirements = {req.id: req for req in self.requirements.get(name, [])}
        page_owners: dict[int, set[str]] = {}
        new_pages = {point.id: point.new_page for point in revision.repointed}
        for package, requirements in self.requirements.items():
            for req in requirements:
                page = new_pages.get(req.id)
                if page is not None:
                    page_owners.setdefault(page, set()).add(package)
        gaps: list[str] = []
        for change in revision.changes:
            if change.new is None or change.class_ == "layout":
                continue
            if change.affected_findings:
                # Quote both issues so the reviewer sees the edit itself, not a parameter name.
                old = docs.norm(change.old.text, lower=False)[:140] if change.old else ""
                new = docs.norm(change.new.text, lower=False)[:140]
                edit = f': "{old}" is now "{new}"' if old else f': now "{new}"'
                descriptions = [f"changed {ref}{edit}" for ref in change.affected_findings if ref in bid_requirements]
            elif change.requirement:
                owners = page_owners.get(change.new.page)
                if owners and name not in owners:
                    continue
                action = "added" if change.type == "added" else "changed"
                descriptions = [f'{action} requirement "{docs.norm(change.new.text, lower=False)[:140]}"']
            else:
                continue
            gaps.extend(f"spec revision {doc_name} {item}; bids were checked against the earlier issue"
                        for item in descriptions)
        return gaps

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
                    cite = _price_cite(cite, entry["price"], entry["currency"], total=True)
                except InputError:
                    pass
                price = PackageValue(value=entry["price"], unit=entry["currency"], cite=cite)
            qualifications = _QUALIFICATIONS.validate_python(entry.get("qualifications", []))
            for cite in qualifications:
                cite.doc = resolve_doc(cite.doc)  # The saved bids also go through the independent proof reader.
                cite.verified = False  # Leveling verifies citations independently of the manifest.
            adjustments = _manifest_adjustments(entry, entry["bidder"])
            for adjustment in adjustments:
                adjustment.scope.doc = result.doc
                if adjustment.amount_cite:
                    adjustment.amount_cite.doc = result.doc
            bids.append(Bid(bidder=entry["bidder"], doc=result.doc, price=price, qualifications=qualifications,
                            lead_time=_manifest_lead_time(entry, entry["doc"]), adjustments=adjustments))
        (self.dest / "bids.json").write_text(_json(bids), encoding="utf-8")
        self.summary["paths"].append(str(self.dest / "bids.json"))
        when = self.date_entry(name)
        gaps = self.spec_gaps() + self.revision_gaps
        options: dict[str, Any] = {}
        if "fx_rates" in self.config:
            options["fx_rates"] = [manifest_rate(row) for row in self.config["fx_rates"]]
        if "base_currency" in self.config:
            options["base_currency"] = self.config["base_currency"]
        if "decision_date" in self.config:
            options["decision_date"] = date.fromisoformat(self.config["decision_date"])
        elif options:
            options["decision_date"] = self.today
        if when is not None:
            options.update(required_on_site=date.fromisoformat(when["required_on_site"]),
                           review_days=when.get("review_days", 0), today=self.today)
        return level_bids(self.requirements[name], bids, found, spec_gaps=gaps, trusted=True, **options)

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
                    self.calculate_dates,
                ),
            )

    def calculate_dates(self) -> DateRun:
        items = [self.date_item(row) for row in self.config["dates"]]
        if "offers" not in self.config:
            return date_consequence(items, self.today)

        offers = [manifest_offer(row) for row in self.config["offers"]]
        escaped = _offer_escapes(self.config["offers"])
        ld = manifest_ld(self.config["ld_per_day"]) if "ld_per_day" in self.config else None
        packages = {item.item: item.package or item.item for item in items}
        evidence: recovery.OfferEvidence = {}
        replacements: dict[int, PackageRecord] = {}

        def screen(step: str, changed: dict[str, PackageRecord]) -> InterfaceRun:
            # Parallel fault duty is keyed by the first source, so preserve the original order.
            records = [changed.get(p.package, p) for p in self.screen_records(self.packages)]
            return self.save(step, check_interfaces(records, self.links,
                             series_forbidden=self.config.get("series_forbidden", False),
                             iec=self.config.get("iec", False), project=self.config.get("project", "")))

        for n, offer in enumerate(offers, 1):
            if offer.kind != "substitute" or n in escaped:
                continue
            evidence[n] = ([], [])
            package = packages[offer.item]
            requirements = self.requirements[package]
            if not requirements:
                # A passing interface cannot establish compliance without a package specification.
                offer.substitute_findings = []
                offer.substitute_screens = []
                continue
            offer.substitute_findings = list(dict.fromkeys([*offer.substitute_findings, *(r.id for r in requirements)]))
            doc = self.config["offers"][n - 1]["substitute_doc"]
            originals = [self.spec["doc"]]
            if incumbent := self.definitions[package].get("submittal"):
                originals.append(incumbent)
            for change in self.config.get("changes", []):
                if change.get("package") in (None, package):
                    originals.extend([change["old"], change["new"]])
            try:
                duplicate = _same_document(doc, originals)
            except InputError as exc:
                self.skip(f"recovery_sub_{n}_check", "check_submittal", str(exc))
                continue
            except (OSError, ValueError, RuntimeError):
                self.skip(f"recovery_sub_{n}_check", "check_submittal", "could not verify substitute document identity")
                continue
            if duplicate:
                self.skip(f"recovery_sub_{n}_check", "check_submittal",
                          "substitute document is the incumbent's submittal or the spec")
                continue
            checked = self.save(f"recovery_sub_{n}_check", check_submittal(
                requirements, doc, package, self.definitions[package]["type"]))
            if checked.error is not None or checked.package is None or checked.package.package != package:
                continue
            run = screen(f"recovery_sub_{n}_interfaces", {package: checked.package})
            if run.error is None:
                replacements[n] = checked.package
                rows = _applicable(run.results, self.links, package)
                offer.substitute_screens = list(dict.fromkeys([*offer.substitute_screens, *map(_key, rows)]))
                evidence[n] = (checked.findings, rows)

        def joint(numbers: list[int]) -> str:
            changed = {replacements[n].package: replacements[n] for n in numbers}
            if len(changed) != len(numbers):
                return "multiple substitutes for the same package; compare them by hand"
            run = screen("recovery_joint_interfaces", changed)
            names = " and ".join(offers[n - 1].item for n in numbers)
            if run.error is not None:
                return f"joint screening failed for {names}; compare them by hand"
            for n in numbers:
                rows = _applicable(run.results, self.links, replacements[n].package)
                seen = set()
                for row in rows:
                    key = _key(row)
                    seen.add(key)
                    state = _check_screen(row).state
                    if state != "PASS":
                        return (f"substitutes for {names} pass alone but not together: "
                                f"{key} is {state}; compare them by hand")
                for key in offers[n - 1].substitute_screens:
                    if key not in seen:
                        return (f"substitutes for {names} pass alone but not together: "
                                f"{key} is not screened; compare them by hand")
            return ""

        token = paths.manifest_escapes.set(escaped)
        try:
            return date_consequence(items, self.today, offers, ld_per_day=ld,
                                    offer_evidence=evidence, joint_check=joint)
        finally:
            paths.manifest_escapes.reset(token)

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
        except Exception:
            logging.getLogger(__name__).exception("Contained service error")
            self.summary["steps"].append(
                {"step": "interlock_report", "tool": "to_xlsx", "error": "workbook could not be written"}
            )
        _post_steps(self.dest, self.manifest, self.config, self.summary)

    def digest(self) -> None:
        """Put the results in the reply, read back from the step files as written (what the UI reads),
        so an MCP caller without file access can answer from the reply. Never raises."""
        try:
            paths = [Path(p) for p in self.summary["paths"]]
            # Name order, as runs.load_run reads the folder: later pages (open_items_page) slice the same list.
            steps = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                     for p in sorted(paths, key=lambda p: p.name) if p.suffix == ".json"}
            results = review.agent_results(steps, self.summary.get("project", ""),
                                           [dict(r) for r in self.summary.get("revisions", [])])
            report = next((p.name for p in paths if p.suffix == ".xlsx"), None)  # saved outputs hold no machine paths
            run_ref = _run_reference(self.dest) if self.dest else None
            self.summary["results"] = {**results, "report": report, "run": run_ref}  # type: ignore[typeddict-item]
        except Exception:
            logging.getLogger(__name__).exception("Contained service error")
            self.summary["steps"].append({"step": "results", "tool": "run_project",
                                          "error": "results summary could not be built"})

    def prepare(self, manifest_path: str | Path, out_dir: str | Path, *, require_allowed_manifest: bool = False) -> None:
        """Validate the manifest before any project document is read."""
        dest = resolve_out_dir(out_dir)
        if require_allowed_manifest and paths.refused(manifest_path):  # before resolve() can open it
            raise InputError("manifest outside allowed folders")
        self.manifest = Path(manifest_path).resolve()
        if require_allowed_manifest and not inside(self.manifest, input_roots()):
            raise InputError("manifest outside allowed folders")
        dest.mkdir(parents=True, exist_ok=True)
        self.claim = _claim_folder(dest)  # before self.dest: a run that loses the claim writes nothing
        self.dest = dest
        try:
            self.config = json.loads(self.manifest.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise InputError("manifest file was not found") from None
        except (UnicodeError, json.JSONDecodeError):
            raise InputError("manifest is not UTF-8 JSON") from None
        if not isinstance(self.config, dict):
            self.config = {}
            raise InputError("manifest must be an object")
        _validate_project_manifest(self.config)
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
        if self.claim is None:  # the folder was never this run's (bad path or another run's claim)
            return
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
        except Exception:
            logging.getLogger(__name__).exception("Contained service error")
            self.summary["error"] = "project summary could not be written"
        return


class _RunLookup(BaseModel):
    """Saved-run paging goes through the audited-call wrapper."""
    summary: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    run: RunInfo = Field(exclude=True)


def _runs_root() -> Path:
    return settings_config.runs_dir().resolve()


def _run_reference(folder: Path) -> str | None:
    resolved = folder.resolve()
    root = _runs_root()
    return resolved.relative_to(root).as_posix() if inside(resolved, [root]) else None


def _resolve_saved_run(run: str) -> Path | None:
    if not isinstance(run, str) or not run.strip() or paths.refused(run) or Path(run).is_absolute():
        return None
    root = _runs_root()
    folder = (root / run).resolve()
    if not inside(folder, [root]) or folder == root or not (folder / "summary.json").is_file():
        return None
    return folder


def open_items_page(run: str, offset: int = 0, *, tool: str) -> ProjectSummary:
    """Return one page of review items from a saved run folder, without re-running the project."""
    def action() -> _RunLookup:
        folder = _resolve_saved_run(run)
        info = RunInfo(tool=tool)
        if folder is None:
            missing = _empty_summary() | {"error": "run not found"}
            return _RunLookup(summary=missing, error="run not found", run=info)
        summary, steps, reviews = _load_run(folder)
        prior = summary.get("results") or {}
        results = review.agent_results(
            steps, summary.get("project", ""), [dict(r) for r in summary.get("revisions", [])], offset=offset,
        )
        page = results["open_items"]["items"]
        results["open_items"]["items"] = review.annotate_last_decisions(page, reviews)
        results["report"] = prior.get("report") or next(
            (Path(p).name for p in summary.get("paths", []) if str(p).endswith(".xlsx")), None,
        )
        run_ref = _run_reference(folder)
        results["run"] = run_ref
        body = {**summary, "results": results, "error": summary.get("error")}
        return _RunLookup(summary=body, error=body.get("error"), run=info)

    looked_up = _call(tool, {"run": run, "offset": offset},
                      _RunLookup(run=RunInfo(tool=tool)), action)  # type: ignore[type-var]
    if looked_up.summary:
        return cast(ProjectSummary, looked_up.summary)
    return cast(ProjectSummary, _empty_summary() | {"error": looked_up.error or "run not found"})


def run_project(manifest_path: str | Path, out_dir: str | Path, *, require_allowed_manifest: bool = False) -> ProjectSummary:
    """Run ordered specialist steps and save proof without raising to the caller."""
    started = time.perf_counter()
    summary = _empty_summary()
    project = _Project(summary)
    token = trace_token = None
    try:
        project.prepare(manifest_path, out_dir, require_allowed_manifest=require_allowed_manifest)
        assert project.manifest is not None and project.dest is not None
        token = _folder.set(project.manifest.parent)
        trace_file = project.dest / "trace.jsonl"
        trace_file.write_text("", encoding="utf-8")  # a re-run into the same folder starts a fresh trace
        trace_token = trace.sink.set(trace_file)
        summary["paths"].append(str(trace_file))
        project.schedule()
        project.extract()
        project.checks()
        project.packages_step()
        project.interfaces()
        project.changes()
        project.equivalents()
        project.bids()
        project.dates()
    except Exception as exc:
        logging.getLogger(__name__).exception("Contained service error")
        summary["error"] = _project_reason(exc)
    finally:
        if project.dest is not None:
            project.proof()
            project.digest()
        if token is not None:
            _folder.reset(token)
        if trace_token is not None:
            trace.sink.reset(trace_token)
    try:
        project.finish(manifest_path, out_dir, started)
    finally:
        if project.claim is not None:
            project.claim.unlink(missing_ok=True)
    return summary


MAX_LISTED = 200  # Limit: one folder, no recursion; a project folder rarely holds more PDFs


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


class _Listing(BaseModel):
    """DocumentList with a run record, so list_documents goes through the audited-call wrapper."""
    folder: str
    documents: list[ListedDocument] = Field(default_factory=list)
    more: int = 0
    error: str | None = None
    run: RunInfo = Field(default_factory=lambda: RunInfo(tool="list_documents"), exclude=True)


def list_documents(folder: str) -> DocumentList:
    """The PDFs in one allowed folder, so an agent can map "the supplier's data sheet" to a file.
    Never raises: an unreadable PDF is listed with 0 pages and the reason as its title."""
    def action() -> _Listing:
        if not isinstance(folder, str) or not folder.strip() or paths.refused(folder):
            raise InputError("folder outside allowed folders")
        try:
            path = Path(folder)
            resolved = (path if path.is_absolute() else Path.cwd() / path).resolve()
            if not inside(resolved, input_roots()):
                raise InputError("folder outside allowed folders")
            if not resolved.is_dir():
                raise InputError("folder not found")
            pdfs = sorted(p for p in resolved.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
        except OSError as exc:
            raise InputError("document folder could not be read") from exc
        out = _Listing(folder=str(resolved), more=max(0, len(pdfs) - MAX_LISTED))
        for pdf in pdfs[:MAX_LISTED]:
            try:
                pages = docs.load(pdf)
                title = next((line.strip() for line in "\n".join(pages[:1]).splitlines() if line.strip()), "")
                out.documents.append({"name": pdf.name, "path": str(pdf), "pages": len(pages),
                                      "empty_pages": docs.empty_pages(pages), "title": title[:120]})
            except Exception:
                logging.getLogger(__name__).exception("Contained service error")
                out.documents.append({"name": pdf.name, "path": str(pdf), "pages": 0, "empty_pages": [],
                                      "title": "could not be read as a PDF"})
        return out

    # The audit uses _Listing.run internally while hashing the existing public listing fields.
    audited = _call("list_documents", {"folder": str(folder)}, _Listing(folder=str(folder)), action)  # type: ignore[type-var]
    return {"folder": audited.folder, "documents": audited.documents, "more": audited.more, "error": audited.error}


def check_documents(spec: str, packages: list[DocumentPackage], links: list[PackageLink] | None = None,
                    spec_first_page: int | None = None, spec_last_page: int | None = None,
                    project: str = "") -> ProjectSummary:
    """Run a project from PDFs: build and validate the manifest in code (as the UI's New project does),
    save it beside the run as project.json, and run it. Documents must be in allowed folders."""
    started = time.perf_counter()
    failed = _empty_summary()
    try:
        manifest = build_manifest(spec, packages, links, spec_first_page, spec_last_page, project)
        name = slug(manifest["project"])
        runs = settings_config.runs_dir()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest, n = runs / f"{name}-{stamp}", 1
        while True:  # two calls in one second, from any process, get two folders
            try:
                dest.mkdir(parents=True)
                break
            except FileExistsError:
                n += 1
                dest = runs / f"{name}-{stamp}-{n}"
        manifest_path = dest / "project.json"  # kept so the run can be reproduced with run_project
        write_manifest(manifest_path, manifest)
    except (InputError, OSError) as exc:
        failed["error"] = _plain(str(exc)) if isinstance(exc, InputError) else "run folder could not be created"
        failed["seconds"] = time.perf_counter() - started
        return failed
    return run_project(manifest_path, dest)

def _empty_summary() -> ProjectSummary:
    """Fresh project accounting for both project entry points."""
    return {"paths": [], "steps": [], "counts": {}, "cost_usd": 0.0, "cost_known": True,
            "seconds": 0.0, "error": None}

def _finding_ref(finding: Finding) -> dict[str, Any]:
    """Pass only the evidence fields consumed by change rules."""
    assert finding.evidence is not None
    return {"id": finding.requirement_id, "page": finding.evidence.page, "quote": finding.evidence.quote}

def _study_request(results: list[InterfaceResult], project: str) -> str | None:
    """Draft a request only when a screen calls for investigation."""
    from interlock.export import study_update_request
    return study_update_request(results, project) if any(r.state == "INVESTIGATE" for r in results) else None
