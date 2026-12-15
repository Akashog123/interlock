"""Determine open review decisions from saved run outputs.

What needs a person in a saved run, and which of those items are still open.

Shared review items use the same keys as the review UI, so a decision saved there closes the same
item here. The backend also queues extraction hand-offs and actionable missing findings. An item is open until its
latest decision is "resolve"; accept and override record a view on a finding but leave it open, as on the
Needs screen. Works on the run's saved step outputs (plain JSON), so old runs need no re-run.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from urllib.parse import quote

Step = dict[str, Any]


def _browser_encoded(text: str) -> str:
    """encodeURIComponent: everything but A-Z a-z 0-9 - _ . ! ~ * ' ( ) is percent-encoded as UTF-8."""
    return quote(text, safe="-_.!~*'()")


def _name(doc: object) -> str:
    return Path(str(doc or "")).name


def _bidder_by_doc(steps: dict[str, Step]) -> dict[str, str]:
    bids = steps.get("bids")
    if not isinstance(bids, list):
        return {}
    return {b["doc"]: b["bidder"] for b in bids if isinstance(b, dict) and b.get("doc") and b.get("bidder")}


def _change_steps(steps: dict[str, Step]) -> list[str]:
    """Individual revisions in order; the aggregate "changes" repeats them and is only a fallback."""
    numbered = sorted((k for k in steps if re.fullmatch(r"changes_\d+", k)), key=lambda k: int(k[8:]))
    return numbered or (["changes"] if "changes" in steps else [])


def _route(item: dict[str, Any], row: Step | None) -> dict[str, str]:
    """Hard-coded owner queue; strings use only fields already on the saved step output."""
    tool, where = item["tool"], item.get("where", "")
    owner, evidence, release = "engineer", "", ""
    row = row or {}
    if tool == "Dates":
        owner = "buyer"
        evidence = "supplier-confirmed lead time"
        if latest := row.get("order_by_latest"):
            if row.get("state") == "at_risk":
                release = f"submit by {latest}"
            elif row.get("state") == "past_order_by":
                release = f"order-by date passed ({latest})"
        elif row.get("submit_by"):  # Older recordings may lack the range.
            release = f"order-by {row['submit_by']}"
    elif tool == "Recovery":
        prefix = item["reason"].partition(":")[0]
        owner = prefix.lower() if prefix in ("Supplier", "Engineer", "Buyer") else "buyer"
    elif tool == "Bids" and where == "Award":
        # An unpriced add-back on the lowest bid needs the supplier's firm price; other award holds are the buyer's.
        owner = "supplier" if row.get("unpriced") else "buyer"
        evidence = f"firm price for {row['unpriced']}" if row.get("unpriced") else ""
        release = "award held"
    elif tool == "Interfaces":
        evidence = "fault study / coordination study confirming inputs"
        if row.get("from_package") and row.get("to_package"):
            release = f"blocks release of {row['from_package']}→{row['to_package']}"
    elif tool in ("Compliance", "Bids"):
        verdict = str(row.get("verdict") or "")
        if verdict == "missing":
            owner = "supplier"
            quote = str(row.get("requirement_quote") or "").strip()
            if quote:
                evidence = f"document page showing {quote}"
        elif verdict == "deviates":
            evidence = "accept or reject deviation; supplier deviation statement"
        if tool == "Compliance" and (pkg := str(row.get("package") or "").strip()):
            release = f"blocks submittal approval for {pkg}"
        elif tool == "Bids" and verdict in ("missing", "deviates") and (bidder := str(row.get("bidder") or "").strip()):
            release = f"blocks award to {bidder}"
    return {"owner": owner, "evidence_needed": evidence, "release_consequence": release}


def _unpriced(text: str, award: Step) -> str:
    """The unpriced items an award hold names, when the hold is a ledger break-even line."""
    for row in award.get("ledger") or []:
        items = ", ".join(row.get("unknown_items") or [])
        if items and text.startswith((f"{row.get('bidder')} stays lowest while {items} total at most ",
                                      f"{row.get('bidder')}: {items} not priced")):
            return items
    return ""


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
    """Every hand-off, in priority order with findings for each supplier and clause together."""
    items: dict[str, dict[str, Any]] = {}
    finding_groups: dict[str, tuple[str, ...]] = {}
    bidders = _bidder_by_doc(steps)

    specs = {r["id"]: r for r in (steps.get("extract") or {}).get("requirements", []) if isinstance(r, dict) and r.get("id")}

    def need(key: str, tool: str, where: str, item: str, reason: str, cite: Step | None = None,
             route_row: Step | None = None) -> None:
        cite = cite or {}
        items[key] = {"key": key, "tool": tool, "where": where, "item": item, "reason": reason,
                      "doc": _name(cite.get("doc")), "page": cite.get("page"), "quote": cite.get("quote", "")}
        items[key] |= _route(items[key], route_row)

    def finding_item(row: Step, key: str, tool: str, bidder: str | None = None, package: str | None = None) -> None:
        actions = [action for action in (row.get("needs") or []) if action.strip()]
        if row.get("verdict") in ("deviates", "needs_human") or (row.get("verdict") == "missing" and actions):
            doc = str(row.get("doc") or "")
            supplier = bidder or bidders.get(doc)
            identity = ("bidder", supplier) if supplier else ("document", doc)
            finding_groups[key] = (*identity, str(row.get("requirement_id") or ""))
            req = specs.get(str(row.get("requirement_id") or ""), {})
            need(key, tool, f"{_name(row.get('doc'))} · {row.get('requirement_id')}",
                 f"{row.get('requirement_id')}: {row.get('verdict')}", row.get("reason", ""), row.get("evidence"),
                 {**row, "bidder": supplier, "package": package, "requirement_quote": req.get("quote")})
            if actions:
                items[key]["needs"] = actions

    submitted: list[Step] = []
    for step, data in steps.items():
        if step.startswith("submittal_") and isinstance(data, dict):
            pkg = (data.get("package") or {}).get("package")
            for row in data.get("findings", []):
                submitted.append(row)
                finding_item(row, f"finding:{step}:{row.get('requirement_id')}", "Compliance", package=pkg)
    for row in latest_interfaces(steps):
        if row.get("state") != "PASS":
            cite = next((i["cite"] for i in row.get("inputs", []) if i.get("cite", {}).get("verified")), None)
            need(f"interface:{row['rule']}:{row['from_package']}->{row['to_package']}", "Interfaces",
                 f"{row['from_package']} -> {row['to_package']}", f"{row['rule'].replace('_', ' ')}: {row['state']}",
                 row.get("action") or "; ".join(row.get("needs", [])) or "Confirm the screening inputs.", cite, row)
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
    award_notes = award.get("open_items", []) if award.get("state") == "needs_human" else []
    extract = steps.get("extract") or {}
    unaccounted = (extract.get("coverage") or {}).get("unaccounted", [])
    extraction_notes = dict.fromkeys([*extract.get("needs_human", []),
                                      *(f"text unit {unit} was not accounted for" for unit in unaccounted)])
    for note in extraction_notes:
        encoded = _browser_encoded(note)
        # Keep the existing review key when an award already surfaced the same hand-off.
        key = f"award:{encoded}" if note in award_notes else f"extract:{encoded}"
        need(key, "Extraction", _name(extract.get("doc")), "Confirm specification coverage", note,
             {"doc": extract.get("doc")})
    for text in award_notes:
        if text not in extraction_notes:
            need(f"award:{_browser_encoded(text)}", "Bids", "Award", f"Award: {text}", text,
                 route_row={"unpriced": _unpriced(text, award)})
    for row in level.get("rows", []):
        for cell in row.get("cells", []):
            if cell.get("finding") not in submitted:
                finding_item(cell["finding"], f"level:{cell['bidder']}:{cell['finding'].get('requirement_id')}", "Bids",
                             cell["bidder"])
    # Most urgent first, as the Schedule screen ranks them; older recordings have no rank and go last.
    date_rows = (steps.get("dates") or {}).get("results", [])
    for row in sorted(date_rows, key=lambda r: r.get("rank") if isinstance(r.get("rank"), int) else float("inf")):
        if row.get("state") != "on_track":
            need(f"dates:{row['item']}", "Dates", row["item"], f"{row['item']}: {row.get('state')}",
                 row.get("action") or "not computed", route_row=row)
    recovery = (steps.get("dates") or {}).get("recovery") or {}
    if recovery.get("state") == "needs_human":
        for text in recovery.get("open_items", []):
            need(f"recovery:{_browser_encoded(text)}", "Recovery", "Recovery", f"Recovery: {text}", text)
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for key, item in items.items():
        groups.setdefault(finding_groups.get(key, (key,)), []).append(item)
    ordered = sorted(groups.values(), key=lambda group: min(_priority(item) for item in group))
    return [item for group in ordered for item in group]


def _latest(reviews: list[Step]) -> dict[str, Step]:
    """Latest decision per key by its time (the file is append-only, but times decide)."""
    latest: dict[str, Step] = {}
    for item in sorted(reviews, key=lambda r: str(r.get("time", ""))):
        latest[str(item.get("key", ""))] = item
    return latest


def _who(review: Step) -> str:
    name = str(review.get("reviewer", "")).strip()
    return name if name and name.lower() != "local reviewer" else "unnamed"


def _last_decision_line(decision: Step | None) -> str:
    if not decision:
        return ""
    return f"{decision['decision']} by {_who(decision)}, {str(decision.get('time', ''))[:10]}"


def annotate_last_decisions(items: list[dict[str, Any]], reviews: list[Step]) -> list[dict[str, Any]]:
    """Attach the latest review record to each item without changing queue membership."""
    latest = _latest(reviews)
    return [{**item, "last_decision": _last_decision_line(latest.get(item["key"]))} for item in items]


def open_decisions(steps: dict[str, Step], reviews: list[Step]) -> list[dict[str, Any]]:
    """Items still open (latest decision is not "resolve"), each with its latest decision if any."""
    latest = _latest(reviews)
    out = []
    for item in review_items(steps):
        decision = latest.get(item["key"])
        if decision and decision.get("decision") == "resolve":
            continue
        out.append({**item, "last_decision": _last_decision_line(decision)})
    return out


MAX_ITEMS = 25  # Open items per MCP reply page.
MAX_TEXT = 300
_open_items_offset: ContextVar[int] = ContextVar("open_items_offset", default=0)


@contextmanager
def open_items_page(offset: int) -> Iterator[None]:
    """Carry the MCP offset into the shared project digest for this call."""
    token = _open_items_offset.set(offset)
    try:
        yield
    finally:
        _open_items_offset.reset(token)


def _cut(text: object) -> str:
    text = str(text or "")
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


def _input(row: Step) -> dict[str, Any]:
    cite = row.get("cite") or {}
    return {"package": row.get("package"), "name": row.get("name"), "value": row.get("value"), "unit": row.get("unit"),
            "doc": _name(cite.get("doc")), "page": cite.get("page"), "quote": _cut(cite.get("quote"))}


def _screen(row: Step) -> dict[str, Any]:
    """Keep every verdict's confidence, arithmetic and cited inputs."""
    out = {key: row.get(key) for key in ("rule", "from_package", "to_package", "state", "result", "limit", "confidence")}
    out |= {"calc": row.get("calc", ""), "assumptions": row.get("assumptions", []),
            "inputs": [_input(i) for i in row.get("inputs", [])]}
    if row.get("state") != "PASS":
        out |= {"margin_pct": row.get("margin_pct"), "needs": row.get("needs", []), "action": row.get("action", "")}
    return out


def _priority(item: dict[str, Any]) -> int:
    """Screens first, then deviations, dates, bids, revisions, then compliance items a person must read."""
    if item["tool"] == "Compliance":
        return 1 if item["item"].endswith(": deviates") else 5
    return {"Interfaces": 0, "Dates": 2, "Recovery": 2, "Bids": 3, "Changes": 4}.get(item["tool"], 6)


def agent_results(steps: dict[str, Step], project: str = "", revisions: list[Step] | None = None,
                  *, offset: int | None = None) -> dict[str, Any]:
    """What a caller with no file access needs to act on a run, from the saved step outputs.

    A compliance item also carries the spec's own quote and page, so both sides can be cited.
    """
    extract = steps.get("extract") or {}
    spec = {r.get("id"): r for r in extract.get("requirements", []) if isinstance(r, dict)}
    bidder = {_name(doc): name for doc, name in _bidder_by_doc(steps).items()}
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
    offset = _open_items_offset.get() if offset is None else offset
    if offset < 0:
        raise ValueError("offset must be nonnegative")
    stop = offset + MAX_ITEMS
    shown = []
    for item in items[offset:stop]:
        row = {**item, "reason": _cut(item["reason"]), "quote": _cut(item["quote"])}
        if "needs" in row:
            row["needs"] = [_cut(action) for action in row["needs"]]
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
        "open_items": {"total": len(items), "by_tool": by_tool, "items": shown,
                       "next_offset": stop if stop < len(items) else None},
        "award": {**{key: award.get(key) for key in ("state", "bidder", "reasons", "open_items", "confidence")},
                  **{key: award[key] for key in ("ledger", "questions") if award.get(key)}} if award else None,
        "dates": [{key: row.get(key) for key in ("item", "state", "submit_by", "approve_by", "spare_days_min",
                                                   "spare_days_max", "action", "confidence")}
                  for row in (steps.get("dates") or {}).get("results", [])],
    }

DECISIONS = {"accept", "override", "resolve", "reopen"}
