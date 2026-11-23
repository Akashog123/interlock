"""Excel round-trip for the person check of gold labels (eval/label_sheet.py)."""
import json
import shutil
import sys
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import label_sheet

SELFTEST = Path(__file__).resolve().parents[1] / "eval/gold/ours_selftest"


def _set(tmp_path: Path) -> Path:
    gold = tmp_path / "ours_selftest"
    shutil.copytree(SELFTEST, gold)
    return gold


def _mark(xlsx: Path, mark: str, edit=None) -> None:
    wb = load_workbook(xlsx)
    for ws in wb.worksheets[1:]:
        col = [c.value for c in ws[1]].index("CHECK") + 1
        for row in range(2, ws.max_row + 1):
            ws.cell(row, col, mark)
        if edit:
            edit(ws)
    wb.save(xlsx)


def test_round_trip_keeps_labels_and_records_checker(tmp_path):
    gold = _set(tmp_path)
    before = label_sheet.read_jsonl(gold / "requirements.jsonl")
    _mark(label_sheet.export(gold), "ok")
    assert label_sheet.import_(gold, "A. Person") == []
    assert label_sheet.read_jsonl(gold / "requirements.jsonl") == before
    assert json.loads((gold / "set.json").read_text(encoding="utf-8"))["checked_by"] == "A. Person"


def test_unchecked_row_blocks_import(tmp_path):
    gold = _set(tmp_path)
    original = (gold / "requirements.jsonl").read_text(encoding="utf-8")
    _mark(label_sheet.export(gold), "")
    problems = label_sheet.import_(gold, "A. Person")
    assert problems and all("CHECK is empty" in p for p in problems)
    assert (gold / "requirements.jsonl").read_text(encoding="utf-8") == original


def test_edited_quote_must_be_on_its_page(tmp_path):
    gold = _set(tmp_path)

    def bad_quote(ws):
        if ws.title == "Requirements":
            ws.cell(2, 3, "text that is on no page at all")
    _mark(label_sheet.export(gold), "fixed", bad_quote)
    assert any("quote not on spec page" in p for p in label_sheet.import_(gold, "A. Person"))


def test_deleted_requirement_with_findings_left_is_refused(tmp_path):
    gold = _set(tmp_path)

    def delete_first(ws):
        if ws.title == "Requirements":
            ws.cell(2, [c.value for c in ws[1]].index("CHECK") + 1, "delete")
    _mark(label_sheet.export(gold), "ok", delete_first)
    assert any("no such requirement" in p for p in label_sheet.import_(gold, "A. Person"))


def test_fields_the_sheet_does_not_show_survive_import(tmp_path):
    """doc and note are not sheet columns; an import must not drop them."""
    gold = _set(tmp_path)
    rows = label_sheet.read_jsonl(gold / "requirements.jsonl")
    rows = [{"id": r["id"], "doc": "ours_spec", **{k: v for k, v in r.items() if k != "id"}, "note": "kept"} for r in rows]
    label_sheet.write_jsonl(gold / "requirements.jsonl", rows)
    _mark(label_sheet.export(gold), "ok")
    assert label_sheet.import_(gold, "A. Person") == []
    assert label_sheet.read_jsonl(gold / "requirements.jsonl") == rows
