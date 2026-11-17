"""Saved-quote proof, including report exclusions and untrusted output files."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from interlock import reverify


@pytest.fixture
def saved(tmp_path: Path) -> tuple[Path, Path]:
    """Keep page arrays outside predictions so only output quotes are counted."""
    doc = tmp_path / "ours_pages.json"
    doc.write_text(json.dumps(["OURS synthetic document for software tests. Capacity Rating: 500 kVA."]),
                   encoding="utf-8")
    pred = tmp_path / "run"
    pred.mkdir()
    (pred / "extract.json").write_text(json.dumps({"requirements": [{
        "doc": str(doc), "page": 1, "quote": "Capacity Rating: 500 kVA",
        "value": "500", "unit": "kVA", "verified": True}]}), encoding="utf-8")
    return pred, doc


def test_all_saved_quotes_valid(saved):
    pred, _ = saved
    assert reverify.reverify(pred) == {"total": 1, "found": 1, "failures": [],
                                      "summary": "1 of 1 quotes re-found"}


def test_edited_quote_has_filename_page_reason_and_no_absolute_path(saved):
    pred, doc = saved
    path = pred / "extract.json"
    payload = reverify.read_json(path)
    payload["requirements"][0]["quote"] = "Capacity Rating: 750 kVA"
    path.write_text(json.dumps(payload), encoding="utf-8")
    report = reverify.reverify(pred)
    assert report["found"] == 0 and report["total"] == 1
    assert report["failures"] == [{"file": "extract.json", "location": "$.requirements[0]",
                                   "doc": doc.name, "page": 1, "reason": "quote not found on page 1"}]
    assert str(doc.parent) not in json.dumps(report)
    assert doc.as_posix() not in json.dumps(report)


@pytest.mark.parametrize("unreadable", [False, True])
def test_damaged_output_is_a_failure_row(saved, monkeypatch, unreadable):
    pred, _ = saved
    path = pred / "extract.json"
    if unreadable:
        def denied(path):
            raise PermissionError(f"cannot read {path}")
        monkeypatch.setattr(reverify, "read_json", denied)
    else:
        path.write_text("{invalid JSON", encoding="utf-8")
    report = reverify.reverify(pred)
    row, = report["failures"]
    assert row["file"] == path.name and row["location"] == "$"
    assert row["doc"] == "" and row["page"] is None and row["reason"]
    assert str(pred) not in json.dumps(report)


def test_saved_reports_and_suffixes_are_excluded(saved):
    pred, _ = saved
    for name in ("reverify.json", "reverify_2.json", "scorecard.json", "scorecard_2.json"):
        (pred / name).write_text("{invalid old report", encoding="utf-8")
    assert reverify.reverify(pred)["summary"] == "1 of 1 quotes re-found"
    assert reverify.reverify(pred)["failures"] == []


def test_explicit_files_exclude_stale_predictions_and_keep_missing_files(saved):
    pred, _ = saved
    (pred / "stale.json").write_text("{invalid stale output", encoding="utf-8")
    report = reverify.reverify(pred, files=[pred / "extract.json", pred / "missing.json"])
    assert report["total"] == report["found"] == 1
    assert [row["file"] for row in report["failures"]] == ["missing.json"]


def test_missing_source_and_invalid_cite_do_not_leak_paths(saved):
    pred, doc = saved
    doc.unlink()
    report = reverify.reverify(pred)
    assert report["failures"] and str(doc.parent) not in json.dumps(report)
    payload = reverify.read_json(pred / "extract.json")
    payload["requirements"][0]["page"] = 0
    (pred / "extract.json").write_text(json.dumps(payload), encoding="utf-8")
    report = reverify.reverify(pred)
    assert report["failures"] and str(doc.parent) not in json.dumps(report)


def test_cli_can_reverify_without_repository_eval(saved, monkeypatch, capsys):
    import sys

    from interlock import server

    pred, _ = saved
    monkeypatch.setitem(sys.modules, "eval", None)
    assert server.cli(["reverify", str(pred)]) == 0
    assert "1 of 1 quotes re-found" in capsys.readouterr().out


def test_scorecard_damaged_prediction_messages_do_not_include_paths(saved):
    from eval.scorecard import score_set

    pred, doc = saved
    report = score_set(doc.parent / "ours_missing_gold", pred)
    assert report["issues"]
    assert report["gold"] == "ours_missing_gold" and report["pred"] == pred.name
    assert json.dumps(str(doc.parent))[1:-1] not in json.dumps(report)
