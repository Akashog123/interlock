"""Typed MCP tools and the interlock command line, both backed by service."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from mcp.server import MCPServer

from interlock import service
from interlock.schema import (
    Bid,
    ChangeResult,
    DateItem,
    DateRun,
    ExtractResult,
    Finding,
    InterfaceResult,
    InterfaceRun,
    LevelResult,
    Link,
    PackageRecord,
    Requirement,
    SubmittalResult,
)

mcp = MCPServer("Interlock", instructions="Procurement screening with verified page evidence. Refer open items to a person.")


@mcp.tool()
def extract_requirements(doc: str, first_page: int | None = None, last_page: int | None = None) -> ExtractResult:
    """Extract requirements and coverage from a spec path/id and optional 1-based range.

    Inspect needs_human and error, then send requirements to check_submittal.
    """
    return service.extract(doc, first_page, last_page)


@mcp.tool()
def check_submittal(requirements: list[Requirement], doc: str, package: str, package_type: str) -> SubmittalResult:
    """Check a supplier path/id against extracted requirements for a named package/type.

    Return cited findings and package ratings; next pass connected packages to check_interfaces.
    """
    return service.check_submittal(requirements, doc, package, package_type)


@mcp.tool()
def build_package(doc: str, package: str, package_type: str, supplier_doc: bool = True) -> SubmittalResult:
    """Build cited ratings from a document; use supplier_doc=False for a spec baseline.

    Return package, needs_human, run and error in SubmittalResult. Next call check_interfaces.
    """
    return service.build_package_result(doc, package, package_type, supplier_doc)


@mcp.tool()
def check_interfaces(packages: list[PackageRecord], links: list[Link], utility: PackageRecord | None = None,
                     series_forbidden: bool = False, iec: bool = False, project: str = "") -> InterfaceRun:
    """Screen connected package ratings with optional utility and specification settings.

    Return deterministic screens and a study request for INVESTIGATE. Ask a person to review open items;
    use check_changes when a replacement arrives.
    """
    return service.check_interfaces(packages, links, utility, series_forbidden, iec, project)


@mcp.tool()
def check_changes(old_doc: str, new_doc: str, findings: list[dict] | None = None,
                  old_packages: list[PackageRecord] | None = None, new_packages: list[PackageRecord] | None = None,
                  links: list[Link] | None = None, previous: list[InterfaceResult] | None = None) -> ChangeResult:
    """Compare versions, repoint {id,page,quote} findings and rerun affected package rules.

    Provide both package snapshots and previous screens to prove untouched checks. Review stale
    findings with a person, then call date_consequence for rework timing.
    """
    return service.check_changes(old_doc, new_doc, findings, old_packages, new_packages, links, previous)


@mcp.tool()
def level_bids(requirements: list[Requirement], bids: list[Bid], findings_by_bidder: dict[str, list[Finding]]) -> LevelResult:
    """Compare checked bids with cited prices and findings keyed by bidder.

    Return comparison rows and an award recommendation or human handoff. Resolve open items before award.
    """
    return service.level_bids(requirements, bids, findings_by_bidder)


@mcp.tool()
def date_consequence(items: list[DateItem], today: date | None = None) -> DateRun:
    """Calculate order-by and spare-day ranges from required dates, lead times and review days.

    Return calendar results or a structured error. Use the ranges to prioritize human review.
    """
    return service.date_consequence(items, today)


@mcp.tool()
def run_project(manifest_path: str, out_dir: str) -> dict[str, object]:
    """Run a JSON project manifest and save step JSON, Excel and summary to out_dir.

    Return written paths, counts, cost, seconds and error. Inspect saved open items with a person next.
    """
    return service.run_project(manifest_path, out_dir)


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
    args = parser.parse_args(argv)
    try:
        if args.command == "serve":
            if args.http:
                mcp.run(transport="streamable-http", host=args.host, port=args.port)
            else:
                mcp.run(transport="stdio")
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
            result = service.run_project(args.manifest, args.out)
            print(json.dumps(result, indent=2))
            return 2 if result["error"] else 0
        try:
            from eval.reverify import reverify
        except ImportError:
            print("reverify is unavailable: run from the repository containing eval/reverify.py")
            return 2
        result = reverify(args.directory)
        print(result["summary"])
        return 2 if result["failures"] else 0
    except Exception as exc:  # noqa: BLE001 - CLI errors have a consistent exit code
        print(f"command error ({type(exc).__name__})")
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())
