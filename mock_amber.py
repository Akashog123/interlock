"""An official MCP stdio client: python mock_amber.py examples/demo/project.json."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from interlock.docs import doc_name, norm
from interlock.llm import LLM
from interlock.schema import (
    ChangeResult,
    DateItem,
    DateRun,
    ExtractResult,
    InterfaceRun,
    LevelResult,
    SubmittalResult,
)
from scripts.replay_demo import CACHE, ROOT, recording_settings


def narrate(name: str, result: dict, requirements: list[dict] = (), project: str = "") -> list[str]:
    """Describe saved tool results without model calls, side effects or local document paths."""
    def cite(item: dict | None) -> str:
        if not item or not item.get("verified"):
            return "needs verified quote"
        return f'{doc_name(item["doc"])} page {item["page"]}: "{item["quote"]}"'

    def screen(item: dict) -> str:
        return (f'{item["rule"]}:{item["from_package"]}->{item["to_package"]} {item["state"]}; '
                f'result {item.get("result")} vs limit {item.get("limit")}; margin {item.get("margin_pct")} %')

    if result.get("error"):
        lines = [f"{name}: {result['error']} (page unavailable)"]
    elif name == "extract_requirements":
        lines = [f'{name}: {len(result["requirements"])} requirements']
    elif name == "build_package":
        package = result.get("package") or {}
        values = [v for v in package.get("values", {}).values() if v]
        lines = [f'{name}: {package.get("package", doc_name(result["doc"]))}: {len(values)} ratings']
    elif name == "check_submittal":
        findings = result.get("findings", [])
        counts = Counter(f["verdict"] for f in findings)
        package = (result.get("package") or {}).get("package", doc_name(result["doc"]))
        lines = [f'{name}: {package} ({doc_name(result["doc"])}): '
                 + ", ".join(f"{verdict}={counts[verdict]}" for verdict in ("complies", "deviates", "missing", "needs_human"))]
        by_id = {r["id"]: r for r in requirements}
        for finding in findings:
            if finding["verdict"] == "deviates":
                lines.append(f'  deviates {finding["requirement_id"]}: requirement '
                             + cite(by_id.get(finding["requirement_id"])) + "; supplier " + cite(finding.get("evidence")))
    elif name == "check_interfaces":
        lines = [f"{name}: " + screen(item) for item in result["results"]] or [f"{name}: no screens"]
    elif name == "check_changes":
        classes = Counter(c["class"] for c in result["changes"])
        statuses = Counter(r["status"] for r in result["repointed"])
        lines = [f'{name}: changes ' + ", ".join(f"{key}={classes[key]}" for key in ("layout", "value", "wording"))
                 + f'; findings stale={statuses["stale"]}, moved={statuses["moved"]}; '
                 + "reran " + (", ".join(f'{r["rule"]}:{r["from_package"]}->{r["to_package"]}' for r in result["rerun"]) or "none")
                 + "; proved untouched " + (", ".join(result["untouched"]) or "none")]
        if result.get("needs_human"):
            lines[0] += "; " + "; ".join(result["needs_human"])
        for item in result["rerun"]:
            lines.append("  rerun " + screen(item))
            if item["state"] == "INVESTIGATE":
                # Several ratings can come from each document; retain every input quote.
                lines.append("  inputs: " + "; ".join(cite(i["cite"]) for i in item["inputs"]))
                lines.append("  calc: " + item["calc"])
        lines.extend("  study request: " + line for line in (result.get("study_update_request") or "").splitlines())
    elif name == "level_bids":
        award = result.get("award") or {}
        lines = [f'{name}: award {award.get("state", "needs_human")}; bidder {award.get("bidder") or "undecided"}']
        lines.extend("  " + reason for reason in dict.fromkeys([*award.get("reasons", []), *award.get("open_items", [])]))
        lines.extend(f'  delivery {r["item"]}: {r["state"]}; spare days {r["spare_days_min"]} to {r["spare_days_max"]}'
                     for r in result.get("delivery", []))
    else:
        ranked = sorted(result["results"], key=lambda r: r.get("rank") or len(result["results"]) + 1)
        lines = [f'{name}: {r["item"]}: {r["state"]}; spare days {r["spare_days_min"]} to {r["spare_days_max"]}'
                 + (f'; {r["action"]}' if r.get("action") else "") for r in ranked] or [f"{name}: no dated items"]

    def display(line: str) -> str:
        line = re.sub(r'(?:[A-Za-z]:[\\/]|\\\\|/)[^\r\n"<>]*?\.(?:pdf|json)\b',
                      lambda match: doc_name(match[0]), line, flags=re.IGNORECASE)
        if re.search(r"\b(unsafe|fails|violation|non-compliant)\b", line, re.IGNORECASE):
            return "needs_human: wording withheld; review the original source"
        return line

    return [display(line) for line in lines]


def _line(name: str, result: dict, requirements: list[dict] = (), project: str = "") -> None:
    """Print the pure narration at the CLI boundary."""
    print("\n".join(narrate(name, result, requirements, project)))


async def run(manifest_path: Path) -> int:
    """Drive the same individual tools Amber uses; no project-run shortcut."""
    manifest_path = manifest_path.resolve()
    config = json.loads(manifest_path.read_text(encoding="utf-8"))
    env = dict(os.environ)
    if manifest_path == (ROOT / "examples" / "demo" / "project.json").resolve():
        model = LLM()
        custom_replay = model.settings.get("INTERLOCK_CACHE") and (
            model.model or model.settings.get("INTERLOCK_OFFLINE") == "1")
        if not model.api_key and not custom_replay:
            cache = ROOT / CACHE
            metadata = json.loads((cache / "RECORDING.json").read_text(encoding="utf-8"))
            env.update(recording_settings(cache, metadata))
            print(f"Offline demo: model answers are replayed from the shipped recording ({metadata['model']}).",
                  flush=True)
    roots = [env.get("INTERLOCK_ALLOWED_DIRS", ""), str(manifest_path.parent)]
    env["INTERLOCK_ALLOWED_DIRS"] = os.pathsep.join(p for p in roots if p)

    def doc(value: str) -> str:
        path = Path(value)
        return str((manifest_path.parent / path).resolve()) if path.suffix or len(path.parts) > 1 else value

    params = StdioServerParameters(command=sys.executable, args=["-m", "interlock.server", "serve"], env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        listed = await session.list_tools()
        print("tools: " + ", ".join(tool.name for tool in listed.tools))
        had_error = False
        all_requirements = []

        async def call(name: str, arguments: dict, shape: type) -> dict:
            nonlocal had_error
            reply = await session.call_tool(name, arguments)
            if reply.is_error or reply.structured_content is None:
                raise ValueError(f"{name}: no structured result")
            result = shape.model_validate(reply.structured_content).model_dump(mode="json", by_alias=True)
            _line(name, result, all_requirements, config.get("project", ""))
            if result.get("error"):
                had_error = True
            return result

        spec = config["spec"]
        extracted = await call("extract_requirements", {**spec, "doc": doc(spec["doc"])}, ExtractResult)
        if extracted.get("error"):
            return 2
        all_requirements = extracted["requirements"]
        spec_gaps = [*extracted["needs_human"],
                     *(f"text unit {unit} was not accounted for" for unit in extracted["coverage"]["unaccounted"])]
        definitions = {p["name"]: p for p in config.get("packages", [])}
        requirements = {name: [r for r in all_requirements if norm(entry["spec_section"]) and
                              norm(entry["spec_section"]) in norm(r["package"])] for name, entry in definitions.items()}
        baseline = {}
        for name, entry in definitions.items():
            result = await call("build_package", {"doc": doc(spec["doc"]), "package": name,
                                "package_type": entry["type"], "supplier_doc": False}, SubmittalResult)
            baseline[name] = result["package"]
        current, checked = dict(baseline), []
        latest: dict[str, dict] = {}  # each package's newest submittal check: its open findings drive the dates
        for name, entry in definitions.items():
            if entry.get("submittal"):
                if not requirements[name]:
                    print(f"check_submittal: skipped; no requirements for package {name}")
                    current[name] = None
                    continue
                result = await call("check_submittal", {"requirements": requirements[name], "doc": doc(entry["submittal"]),
                                    "package": name, "package_type": entry["type"]}, SubmittalResult)
                current[name] = result["package"]
                checked.append(result)
                latest[name] = result
        links = [{"from_package": p["from"], "to_package": p["to"], "source": "caller"} for p in config.get("links", [])]
        def screen_records(records: dict) -> list[dict]:
            """Retain declared pairs with empty ratings when a supplier check has no record."""
            return [records.get(name) or {"package": name, "type": entry["type"], "doc": doc(spec["doc"]), "values": {}}
                    for name, entry in definitions.items()]

        screens = await call("check_interfaces", {"packages": screen_records(current), "links": links,
                             "series_forbidden": config.get("series_forbidden", False), "iec": config.get("iec", False),
                             "project": config.get("project", "")}, InterfaceRun)
        previous = screens["results"]
        for entry in config.get("changes", []):
            after = dict(current)
            if entry.get("package"):
                name = entry["package"]
                if not requirements.get(name):
                    print(f"check_changes: skipped; no requirements for package {name}")
                    continue
                result = await call("check_submittal", {"requirements": requirements[name], "doc": doc(entry["new"]), "package": name,
                                    "package_type": definitions[name]["type"]}, SubmittalResult)
                checked.append(result)
                if result.get("error") or not result["package"]:
                    print(f"check_changes: skipped; new package record is missing for {name}")
                    continue
                after[name] = result["package"]
                latest[name] = result
            findings = [{"id": f["requirement_id"], "page": f["evidence"]["page"], "quote": f["evidence"]["quote"]}
                        for result in checked if result["doc"] == doc(entry["old"])
                        for f in result["findings"] if f.get("evidence")]
            if doc(entry["old"]) == doc(spec["doc"]):
                findings = [{"id": r["id"], "page": r["page"], "quote": r["quote"]} for r in all_requirements]
            result = await call("check_changes", {"old_doc": doc(entry["old"]), "new_doc": doc(entry["new"]),
                                "findings": findings, "old_packages": screen_records(current), "new_packages": screen_records(after),
                                "links": links, "previous": previous, "project": config.get("project", "")}, ChangeResult)
            if not result.get("error") and result["same_document"] and not result["addendum_like"]:
                current = after
                previous = [r for r in previous if f"{r['rule']}:{r['from_package']}->{r['to_package']}" in result["untouched"]]
                previous += result["rerun"]
        dated = {d.get("package", d["item"]): d for d in config.get("dates", [])}

        def quoted(entry: dict, prefix: str, default: str | None) -> dict | None:
            """A cite from manifest keys <prefix>_doc/_page/_quote; the server verifies it."""
            source = entry.get(f"{prefix}_doc") or default
            if source is None or f"{prefix}_page" not in entry or f"{prefix}_quote" not in entry:
                return None
            return {"doc": doc(source), "page": entry[f"{prefix}_page"], "quote": entry[f"{prefix}_quote"]}

        bidding = config.get("bids")
        if bidding:
            name = bidding["package"]
            if not requirements.get(name):
                print(f"level_bids: skipped; no requirements for package {name}")
            else:
                bids, found = [], {}
                bid_error = False
                for entry in bidding["bids"]:
                    result = await call("check_submittal", {"requirements": requirements[name], "doc": doc(entry["doc"]),
                                        "package": name, "package_type": definitions[name]["type"]}, SubmittalResult)
                    bid_error |= bool(result.get("error"))
                    price = None
                    if entry.get("price") is not None:
                        price = {"value": entry["price"], "unit": entry["currency"],
                                 "cite": {"doc": doc(entry["doc"]), "page": entry["price_page"], "quote": entry["price_quote"]}}
                    lead_time = None
                    if entry.get("lead_time_weeks_min") is not None:
                        lead_time = {"weeks_min": entry["lead_time_weeks_min"], "weeks_max": entry["lead_time_weeks_max"],
                                     "basis": entry.get("lead_time_basis", "unknown"), "cite": quoted(entry, "lead_time", entry["doc"])}
                    bids.append({"bidder": entry["bidder"], "doc": result["doc"], "price": price, "lead_time": lead_time})
                    # Preserve every field the server returned, including the evidence value and unit.
                    found[entry["bidder"]] = result["findings"]
                if bid_error:
                    print("level_bids: skipped; bid check output is missing")
                else:
                    when = dated.get(name) or {}
                    await call("level_bids", {"requirements": requirements[name], "bids": bids, "findings_by_bidder": found,
                               "required_on_site": when.get("required_on_site"), "review_days": when.get("review_days", 0),
                               "today": config.get("as_of"), "spec_gaps": spec_gaps}, LevelResult)
        items = []
        for package, entry in dated.items():
            newest = latest.get(package)
            default = newest["doc"] if newest else None
            fields = {k: v for k, v in entry.items() if k in DateItem.model_fields and k != "open_findings"}
            items.append(fields | {
                "package": package, "cite": quoted(entry, "lead_time", default), "review_cite": quoted(entry, "review", default),
                "open_findings": [f["requirement_id"] for f in (newest or {}).get("findings", []) if f["verdict"] != "complies"]})
        await call("date_consequence", {"items": items, "today": config.get("as_of")}, DateRun)
    return 2 if had_error else 0


def main() -> int:
    """Parse the manifest and contain transport errors in a short diagnostic."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        # The SDK supports thread-backed subprocess pipes on Windows selector loops.
        loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
        with asyncio.Runner(loop_factory=loop_factory) as runner:
            return runner.run(run(args.manifest))
    except Exception as exc:  # noqa: BLE001 - transport errors need a short CLI diagnostic
        print(f"mock Amber could not complete ({type(exc).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
