"""MCP and CLI entry points sharing the audited service tools.

Typed MCP tools and the interlock command line, both backed by service."""
from __future__ import annotations

import argparse
import json
import logging
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BeforeValidator, Field

from interlock import config as settings_config
from interlock import review, service
from interlock.schema import (
    Bid,
    ChangeResult,
    DateItem,
    DateRun,
    EquivalentsResult,
    ExtractResult,
    Finding,
    FxRate,
    InterfaceResult,
    InterfaceRun,
    LeadTime,
    LeadTimeRun,
    LevelResult,
    Link,
    PackageRecord,
    PackageValue,
    RecoveryOffer,
    Requirement,
    SubmittalResult,
)

mcp = MCPServer("Interlock", instructions="Procurement screening with verified page evidence. Refer open items to a person.")


@mcp.tool()
def extract_requirements(doc: str, first_page: int | None = None, last_page: int | None = None) -> ExtractResult:
    """Turn a buyer's specification into a checkable requirement list.

    Input: doc (PDF path inside the allowed folders, or a document id) and an optional 1-based
    page range covering the equipment sections. Output: requirements, each with the exact quote
    and page it came from (re-verified by code), numeric ones with operator, value and unit;
    coverage "N of N text units accounted for"; needs_human lines for anything unreadable.
    Next: pass the requirements for one package to check_submittal.
    """
    return service.extract(doc, first_page, last_page)


@mcp.tool()
def check_submittal(requirements: list[Requirement], doc: str, package: str, package_type: str) -> SubmittalResult:
    """Check one supplier document against the requirements for one package.

    Input: requirements (from extract_requirements, filtered to the package), doc (the supplier
    submittal, data sheet or bid), package name (e.g. "t1") and package_type (transformer,
    switchboard, switchgear, panelboard, ups, chiller, feeder, generator, utility, other).
    Output: one finding per requirement - complies, deviates, missing or needs_human - with the
    supplier's quote and page; numbers are compared in code, never by the model. Also returns the
    package's cited ratings (kVA, voltage, impedance, short-circuit rating, ...).
    Next: send the package ratings of connected packages to check_interfaces.
    """
    return service.check_submittal(requirements, doc, package, package_type)


@mcp.tool()
def build_package(doc: str, package: str, package_type: str, supplier_doc: bool = True,
                  first_page: int | None = None, last_page: int | None = None) -> SubmittalResult:
    """Read one document's cited ratings for a package without checking requirements.

    Use supplier_doc=False to take the approved-design values from the specification itself,
    with first_page/last_page set to its equipment sections so other sections are not read.
    Output: SubmittalResult whose `package` holds only values whose quotes were verified on the
    page; anything not found or ambiguous is listed in needs_human. Next: check_interfaces.
    """
    return service.build_package_result(doc, package, package_type, supplier_doc, first_page, last_page)


@mcp.tool()
def check_interfaces(packages: list[PackageRecord], links: list[Link], utility: PackageRecord | None = None,
                     series_forbidden: bool = False, iec: bool = False, project: str = "") -> InterfaceRun:
    """Check whether packages bought separately fit together (cross-package screen).

    Input: package records (from check_submittal or build_package) and links saying which
    package feeds which. Seven rules: transformer fault current vs board short-circuit rating,
    voltage/phase/frequency match, transformer secondary protection, UPS bypass limits, chiller
    feeder, generator to transfer switch ratings, and equipment ground-fault protection.
    Each result is PASS (with margin), INVESTIGATE (an assumption the design relied on
    no longer holds) or INDETERMINATE (input or link missing; `needs` says what). Every input is
    quoted with its page, the arithmetic is shown and assumptions are listed. There is no FAIL:
    this is a screen, not a fault study. With any INVESTIGATE, study_update_request holds a draft
    message for the engineer. Next: a person reviews INVESTIGATE; on a new revision call
    check_changes.
    """
    return service.check_interfaces(packages, links, utility, series_forbidden, iec, project)


@mcp.tool()
def find_equivalents(requirements: list[Requirement], library: str, package: str, package_type: str,
                     connected: list[PackageRecord] | None = None, links: list[Link] | None = None,
                     utility: PackageRecord | None = None, series_forbidden: bool = False, iec: bool = False,
                     exclude_docs: list[str] | None = None) -> EquivalentsResult:
    """Look for an equivalent unit in a library of data sheets for one package (e.g. a late transformer).

    Input: the package's requirements (from extract_requirements), library (a folder inside the allowed
    folders holding library.json), the package name and type, the connected packages' records and the
    declared links (as for check_interfaces), and exclude_docs (the package's submittal, the old and new
    documents of its changes, and the spec and its revisions, as listed in the project manifest; required: without them
    no sheet is `supported`, so the incumbent is never offered as itself; trusted: naming any document
    other than the spec or a spec revision lifts the guard).
    Each sheet of the same type is checked alone, as check_submittal and check_interfaces would, and
    is `supported` only when every requirement complies with a verified quote and every screen on a
    declared link to the package is PASS; `falls_short` names the deviation or INVESTIGATE screen;
    anything else is `needs_human` with its blockers. SAMPLE sheets are marked sample. A supported sheet
    is a candidate for an engineer, not an approval. Next: a person reviews the ranked candidates.
    """
    return service.find_equivalents(requirements, library, package, package_type, connected, links, utility,
                                    series_forbidden, iec, exclude_docs)


@mcp.tool()
def check_changes(old_doc: str, new_doc: str, findings: Annotated[list[Finding] | None, BeforeValidator(service.change_findings)] = None,
                  old_packages: list[PackageRecord] | None = None, new_packages: list[PackageRecord] | None = None,
                  links: list[Link] | None = None, previous: list[InterfaceResult] | None = None,
                  series_forbidden: bool | None = None, iec: bool | None = None,
                  utility: PackageRecord | None = None, project: str = "") -> ChangeResult:
    """Find what a reissue, addendum or new submittal changed, and what that breaks.

    Input: old_doc and new_doc; optional earlier Finding objects (their evidence supplies the quote); optional old and
    new package snapshots plus previous interface results. Output: changed sentences (layout,
    value or wording, each with both pages), earlier findings re-pointed, moved or stale, and
    only the interface checks touched by a changed value re-run; the rest are listed as untouched.
    With any re-run INVESTIGATE, study_update_request returns a draft message for the engineer,
    titled with the optional project name.
    Unrelated documents and instruction-style addenda get no text diff (handed to a person), but
    new package snapshots are still screened. series_forbidden, iec and utility default to what the
    previous results show (as given to check_interfaces). Next: date_consequence for any rework.
    """
    return service.check_changes(old_doc, new_doc, findings, old_packages, new_packages, links, previous,
                                 series_forbidden, iec, utility, project)


@mcp.tool()
def level_bids(requirements: list[Requirement], bids: list[Bid], findings_by_bidder: dict[str, list[Finding]],
               required_on_site: date | None = None, review_days: int = 0, today: date | None = None,
               spec_gaps: list[str] | None = None, fx_rates: list[FxRate] | None = None,
               decision_date: date | None = None, base_currency: str | None = None) -> LevelResult:
    """Line up bids for one package against the same requirement list and recommend an award.

    Input: requirements, bids (bidder, doc, cited price, cited qualifications/exclusions, optional
    cited lead time with the event it counts from) and the check_submittal findings per bidder.
    With required_on_site, each bid with a lead time gets a delivery row (order-by range, state,
    drivers), and a bid without a verified lead time cannot be awarded. Output: a requirement x
    bidder table, gaps no bidder meets, delivery rows, and an award: "recommend" the lowest-priced
    eligible bid when it is on track; "needs_human" when the cheapest eligible bid would be late
    and a dearer one would not (both options are listed), or when any other item is open.
    Findings are decided again in code from their evidence. Pass extract_requirements' needs_human
    lines as spec_gaps: while any are open, the award is needs_human with the lowest eligible bid named.
    Bids in different currencies go to a person unless fx_rates and base_currency are given: each rate
    needs a quote that prints it or a named approver and date, dated within 7 days of decision_date;
    every converted total shows its calculation.
    """
    return service.level_bids(requirements, bids, findings_by_bidder, required_on_site, review_days, today,
                              spec_gaps, fx_rates=fx_rates, decision_date=decision_date,
                              base_currency=base_currency)


@mcp.tool()
def date_consequence(items: list[DateItem], today: date | None = None, offers: list[RecoveryOffer] | None = None,
                     findings: list[Finding] | None = None, screens: list[InterfaceResult] | None = None,
                     ld_per_day: PackageValue | None = None) -> DateRun:
    """Find the long-lead items that will hold up the project, rank them and say what to do.

    Input: items with required-on-site date, cited lead time as a min-max range in weeks and the
    event it counts from (approval or order; unknown counts from approval), the review period, and
    the package's open findings (requirement ids not yet complying, from check_submittal). Open
    findings add revise-and-resubmit rounds. Output per item: approve-by and submit-by dates,
    order-by and spare-day ranges, state on_track, at_risk or past_order_by, the drivers with their
    days, one action sentence, and a rank (1 = most urgent). It does not predict lead times.
    With offers (expedite, substitute, resequence, air freight) the buyer already holds, `recovery` picks
    the lowest quoted or approved premiums that bring every late item back on time: each offer needs a
    quoted lead time; a substitute must comply with the findings and PASS the screens it names. An
    unpriced offer that would work, or an estimate, sends the plan to a person, and a plan that costs
    money waits for whoever made the offer to confirm the whole price. ld_per_day, a quoted
    liquidated-damages clause, adds a premium-against-damages line for each quoted pick only when its
    quote is one plain daily rate, the whole line on its page; otherwise the plan says why it made none.
    """
    return service.date_consequence(items, today, offers, findings, screens, ld_per_day)


@mcp.tool()
def estimate_lead_time(package: PackageRecord, quote: LeadTime | None = None,
                       supply: Literal["stock", "custom", "unknown"] = "unknown",
                       required_on_site: date | None = None, review_days: int = 0,
                       today: date | None = None) -> LeadTimeRun:
    """Check a supplier quote or estimate weeks from matching published sources up to 365 days old.

    Supply a cited package and optionally a required-on-site date for date_consequence.
    Only a verified supplier quote is firm. Published estimates cannot qualify recovery offers.
    Check that low-voltage evidence describes the equipment itself, not a secondary or control circuit.
    """
    return service.estimate_lead_time(package, quote, supply, required_on_site, review_days, today)


@mcp.tool()
def run_project(manifest_path: str = "", out_dir: str = "", offset: Annotated[int, Field(ge=0)] = 0,
                run: str = "") -> service.ProjectSummary:
    """Run a whole project from a JSON manifest: extract, check every submittal, screen interfaces,
    process revisions, level bids, compute dates, and write each step's JSON plus an Excel report.

    out_dir must be inside the runs folder. Output: written paths, counts, cost in USD, seconds,
    error, and `results`, so you can answer without opening any file: every interface screen with
    confidence, arithmetic and quoted inputs, the drafted study-update request, compliance counts
    per document, up to 25 items that need a person starting at `offset`, the award and the order dates.
    `results.run` names the saved folder (relative to the runs root) for paging without a re-run.
    For the next page, call the same tool with `run=results.run` and `offset=results.open_items.next_offset`
    when it is not null (otherwise repeat with `offset` only for a fresh run).
    Report states
    as written (INVESTIGATE, INDETERMINATE, deviates); a person decides. For a buyer's PDFs with no
    manifest, use check_documents.
    """
    if run:
        return service.open_items_page(run, offset, tool="run_project")
    with review.open_items_page(offset):
        return service.run_project(manifest_path, out_dir, require_allowed_manifest=True)


@mcp.tool()
def list_documents(folder: str) -> service.DocumentList:
    """List the PDFs in one folder (only folders Interlock may read): file name, full path, page count,
    pages with no text layer, and each document's first line. Use it to find which file is the
    buyer's spec and which is each supplier's submittal or data sheet before calling check_documents.
    """
    return service.list_documents(folder)


@mcp.tool()
def check_documents(spec: str = "", packages: list[service.DocumentPackage] | None = None,
                    links: list[service.PackageLink] | None = None, spec_first_page: int | None = None,
                    spec_last_page: int | None = None, project: str = "",
                    offset: Annotated[int, Field(ge=0)] = 0, run: str = "") -> service.ProjectSummary:
    """Check a buyer's PDFs as one project, with no manifest to write: the spec (and the page range
    of the sections that apply), one entry per package {name, type, submittal (a PDF path, optional:
    without one the package's values come from the spec)}, and links {from_package, to_package} for
    packages that connect electrically (e.g. transformer -> switchboard). Pass links only where the
    user or the documents say the packages connect; a guessed link is a guessed screen.

    Types: transformer, switchboard, switchgear, panelboard, ups, chiller, generator, ats, feeder,
    utility, other.
    Reply: the same as run_project, including `results` (screens, compliance per document, items that
    need a person with both quotes and pages, award, dates). The run and its manifest are saved
    under the runs folder, so a person can open it in the review UI. For the next page of open items,
    call the same tool with `run=results.run` and `offset=results.open_items.next_offset` when it is
    not null.
    """
    if run:
        return service.open_items_page(run, offset, tool="check_documents")
    with review.open_items_page(offset):
        return service.check_documents(spec, packages or [], links, spec_first_page, spec_last_page, project)


def cli(argv: list[str] | None = None) -> int:
    """Run the console entry point; tool errors exit 2 without provider details."""
    parser = argparse.ArgumentParser(prog="interlock")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Serve MCP over stdio or streamable HTTP")
    serve.add_argument("--http", action="store_true")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--host", default="127.0.0.1")
    extract = commands.add_parser("extract", help="Extract cited spec requirements")
    extract.add_argument("doc")
    extract.add_argument("--pages", help="Inclusive 1-based range, such as 85-93")
    extract.add_argument("--out", type=Path)
    run = commands.add_parser("run", help="Run a project manifest")
    run.add_argument("manifest", type=Path)
    run.add_argument("--out", type=Path, required=True)
    reverify = commands.add_parser("reverify", help="Recheck saved page evidence")
    reverify.add_argument("directory", type=Path)
    commands.add_parser("models", help="Show provider/model and whether a key is configured")
    ui = commands.add_parser("ui", help="Serve the review UI and its API on this machine")
    ui.add_argument("--port", type=int, default=8770)
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--allow", action="append", default=[], type=Path,
                    help="Another folder whose documents the UI may show (repeatable). examples/ is always allowed.")
    args = parser.parse_args(argv)
    # Keep the CLI output to results; request lines from the HTTP client are noise here.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        if args.command == "serve":
            if args.http:
                # The SDK only supplies local defaults when the bind host is loopback.
                hosts = [f"{host}:{args.port}" for host in ("localhost", "127.0.0.1", "[::1]")]
                security = None if args.host in ("localhost", "127.0.0.1", "::1") else TransportSecuritySettings(
                    enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                    allowed_origins=[f"http://{host}" for host in hosts],
                )
                mcp.run(transport="streamable-http", host=args.host, port=args.port, transport_security=security)
            else:
                mcp.run(transport="stdio")
            return 0
        if args.command == "ui":

            import uvicorn

            from interlock import api

            allowed = [str(api.ROOT / "examples"), *map(str, args.allow)]
            settings_config.allow(allowed)
            moved = api.sweep_uploads()
            if moved:
                print(f"Moved {moved} upload folder(s) unused for {api.STALE_UPLOAD_DAYS} days to data/trash/")
            print(f"Interlock UI on http://{args.host}:{args.port}")
            uvicorn.run(api.create_app(args.host), host=args.host, port=args.port, log_level="warning")
            return 0
        if args.command == "models":
            model = service.LLM()
            print(f"provider={service._plain(model.provider)} model={service._plain(model.model or '(unset)')} "
                  f"key_set={'yes' if model.api_key else 'no'}")
            return 0
        if args.command == "extract":
            first = last = None
            if args.pages:
                try:
                    first, last = map(int, args.pages.split("-"))
                except ValueError:
                    parser.error("--pages must be FIRST-LAST")
            result = service.extract(args.doc, first, last)
            text = result.model_dump_json(indent=2, by_alias=True)
            if args.out:
                args.out.write_text(text, encoding="utf-8")
            else:
                print(text)
            return 2 if result.error else 0
        if args.command == "run":
            summary = service.run_project(args.manifest, args.out)
            print(json.dumps(summary, indent=2))
            return 2 if summary["error"] else 0
        from interlock.reverify import reverify as verify_run
        proof = verify_run(args.directory)
        print(proof["summary"])
        return 2 if proof["failures"] else 0
    except Exception as exc:
        logging.getLogger(__name__).exception("CLI command could not finish")
        print(f"command error ({type(exc).__name__})")
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
