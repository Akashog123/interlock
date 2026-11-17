"""An official MCP stdio client: python mock_amber.py examples/demo/project.json."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from interlock.docs import norm
from interlock.schema import (
    ChangeResult,
    DateRun,
    ExtractResult,
    InterfaceRun,
    SubmittalResult,
)


def _line(name: str, result: dict) -> None:
    """Print one useful result and source page without dumping document contents."""
    if result.get("error"):
        print(f"{name}: {result['error']} (page unavailable)")
        return
    if name == "extract_requirements":
        items = result["requirements"]
        detail = f"{len(items)} requirements"
        page = items[0]["page"] if items else None
    elif name in ("build_package", "check_submittal"):
        package = result.get("package") or {}
        values = [v for v in package.get("values", {}).values() if v]
        detail = f"{package.get('package', '')}: {len(result.get('findings', []))} findings, {len(values)} ratings"
        page = values[0]["cite"]["page"] if values else None
    elif name == "check_interfaces":
        items = result["results"]
        item = next((r for r in items if r["state"] == "INVESTIGATE"), items[0] if items else {})
        detail = f"{item.get('rule', 'no screens')}: {item.get('result')} {item.get('state', '')}"
        page = item["inputs"][0]["cite"]["page"] if item.get("inputs") else None
    elif name == "check_changes":
        detail = f"{len(result['changes'])} changes, {len(result['rerun'])} screens rerun"
        item = next((c.get("new") or c.get("old") for c in result["changes"]), None)
        page = item["page"] if item else None
        if result.get("needs_human"):
            detail += "; " + "; ".join(result["needs_human"])
    else:
        detail = ", ".join(f"{r['item']}: {r['state']}" for r in result["results"]) or "no dated items"
        page = None
    print(f"{name}: {detail} (page {page if page else 'caller input / unavailable'})")


async def run(manifest_path: Path) -> int:
    """Drive the same individual tools Amber uses; no project-run shortcut."""
    manifest_path = manifest_path.resolve()
    config = json.loads(manifest_path.read_text(encoding="utf-8"))
    env = dict(os.environ)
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

        async def call(name: str, arguments: dict, shape: type) -> dict:
            reply = await session.call_tool(name, arguments)
            if reply.is_error or reply.structured_content is None:
                raise ValueError(f"{name}: no structured result")
            result = shape.model_validate(reply.structured_content).model_dump(mode="json", by_alias=True)
            _line(name, result)
            if result.get("error"):
                raise ValueError(f"{name}: {result['error']}")
            return result

        spec = config["spec"]
        extracted = await call("extract_requirements", {**spec, "doc": doc(spec["doc"])}, ExtractResult)
        definitions = {p["name"]: p for p in config.get("packages", [])}
        baseline = {}
        for name, entry in definitions.items():
            result = await call("build_package", {"doc": doc(spec["doc"]), "package": name,
                                "package_type": entry["type"], "supplier_doc": False}, SubmittalResult)
            baseline[name] = result["package"]
        current, checked = dict(baseline), []
        for name, entry in definitions.items():
            if entry.get("submittal"):
                requirements = [r for r in extracted["requirements"] if norm(entry["spec_section"]) and
                                norm(entry["spec_section"]) in norm(r["package"])]
                result = await call("check_submittal", {"requirements": requirements, "doc": doc(entry["submittal"]),
                                    "package": name, "package_type": entry["type"]}, SubmittalResult)
                current[name] = result["package"]
                checked.append(result)
        links = [{"from_package": p["from"], "to_package": p["to"], "source": "caller"} for p in config.get("links", [])]
        screens = await call("check_interfaces", {"packages": list(current.values()), "links": links,
                             "series_forbidden": config.get("series_forbidden", False), "iec": config.get("iec", False),
                             "project": config.get("project", "")}, InterfaceRun)
        previous = screens["results"]
        for entry in config.get("changes", []):
            after = dict(current)
            if entry.get("package"):
                name = entry["package"]
                result = await call("build_package", {"doc": doc(entry["new"]), "package": name,
                                    "package_type": definitions[name]["type"]}, SubmittalResult)
                after[name] = result["package"]
            findings = [{"id": f["requirement_id"], "page": f["evidence"]["page"], "quote": f["evidence"]["quote"]}
                        for result in checked if result["doc"] == doc(entry["old"])
                        for f in result["findings"] if f.get("evidence")]
            result = await call("check_changes", {"old_doc": doc(entry["old"]), "new_doc": doc(entry["new"]),
                                "findings": findings, "old_packages": list(current.values()), "new_packages": list(after.values()),
                                "links": links, "previous": previous}, ChangeResult)
            if result["same_document"] and not result["addendum_like"]:
                current = after
                previous = [r for r in previous if f"{r['rule']}:{r['from_package']}->{r['to_package']}" in result["untouched"]]
                previous += result["rerun"]
        await call("date_consequence", {"items": config.get("dates", [])}, DateRun)
    return 0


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
