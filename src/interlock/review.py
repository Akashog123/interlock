"""What needs a person in a saved run, and which of those items are still open.

The same definition as the review UI's `reviewItems` (ui/src/derive.ts), with the same keys, so a decision
saved in the UI closes the same item here. Both sides are checked against one reference file,
ui/fixtures/demo_run/open_items.json: if either drifts, its own test fails. An item is open until its
latest decision is "resolve"; accept and override record a view on a finding but leave it open, as on the
Needs screen. Works on the run's saved step outputs (plain JSON), so old runs need no re-run.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

Step = dict[str, Any]


def _browser_encoded(text: str) -> str:
    """encodeURIComponent: everything but A-Z a-z 0-9 - _ . ! ~ * ' ( ) is percent-encoded as UTF-8."""
    return quote(text, safe="-_.!~*'()")


def _name(doc: object) -> str:
    return Path(str(doc or "")).name


def _change_steps(steps: dict[str, Step]) -> list[str]:
    """Individual revisions in order; the aggregate "changes" repeats them and is only a fallback."""
    numbered = sorted((k for k in steps if re.fullmatch(r"changes_\d+", k)), key=lambda k: int(k[8:]))
    return numbered or (["changes"] if "changes" in steps else [])


def latest_interfaces(steps: dict[str, Step]) -> list[Step]:
    """The screens as they stand after every revision; a screen with an unverified input cannot pass."""
    def key(row: Step) -> str:
        return f"{row['rule']}:{row['from_package']}->{row['to_package']}"

    rows = {key(row): row for row in (steps.get("interfaces") or {}).get("results", [])}
    for name in _change_steps(steps):
        change = steps.get(name) or {}
        if change.get("error"):
            continue
        for row in change.get("rerun", []):
            rows[key(row)] = row
    return [row if all(i.get("cite", {}).get("verified") for i in row.get("inputs", []))
            else {**row, "state": "INDETERMINATE"} for row in rows.values()]


def review_items(steps: dict[str, Step]) -> list[dict[str, Any]]:
    """Every item that needs a person, keyed as the UI keys it."""
    items: dict[str, dict[str, Any]] = {}

    def need(key: str, tool: str, where: str, item: str, reason: str, cite: Step | None = None) -> None:
        cite = cite or {}
        items[key] = {"key": key, "tool": tool, "where": where, "item": item, "reason": reason,
                      "doc": _name(cite.get("doc")), "page": cite.get("page"), "quote": cite.get("quote", "")}

    def finding_item(row: Step, key: str, tool: str) -> None:
        if row.get("verdict") in ("deviates", "needs_human"):
            need(key, tool, f"{_name(row.get('doc'))} · {row.get('requirement_id')}",
                 f"{row.get('requirement_id')}: {row.get('verdict')}", row.get("reason", ""), row.get("evidence"))

    submitted: list[Step] = []
    for step, data in steps.items():
        if step.startswith("submittal_") and isinstance(data, dict):
            for row in data.get("findings", []):
                submitted.append(row)
                finding_item(row, f"finding:{step}:{row.get('requirement_id')}", "Compliance")
    for row in latest_interfaces(steps):
        if row.get("state") != "PASS":
            cite = next((i["cite"] for i in row.get("inputs", []) if i.get("cite", {}).get("verified")), None)
            need(f"interface:{row['rule']}:{row['from_package']}->{row['to_package']}", "Interfaces",
                 f"{row['from_package']} -> {row['to_package']}", f"{row['rule'].replace('_', ' ')}: {row['state']}",
                 row.get("action") or "; ".join(row.get("needs", [])) or "Confirm the screening inputs.", cite)
    for step in _change_steps(steps):
        change = steps.get(step) or {}
        if change.get("error"):
            continue
        if change.get("addendum_like") or not change.get("same_document"):
            need(f"{step}:handoff", "Changes", step, "Confirm the revision documents",
                 "; ".join(change.get("needs_human", [])) or "Confirm these documents before applying the revision.")
        for row in change.get("repointed", []):
            if row.get("status") == "stale":
                need(f"{step}:stale:{row['id']}", "Changes", step, f"Recheck {row['id']} after revision",
                     "The previously cited text changed; review the current document.")
    level = steps.get("level") or {}
    award = level.get("award") or {}
    if award.get("state") == "needs_human":
        for text in award.get("open_items", []):
            need(f"award:{_browser_encoded(text)}", "Bids", "Award", f"Award: {text}", text)
    for row in level.get("rows", []):
        for cell in row.get("cells", []):
            if cell.get("finding") not in submitted:
                finding_item(cell["finding"], f"level:{cell['bidder']}:{cell['finding'].get('requirement_id')}", "Bids")
    for row in (steps.get("dates") or {}).get("results", []):
        if row.get("state") != "on_track":
            need(f"dates:{row['item']}", "Dates", row["item"], f"{row['item']}: {row.get('state')}",
                 row.get("action") or "not computed")
    return list(items.values())


def _latest(reviews: list[Step]) -> dict[str, Step]:
    """Latest decision per key by its time (the file is append-only, but times decide)."""
    latest: dict[str, Step] = {}
    for item in sorted(reviews, key=lambda r: str(r.get("time", ""))):
        latest[str(item.get("key", ""))] = item
    return latest


def _who(review: Step) -> str:
    name = str(review.get("reviewer", "")).strip()
    return name if name and name.lower() != "local reviewer" else "unnamed"


def open_decisions(steps: dict[str, Step], reviews: list[Step]) -> list[dict[str, Any]]:
    """Items still open (latest decision is not "resolve"), each with its latest decision if any."""
    latest = _latest(reviews)
    out = []
    for item in review_items(steps):
        decision = latest.get(item["key"])
        if decision and decision.get("decision") == "resolve":
            continue
        out.append({**item, "last_decision": (f"{decision['decision']} by {_who(decision)}, {str(decision.get('time', ''))[:10]}"
                                              if decision else "")})
    return out
