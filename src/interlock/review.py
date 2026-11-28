"""Determine open review decisions from saved run outputs.

What needs a person in a saved run, and which of those items are still open.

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

    current = steps.get("interfaces_current") or {}
    if current.get("results") and not current.get("error"):
        # Screened again on the current packages after a revision: current citations for every screen.
        rows = {key(row): row for row in current["results"]}
    else:  # a run without a package revision, or saved before interfaces_current existed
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


MAX_ITEMS = 25  # ponytail: first 25 open items in the MCP reply; the workbook and UI hold the rest
MAX_TEXT = 300


def _cut(text: object) -> str:
    text = str(text or "")
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def _input(row: Step) -> dict[str, Any]:
    cite = row.get("cite") or {}
    return {"package": row.get("package"), "name": row.get("name"), "value": row.get("value"), "unit": row.get("unit"),
            "doc": _name(cite.get("doc")), "page": cite.get("page"), "quote": _cut(cite.get("quote"))}


def _screen(row: Step) -> dict[str, Any]:
    """A PASS screen in one line; anything a person must look at with its arithmetic and quoted inputs."""
    out = {key: row.get(key) for key in ("rule", "from_package", "to_package", "state", "result", "limit")}
    if row.get("state") != "PASS":
        out |= {"margin_pct": row.get("margin_pct"), "calc": row.get("calc", ""), "needs": row.get("needs", []),
                "action": row.get("action", ""), "assumptions": row.get("assumptions", []),
                "inputs": [_input(i) for i in row.get("inputs", [])]}
    return out


def _priority(item: dict[str, Any]) -> int:
    """Screens first, then deviations, dates, bids, revisions, then compliance items a person must read."""
    if item["tool"] == "Compliance":
        return 1 if item["item"].endswith(": deviates") else 5
    return {"Interfaces": 0, "Dates": 2, "Bids": 3, "Changes": 4}.get(item["tool"], 6)


def agent_results(steps: dict[str, Step], project: str = "", revisions: list[Step] | None = None) -> dict[str, Any]:
    """What a caller with no file access needs to act on a run, from the saved step outputs.

    The screens and open items come from latest_interfaces and review_items, the same definitions as the
    UI's Needs screen and the workbook, so an agent, a person and the export see one answer. A compliance
    item also carries the spec's own quote and page, so both sides can be cited.
    """
    extract = steps.get("extract") or {}
    spec = {r.get("id"): r for r in extract.get("requirements", []) if isinstance(r, dict)}
    saved_bids = steps.get("bids")
    bids: list[Any] = saved_bids if isinstance(saved_bids, list) else []
    bidder = {_name(b.get("doc")): b.get("bidder") for b in bids if isinstance(b, dict)}
    replaced = {_name(r.get("old")): _name(r.get("new")) for r in revisions or [] if r.get("package")}
    compliance = []
    for name, data in steps.items():
        if name.startswith("submittal_") and isinstance(data, dict) and isinstance(data.get("findings"), list):
            counts: dict[str, int] = {}
            for row in data["findings"]:
                counts[row.get("verdict", "")] = counts.get(row.get("verdict", ""), 0) + 1
            doc = _name(data.get("doc"))
            # A bid and a replaced submittal are checked against the same package: say which each row is.
            role = "bid" if doc in bidder else "replaced" if doc in replaced else "submittal"
            compliance.append({"step": name, "package": (data.get("package") or {}).get("package"), "doc": doc,
                               "role": role, "bidder": bidder.get(doc), "replaced_by": replaced.get(doc),
                               "requirements": len(data["findings"]), "counts": counts, "error": data.get("error")})
    items = review_items(steps)
    by_tool: dict[str, int] = {}
    for item in items:
        by_tool[item["tool"]] = by_tool.get(item["tool"], 0) + 1
    shown = []
    for item in sorted(items, key=_priority)[:MAX_ITEMS]:
        row = {**item, "reason": _cut(item["reason"]), "quote": _cut(item["quote"])}
        requirement = spec.get(item["key"].rsplit(":", 1)[-1]) if item["key"].startswith(("finding:", "level:")) else None
        if requirement:
            row |= {"spec_doc": _name(requirement.get("doc")), "spec_page": requirement.get("page"),
                    "spec_quote": _cut(requirement.get("quote"))}
        shown.append(row)
    latest = latest_interfaces(steps)
    # Drafted from the screens as they stand now: an earlier request may name a screen a revision cleared.
    from interlock.export import study_update_request
    from interlock.schema import InterfaceResult
    request = study_update_request([InterfaceResult.model_validate(row) for row in latest], project)
    level = steps.get("level") or {}
    award = level.get("award")
    return {
        "interfaces": [_screen(row) for row in latest],
        "study_update_request": request,
        "compliance": compliance,
        "open_items": {"total": len(items), "by_tool": by_tool, "items": shown},
        "award": {key: award.get(key) for key in ("state", "bidder", "reasons", "open_items")} if award else None,
        "dates": [{key: row.get(key) for key in ("item", "state", "submit_by", "approve_by", "spare_days_min",
                                                   "spare_days_max", "action")}
                  for row in (steps.get("dates") or {}).get("results", [])],
    }

DECISIONS = {"accept", "override", "resolve", "reopen"}
