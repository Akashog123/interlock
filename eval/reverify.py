"""Independently re-find saved citations; no model or network is used."""
from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from pathlib import Path

from interlock import docs, evidence, units
from interlock.schema import Cite


def read_json(path: Path) -> object:
    """Read UTF-8 JSON, rejecting non-finite numbers accepted by Python's decoder."""
    def invalid(value: str) -> None:
        raise ValueError(f"non-finite JSON number: {value}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=invalid)


def citations(value: object, location: str = "$", parent: dict | None = None
              ) -> Iterator[tuple[str, dict, dict]]:
    """Walk nested Cite/Evidence and Requirement objects, retaining numeric context."""
    if isinstance(value, dict):
        if "quote" in value and ("doc" in value or "page" in value):
            yield location, value, parent or {}
        for key, child in value.items():
            yield from citations(child, f"{location}.{key}", value)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from citations(child, f"{location}[{index}]", parent)


def pages_for(doc: str, gold: Path | None = None) -> list[str]:
    """Use docs.load, with an optional set-local synthetic page fixture."""
    local = gold / f"{doc}.json" if gold is not None else None
    pages = docs.load(local if local is not None and local.is_file() else doc)
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        raise ValueError("document must be a list of page strings")
    return pages


def verify_citation(raw: dict, parent: dict, gold: Path | None = None) -> str | None:
    """Require the saved page itself to verify, even if check_cite can repoint it."""
    try:
        cite = Cite.model_validate(raw)
        pages = pages_for(cite.doc, gold)
        context = raw if "value" in raw else parent
        value, unit = context.get("value"), context.get("unit")
        # Prices have units outside the engineering parser; still verify their page quote.
        if context.get("kind") == "words" or (
                "value" not in raw and unit and units.canonical_unit(unit) is None):
            value = None
        check = evidence.check_cite(cite, pages, None if value is None else str(value), unit)
        if not check.ok:
            return check.reason
        if check.page != cite.page:
            return f"quote is on page {check.page}, not saved page {cite.page}"
        if context.get("value_max") is not None:
            upper = evidence.check_cite(cite, pages, str(context["value_max"]), unit)
            if not upper.ok:
                return upper.reason
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        return str(exc)
    return None


def reverify(pred: Path, gold: Path | None = None) -> dict:
    """Audit every JSON prediction, including unverified quotes and nested values."""
    files = [pred] if pred.is_file() else sorted(pred.rglob("*.json"))
    total, found = 0, 0
    problems = []
    for path in files:
        try:
            payload = read_json(path)
        except (OSError, ValueError) as exc:
            problems.append({"file": str(path), "location": "$", "reason": str(exc)})
            continue
        for location, raw, parent in citations(payload):
            total += 1
            reason = verify_citation(raw, parent, gold)
            if reason:
                problems.append({"file": str(path), "location": location,
                                 "doc": raw.get("doc"), "page": raw.get("page"),
                                 "reason": reason})
            else:
                found += 1
    return {"total": total, "found": found, "failures": problems,
            "summary": f"{found} of {total} quotes re-found"}


def main(argv: list[str] | None = None) -> int:
    """Run the quote red line alone, optionally writing its machine-readable report."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pred", required=True, type=Path)
    parser.add_argument("--gold", type=Path, help="Gold set containing ours_*.json pages")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    report = reverify(args.pred, args.gold)
    print(report["summary"] if report["total"] or report["failures"] else "T1: not run (no quotes)")
    for problem in report["failures"]:
        print(f"- {problem['file']} {problem['location']}: {problem['reason']}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return int(bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
