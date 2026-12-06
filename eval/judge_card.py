"""Compare two saved runs on one gold set for judges and release notes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

if __package__:
    from . import scorecard
else:
    import scorecard


def _run_totals(report: dict) -> tuple[float | None, float]:
    known = True
    total_usd = 0.0
    total_seconds = 0.0
    for cost in report["costs"].values():
        total_seconds += cost["seconds"]
        if cost["cost_usd"] is None:
            known = False
        else:
            total_usd += cost["cost_usd"]
    return (total_usd if known else None, total_seconds)


def _coverage(pred: Path) -> str:
    path = pred / "extract.json"
    if not path.exists():
        return "not run"
    try:
        extract = scorecard.read_json(path)
    except (OSError, ValueError, TypeError):
        return "not run"
    if not extract:
        return "not run"
    coverage = extract.get("coverage") or {}
    units = coverage.get("units")
    accounted = coverage.get("accounted")
    if units is None or accounted is None:
        return "not run"
    return f"{accounted}/{units}"


def column(gold: Path, pred: Path) -> dict:
    report = scorecard.score_set(gold, pred)
    metrics = report["metrics"]
    strict_metrics = report["strict"]["metrics"]
    usd, seconds = _run_totals(report)
    return {
        "text_units": _coverage(pred),
        "strict_recall": strict_metrics["A1"]["value"],
        "strict_precision": strict_metrics["A2"]["value"],
        "verdict_accuracy": metrics["A3"]["value"],
        "strict_verdict_accuracy": strict_metrics["A3"]["value"],
        "false_clears": metrics["A4"]["value"],
        "compliant_cleared": metrics["V1"]["value"],
        "compliant_matched": metrics["V1"].get("matched"),
        "compliant_total": metrics["V1"].get("total"),
        "reviewer_items": metrics["V2"]["value"],
        "quotes_refound": metrics["T1"]["value"],
        "cost_usd": usd,
        "seconds": seconds,
        "scope_recall": report.get("scope_recall"),
        "strict_scope_recall": report["strict"].get("scope_recall"),
    }


def render_table(first: dict, after: dict, *, title: str) -> list[str]:
    def cell(side: dict, key: str) -> str:
        value = side.get(key)
        if value is None:
            return "not run"
        if key == "compliant_cleared":
            total = side.get("compliant_total")
            matched = side.get("compliant_matched")
            if total and matched is not None and isinstance(value, float):
                return f"{matched}/{total} ({value:.1%})"
            if isinstance(value, float):
                return f"{value:.1%}"
        if key in {"strict_recall", "strict_precision"} and isinstance(value, float):
            return f"{value:.1%}"
        if key == "cost_usd":
            return f"{value:.3f}" if value is not None else "unknown"
        if key == "seconds":
            return f"{value:.1f}"
        return str(value)

    rows = [
        ("Text units accounted", "text_units"),
        ("Requirement recall (strict)", "strict_recall"),
        ("Requirement precision (strict)", "strict_precision"),
        ("Verdict accuracy (default / strict)", "verdict_accuracy"),
        ("Dangerous errors (cleared when not met or unclear)", "false_clears"),
        ("Compliant rows cleared", "compliant_cleared"),
        ("Reviewer items", "reviewer_items"),
        ("Quotes re-found", "quotes_refound"),
        ("USD", "cost_usd"),
        ("Seconds", "seconds"),
    ]
    lines = [f"## {title}", "", "| Measure | First run | Post-fix |", "|---|---|---|"]
    for label, key in rows:
        if key == "verdict_accuracy":
            left, right = (" / ".join(f"{side[k]:.1%}" if isinstance(side.get(k), float) else "not run"
                                      for k in ("verdict_accuracy", "strict_verdict_accuracy"))
                           for side in (first, after))
            lines.append(f"| {label} | {left} | {right} |")
            continue
        lines.append(f"| {label} | {cell(first, key)} | {cell(after, key)} |")
    for side_name, side in (("First run", first), ("Post-fix", after)):
        scope = side.get("strict_scope_recall") or side.get("scope_recall")
        if scope:
            text = "; ".join(f"{tag} {row['recall']:.1%}" for tag, row in scope.items()
                             if row.get("recall") is not None)
            lines.append(f"\n{side_name} strict recall by scope: {text}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--first", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--blind", action="store_true")
    args = parser.parse_args(argv)
    if args.blind:
        metadata = scorecard.read_json(args.gold / "set.json")
        if not metadata.get("blind"):
            raise SystemExit(f"{args.gold.name}: --blind set expected")
    first = column(args.gold, args.first)
    after = column(args.gold, args.after)
    title = args.gold.name + (" (blind)" if args.blind else "")
    lines = render_table(first, after, title=title)
    print("\n".join(lines))
    if args.json:
        args.json.write_text(json.dumps({"first": first, "after": after}, indent=2, allow_nan=False),
                              encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())