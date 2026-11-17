"""Independently re-find saved citations; no model or network is used."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from interlock.reverify import (
    citations,
    pages_for,
    read_json,
    reverify,
    verify_citation,
)

__all__ = ["citations", "main", "pages_for", "read_json", "reverify", "verify_citation"]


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
