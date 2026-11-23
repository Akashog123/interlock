"""Round-trip a gold set through Excel so a person can check every label line.

    python eval/label_sheet.py export eval/gold/vre_gen            # writes eval/gold/vre_gen/CHECK_vre_gen.xlsx
    python eval/label_sheet.py import eval/gold/vre_gen --checker "Name"

The checker marks every row ok / fixed / delete in the CHECK column, editing values in place
when fixing. Import refuses an unchecked row or a quote that is not on its page, then rewrites
requirements.jsonl and findings.jsonl and records checked_by in set.json (LABELS.md: an AI
draft counts as gold only after a person has checked every line).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from interlock import docs

REQ_COLS = ["id", "page", "quote", "kind", "scope", "parameter", "operator", "value", "value_max", "unit", "why"]
FIND_COLS = ["requirement", "doc", "verdict", "page", "quote", "why"]
CHECK = ["CHECK", "CHECKER NOTE"]
MARKS = {"ok", "fixed", "delete"}
HOW = """How to check (one row at a time, PDF open beside you)
1. Requirements sheet: is this something the supplier must provide, meet or do? Is the quote on that page?
   Are kind, operator, value and unit right? Missing requirements: add a row at the bottom with a new id.
2. Each Findings sheet: is the verdict right for that supplier document?
   complies / deviates need the supplier's page and an exact quote. missing = not stated anywhere.
   unclear = a careful person could not decide from the document alone.
3. Put ok, fixed (you edited the row) or delete in CHECK for EVERY row. Grey columns are context only.
Do not look at Interlock's output for these documents while checking."""


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _sheet(wb: Workbook, title: str, cols: list[str], rows: list[dict], context: dict[str, str] | None = None):
    ws = wb.create_sheet(title)
    head = cols + (["requirement quote"] if context is not None else []) + CHECK
    ws.append(head)
    for r in rows:
        extra = [context.get(r["requirement"], "")] if context is not None else []
        ws.append([r.get(c) for c in cols] + extra + ["", ""])
    grey, yellow = PatternFill("solid", fgColor="DDDDDD"), PatternFill("solid", fgColor="FFF2B3")
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = yellow if cell.value in CHECK else PatternFill()
    if context is not None:
        for row in ws.iter_rows(min_row=2, min_col=len(cols) + 1, max_col=len(cols) + 1):
            row[0].fill = grey
    marks = DataValidation(type="list", formula1='"ok,fixed,delete"', allow_blank=True)
    ws.add_data_validation(marks)
    marks.add(f"{ws.cell(1, head.index('CHECK') + 1).column_letter}2:"
              f"{ws.cell(1, head.index('CHECK') + 1).column_letter}2000")
    for col, width in zip(ws.columns, [10] * len(head)):
        name = col[0].value
        ws.column_dimensions[col[0].column_letter].width = 60 if name in {"quote", "requirement quote", "why", "CHECKER NOTE"} else width
        for cell in col[1:]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "B2"


def export(gold: Path) -> Path:
    reqs, finds = read_jsonl(gold / "requirements.jsonl"), read_jsonl(gold / "findings.jsonl")
    wb = Workbook()
    wb.active.title = "How to check"
    for line in HOW.splitlines():
        wb.active.append([line])
    wb.active.column_dimensions["A"].width = 110
    _sheet(wb, "Requirements", REQ_COLS, reqs)
    context = {r["id"]: r["quote"] for r in reqs}
    for doc in sorted({f["doc"] for f in finds}):
        _sheet(wb, f"Findings {doc}"[:31], FIND_COLS, [f for f in finds if f["doc"] == doc], context)
    out = gold / f"CHECK_{gold.name}.xlsx"
    wb.save(out)
    return out


def _rows(ws, cols: list[str]) -> tuple[list[dict], list[str]]:
    """Checked rows as label dicts, plus a problem line for each unchecked or bad mark."""
    head = [c.value for c in ws[1]]
    kept, problems = [], []
    for n, values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        row = dict(zip(head, values))
        if all(row.get(c) in (None, "") for c in cols):
            continue
        mark = str(row.get("CHECK") or "").strip().lower()
        if mark not in MARKS:
            problems.append(f"{ws.title} row {n}: CHECK is {mark or 'empty'}")
        elif mark != "delete":
            label = {c: row[c] for c in cols if row.get(c) not in (None, "")}
            for key in ("page",):
                if key in label:
                    label[key] = int(label[key])
            for key in ("value", "value_max"):
                if key in label:
                    label[key] = str(label[key])
            kept.append(label)
    return kept, problems


def _pages(gold: Path, doc: str) -> list[str]:
    """Page texts for a label doc: a page-list JSON beside the labels (synthetic sets) or data/raw."""
    local = gold / f"{doc}.json"
    return docs.load(local if local.exists() else doc)


def _merged(old: dict, checked: dict) -> dict:
    """Checked sheet values win; fields the sheet does not show are kept from the old label."""
    hidden = {k: v for k, v in old.items() if k not in REQ_COLS}
    order = [k for k in old if k in hidden or k in checked] + [k for k in checked if k not in old]
    return {k: checked.get(k, hidden.get(k)) for k in order}


def import_(gold: Path, checker: str) -> list[str]:
    meta = json.loads((gold / "set.json").read_text(encoding="utf-8"))
    wb = load_workbook(gold / f"CHECK_{gold.name}.xlsx")
    reqs, problems = _rows(wb["Requirements"], REQ_COLS)
    finds = []
    for ws in wb.worksheets:
        if ws.title.startswith("Findings "):
            rows, bad = _rows(ws, FIND_COLS)
            finds += rows
            problems += bad
    ids = [r["id"] for r in reqs]
    problems += [f"duplicate requirement id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    spec = _pages(gold, meta["spec"]["doc"])
    for r in reqs:
        if not 1 <= r.get("page", 0) <= len(spec) or not docs.on_page(r.get("quote", ""), spec[r["page"] - 1]):
            problems.append(f"requirement {r['id']}: quote not on spec page {r['page']}")
    for f in finds:
        if f["requirement"] not in ids:
            problems.append(f"finding {f['requirement']}/{f['doc']}: no such requirement (deleted?)")
        if f.get("verdict") not in {"complies", "deviates", "missing", "unclear"}:
            problems.append(f"finding {f['requirement']}/{f['doc']}: verdict {f.get('verdict')!r}")
        if f.get("verdict") in {"complies", "deviates"}:
            pages = _pages(gold, f["doc"])
            page = f.get("page")
            if not page or not 1 <= page <= len(pages) or not docs.on_page(f.get("quote", ""), pages[page - 1]):
                problems.append(f"finding {f['requirement']}/{f['doc']}: quote not on page {page}")
    have = {(f["requirement"], f["doc"]) for f in finds}
    problems += [f"requirement {i} has no finding for {d}" for i in ids for d in meta["submittals"] if (i, d) not in have]
    if problems:
        return problems
    # The sheet shows only REQ_COLS; fields it does not show (doc, note) come back from the labels
    # it was exported from, in their original order. A row added in the sheet gets the spec's doc.
    before = {r["id"]: r for r in read_jsonl(gold / "requirements.jsonl")}
    reqs = [_merged(before.get(r["id"], {"doc": meta["spec"]["doc"]}), r) for r in reqs]
    write_jsonl(gold / "requirements.jsonl", reqs)
    write_jsonl(gold / "findings.jsonl", finds)
    meta["checked_by"] = checker
    (gold / "set.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["export", "import"])
    parser.add_argument("gold", type=Path)
    parser.add_argument("--checker", help="name of the person who checked every row (import)")
    args = parser.parse_args(argv)
    if args.action == "export":
        print(export(args.gold))
        return 0
    if not args.checker:
        parser.error("import needs --checker")
    problems = import_(args.gold, args.checker)
    for p in problems:
        print(p)
    print("imported" if not problems else f"{len(problems)} problems; nothing written")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
