"""Render checked tool results with shared screening vocabulary.

Render checked tool results as a workbook or an engineer's update request."""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from interlock.interfaces import FAULT_ACTION, FAULT_CONFIRM_ACTION, fault_action
from interlock.leveling import to_table
from interlock.plain import BANNED as _BANNED
from interlock.schema import (
    Bid,
    ChangeResult,
    Cite,
    ExtractResult,
    InterfaceResult,
    InterfaceRun,
    LevelResult,
    RunInfo,
    SubmittalResult,
)

_RULES = {
    "fault_duty": "Screen short-circuit current using minimum %Z or construction tolerance (unknown: -10%); our 10% margin does not cover every motor load",
    "voltage_match": "Screen source voltage against the equipment maximum or load utilization rating, with matching phases and frequency; slash ratings not checked",
    "secondary_protection": "Screen main at 125% secondary FLA, next size up: NEC 450.3(A) above 1000 V primary, 450.3(B) otherwise (both if unknown); secondary protection not always required; table exceptions need review",
    "ups_bypass": "Check bypass voltage, frequency and wiring against the UPS input requirements; neutral depends on the feeder; generator frequency synchronisation not screened",
    "chiller_feeder": "Check feeder ampacity and overcurrent protection against the chiller ratings; Max Fuse permits fuses only; chiller short-circuit rating not checked",
    "generator_ats": "Screen ATS ratings; convert X″d to generator kVA base, then -10%; unknown base: lower bound, below rating: needs basis; WCR basis and utility-side fault current not checked",
    "ground_fault": "Confirm ground-fault protection of equipment on the main, or the exception that applies",
    "not_screened": "No Interlock rule covers this equipment pair; an engineer checks the connection",
}
_COLORS = {
    "complies": "C6EFCE", "PASS": "C6EFCE",
    "deviates": "FFEB9C", "INVESTIGATE": "FFEB9C",
    "missing": "D9D9D9", "needs_human": "D9D9D9", "INDETERMINATE": "D9D9D9",
}



def _name(doc: object) -> str:
    """Show a document by file name, never by where it sits on this machine."""
    return Path(str(doc)).name

def _wording(text: str) -> str:
    """Withhold prohibited source wording rather than silently altering an exact quote."""
    if _BANNED.search(text):
        return "needs_human: wording withheld; review the original source"
    return text


def _verified(cite: Cite | None) -> bool:
    return cite is not None and cite.verified and bool(cite.quote.strip())


def _inputs(result: InterfaceResult) -> str:
    return "; ".join(
        f'{i.package}.{i.name} = {i.value:g} {i.unit} '
        f'({_name(i.cite.doc)} p.{i.cite.page} "{_wording(i.cite.quote)}")'
        if _verified(i.cite) else f"{i.package}.{i.name}: needs verified input"
        for i in result.inputs
    )


def _checked(result: InterfaceResult) -> bool:
    """Derived values can be repeated only when all their input citations were checked."""
    return bool(result.inputs) and all(_verified(i.cite) for i in result.inputs)


def study_update_request(results: list[InterfaceResult], project: str = "") -> str | None:
    """Draft an update request for investigated interfaces; never send an e-mail."""
    investigations = [r for r in results if r.state == "INVESTIGATE"]
    if not investigations:
        return None
    paragraphs = [f"Subject: Fault study / interface check update requested: {_wording(project)}"]
    for result in investigations:
        checked = _checked(result)
        action = result.action
        if result.rule == "fault_duty" and action in (FAULT_ACTION, FAULT_CONFIRM_ACTION):
            action = fault_action(result.inputs)
        details = (
            f"Arithmetic: {result.calc or 'not supplied'}. "
            f"Result: {result.result if result.result is not None else 'not supplied'}; "
            f"limit: {result.limit if result.limit is not None else 'not supplied'}; "
            f"margin: {result.margin_pct if result.margin_pct is not None else 'not supplied'} %. "
            if checked else "Arithmetic, result, limit and margin withheld: needs verified inputs. "
        )
        paragraphs.append(_wording(
            f"{_RULES[result.rule]}. From {result.from_package} to {result.to_package}. "
            f"Inputs: {_inputs(result) or 'not supplied; confirm the input evidence'}. "
            f"{details}Assumptions: {'; '.join(result.assumptions) or 'not supplied; confirm with the engineer'}. "
            f"Requested action: {action or 'Review the interface and update the study before release'}".rstrip(".") + "."
        ))
    also = [r for r in results if r.state == "INDETERMINATE"]
    if also:
        paragraphs.append("Also needs input:\n" + "\n".join(_wording(
            f"{r.rule}, {r.from_package} to {r.to_package}: "
            + ("; ".join(r.needs) or "Confirm missing inputs with the engineer")
        ) for r in also))
    paragraphs.append(
        "Interlock did NOT check motor contribution, arc flash, ground faults, or the adopted code edition. "
        "This screen is not a fault study."
    )
    return "\n\n".join(paragraphs)


def _sheet(book: Workbook, name: str, headers: Sequence[str], rows: Iterable[Sequence[object]]) -> Worksheet:
    """Write every cell as inert data and apply the shared report formatting."""
    sheet = book.create_sheet(name)
    for row in (headers, *rows):
        sheet.append([None] * len(row))
        for column, value in enumerate(row, 1):
            cell = sheet.cell(sheet.max_row, column)
            if isinstance(value, str):
                value = _wording(value)
                if len(value) > 32000:
                    value = value[:32000 - len(" [truncated]")] + " [truncated]"
                cell.value = value
                cell.data_type = "s"  # PDF strings must never become Excel formulas.
            else:
                cell.value = value
            state = str(value).split(":", 1)[0].split(" (", 1)[0]
            if state in _COLORS:
                cell.fill = PatternFill("solid", fgColor=_COLORS[state])
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        width = max((len(line) for cell in column for line in str(cell.value or "").splitlines()), default=0)
        sheet.column_dimensions[column[0].column_letter].width = min(80, max(12, width + 2))
    return sheet


def _interface_rows(results: list[InterfaceResult]) -> list[list[object]]:
    return [[r.rule, r.from_package, r.to_package, r.state,
             r.result if _checked(r) else None, r.limit if _checked(r) else None,
             r.margin_pct if _checked(r) else None, r.calc if _checked(r) else "needs verified inputs",
             _inputs(r), "; ".join(r.assumptions), r.action, "; ".join(r.needs)] for r in results]


def to_xlsx(
    path: str | Path, *, extract: ExtractResult | None = None,
    submittals: Sequence[SubmittalResult] = (), interfaces: InterfaceRun | None = None,
    changes: ChangeResult | None = None, level: LevelResult | None = None,
    open_items: Sequence[dict] | None = None, as_of: str = "",
) -> Path:
    """Save supplied schema results, retaining their decisions and checked citations. With `open_items`
    (interlock.review.open_decisions: what still needs a person after the recorded decisions), the
    workbook opens on an "Open decisions" sheet; the review UI's download passes it."""
    path = Path(path)
    book = Workbook()
    book.remove(book.active)
    summary: list[list[object]] = []
    people: list[list[object]] = []
    runs: list[RunInfo] = []

    def needs(source: str, item: str, state: str, text: str) -> None:
        people.append([source, item, state, text])

    outputs = [extract, *submittals, interfaces, changes, level]
    for output in outputs:
        if output is None:
            continue
        runs.append(output.run)
        if output.error:
            needs("Summary", output.run.tool, "needs_human", output.error)

    requirements = extract.requirements if extract else []
    id_counts = Counter(r.id for r in requirements)
    by_id = {r.id: r for r in requirements if id_counts[r.id] == 1}
    summary.append(["Count", "Requirements", len(requirements)])
    if extract:
        summary.append(["Coverage", extract.coverage.line])
        for text in extract.needs_human:
            needs("Requirements" if requirements else "Summary", _name(extract.doc), "needs_human", text)
        for page in extract.coverage.empty_pages:
            needs("Summary", f"{_name(extract.doc)} p.{page}", "needs_human", "Page has no text layer")
        for text in extract.coverage.unaccounted:
            needs("Summary", _name(extract.doc), "needs_human", f"Unaccounted text: {text}")
    if requirements:
        _sheet(book, "Requirements", ["id", "page", "package", "parameter", "kind", "operator",
                                      "value", "value_max", "unit", "quote"], [
            [r.id, r.page, r.package, r.parameter, r.kind, r.operator,
             r.value if r.verified else None, r.value_max if r.verified else None,
             r.unit if r.verified else None, r.quote if r.verified else "needs verified quote"]
            for r in requirements
        ])
        for r in requirements:
            if not r.verified:
                needs("Requirements", r.id, "needs_human", "Verify requirement quote and values")
        for id_, count in id_counts.items():
            if count > 1:
                needs("Requirements", id_, "needs_human", "Ambiguous requirement id; confirm which requirement is intended")

    findings = [f for submittal in submittals for f in submittal.findings]
    for verdict in ("complies", "deviates", "missing", "needs_human"):
        summary.append(["Verdict", verdict, sum(f.verdict == verdict for f in findings)])
    finding_rows = []
    for f in findings:
        requirement = by_id.get(f.requirement_id)
        evidence = f.evidence if _verified(f.evidence) else None
        finding_rows.append([
            f.requirement_id, requirement.quote if requirement and requirement.verified else None,
            requirement.page if requirement and requirement.verified else None,
            _name(f.doc), f.verdict, f.confidence, evidence.page if evidence else None,
            evidence.quote if evidence else None, f.reason, f.decided_by, "; ".join(f.needs),
        ])
        if f.verdict == "needs_human" or (f.evidence is not None and evidence is None):
            needs("Findings", f"{_name(f.doc)}: {f.requirement_id}", "needs_human",
                  "; ".join(f.needs) or ("Verify evidence quote" if evidence is None else f.reason))
    if finding_rows:
        _sheet(book, "Findings", ["requirement id", "requirement quote", "spec page", "supplier doc",
                                  "verdict", "confidence", "evidence page", "evidence quote", "reason",
                                  "decided by", "what to check"], finding_rows)
    for submittal in submittals:
        for text in submittal.needs_human:
            needs("Findings" if findings else "Summary", _name(submittal.doc), "needs_human", text)

    results = [*(interfaces.results if interfaces else []), *(changes.rerun if changes else [])]
    for state in ("PASS", "INVESTIGATE", "INDETERMINATE"):
        summary.append(["Interface", state, sum(r.state == state for r in results)])
    if results:
        _sheet(book, "Interfaces", ["rule", "from", "to", "state", "result", "limit", "margin %",
                                    "calc", "inputs", "assumptions", "action", "needs"], _interface_rows(results))
    for result in results:
        if result.state != "PASS" or not _checked(result):
            text = "; ".join([result.action, *result.needs]).strip("; ")
            if not _checked(result):
                text = "; ".join(filter(None, [text, "Confirm verified input evidence"]))
            needs("Interfaces", f"{result.rule}:{result.from_package}->{result.to_package}",
                  "needs_human" if result.state == "PASS" else result.state, text or "Review interface")

    if changes:
        change_rows = [[c.type, c.class_, c.requirement, c.old.page if c.old else None,
                        c.old.text if c.old else None, c.new.page if c.new else None,
                        c.new.text if c.new else None, "; ".join(c.affected_findings),
                        "; ".join(c.affected_interfaces)] for c in changes.changes]
        if changes.repointed:
            if change_rows:
                change_rows.append([])
            change_rows.append(["Repoint table", "old page", "new page", "status"])
            change_rows.extend([r.id, r.old_page, r.new_page, r.status] for r in changes.repointed)
        if change_rows:
            sheet = _sheet(book, "Changes", ["type", "class", "requirement?", "old page", "old text", "new page",
                                            "new text", "affected findings", "affected interfaces"], change_rows)
            if changes.repointed:
                for cell in sheet[len(change_rows) - len(changes.repointed) + 1]:
                    cell.font = Font(bold=True)
        for text in changes.needs_human:
            needs("Changes" if change_rows else "Summary", "Change review", "needs_human", text)

    if level and (level.rows or level.award):
        bidders = list(dict.fromkeys(cell.bidder for row in level.rows for cell in row.cells))
        table = to_table(level.rows, [Bid(bidder=b, doc="") for b in bidders])
        bid_rows: list[list[object]] = [list(row) for row in table[1:]]
        if level.award:
            award = level.award
            bid_rows.extend([[], ["Award state", award.state], ["Bidder", award.bidder],
                             ["Reasons", "; ".join(award.reasons)]])
            for text in award.open_items:
                bid_rows.append(["Open item", text])
                needs("Bids", award.bidder or "Award", "needs_human", text)
            if award.ledger:
                # The converted column appears only when level_bids converted a bid to a base currency.
                converted = any(row.converted_total is not None for row in award.ledger)
                header: list[object] = ["Ledger", "currency", "base", "firm", "estimate", "known total",
                                        "not priced", "allowances (in base)", "notes"]
                bid_rows.extend([[], header + (["converted total"] if converted else [])])
                for row in award.ledger:
                    line: list[object] = [row.bidder, row.currency, row.base, row.firm, row.estimate,
                                          row.known_total, "; ".join(row.unknown_items), "; ".join(row.allowances),
                                          "; ".join(row.notes)]
                    bid_rows.append(line + ([row.converted_total] if converted else []))
            bid_rows.extend(["Supplier question", text] for text in award.questions)
        _sheet(book, "Bids", table[0], bid_rows)

    # Diagnostics from the tools themselves; decisions still owed are on "Open decisions".
    summary.append(["Count", "Hand-off notes", len(people)])
    if open_items is not None:
        summary.append(["Count", f"Open decisions{f' as of {as_of}' if as_of else ''}", len(open_items)])
    by_tool: dict[str, list[RunInfo]] = {}
    for run in runs:
        by_tool.setdefault(run.tool, []).append(run)
    for tool, entries in by_tool.items():
        summary.append(["Tool", tool, len(entries), sum(r.cost_usd for r in entries), sum(r.seconds for r in entries)])
    _sheet(book, "Summary", ["category", "item", "count", "cost USD", "seconds"], summary)
    book.move_sheet("Summary", offset=-book.sheetnames.index("Summary"))
    if people:
        _sheet(book, "Needs a person", ["source sheet", "item", "state", "what to check"], people)
    if open_items is not None:
        rows = [[i["tool"], i["item"], i["reason"], i["doc"], i["page"], i["quote"],
                 i.get("owner", ""), i.get("evidence_needed", ""), i.get("release_consequence", ""),
                 i["last_decision"]]
                for i in open_items] or [["", "No open decisions", "Every item that needed a person is resolved.",
                                          "", None, "", "", "", "", ""]]
        _sheet(book, "Open decisions", ["where", "item", "why it needs a person", "document", "page", "quote",
                                        "owner", "evidence needed", "release consequence", "latest decision"], rows)
        book.move_sheet("Open decisions", offset=-book.sheetnames.index("Open decisions"))
    book.save(path)
    book.close()
    return path
