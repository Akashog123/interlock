"""Saved-quote proof, including report exclusions and untrusted output files."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from interlock import docs, reverify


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


def test_saved_backslash_document_on_non_windows(saved, monkeypatch):
    pred, doc = saved
    monkeypatch.chdir(doc.parent)
    monkeypatch.setattr(docs.doc_path, "__defaults__", (False,))
    folder = doc.parent / "pages"
    folder.mkdir()
    doc.rename(folder / doc.name)
    path = pred / "extract.json"
    payload = reverify.read_json(path)
    payload["requirements"][0]["doc"] = "pages\\" + doc.name
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert reverify.pages_for("pages\\" + doc.name) == docs.load(folder / doc.name)
    assert reverify.reverify(pred)["summary"] == "1 of 1 quotes re-found"


@pytest.mark.parametrize(("quote", "value", "unit", "reason"), [
    ("Capacity Rating: 500 kVA", "500", "kVA", None),
    ("Capacity Rating: 0.5 MVA", "500", "kVA", None),  # saved values are canonical: an SI prefix step
    ("Primary Voltage: 13.8 kV", "13800", "V", None),
    ("Pipe cap, 1/2-inch minimum", "0.5", "inch", None),
    ("Washer, 1-1/2 inch", "1.5", "inch", None),
    ("Capacity Rating: 0.5 MVA", "50", "kVA", "quote does not contain the value"),
    ("Capacity Rating: 0.5 MVA; printed equivalent 500 kVA", "500", "kVA", None),
    ("Current: 65,000 A", "65000", "A", None),
    ("Current: 65000 A", "65,000", "A", None),
    ("Impedance: 15.75 %", "5.75", "%", "quote does not contain the value"),
    ("Current: 650 A", "65", "A", "quote does not contain the value"),
    ("Impedance: 5.750 %", "5.75", "%", None),
    ("Temperature: -5 C", "5", "C", "quote does not contain the value"),
    ("Current: .5 A", "0.5", "A", None),
    ("Price: 1,000 USD", 1000, "USD", None),
    ("Price: 1,000 USD", 2000, "USD", "quote does not contain the value"),
    ("Protection fitted", 1, "bool", None),
])
def test_printed_numeric_tokens(saved, quote, value, unit, reason):
    _, doc = saved
    doc.write_text(json.dumps(["OURS synthetic page for independent verification. " + quote]), encoding="utf-8")
    cite = {"doc": str(doc), "page": 1, "quote": quote}
    assert reverify.verify_citation(cite, {"value": value, "unit": unit}) == reason
    assert reverify.verify_citation(dict(cite, value=value, unit=unit), {}) == reason


def test_unit_conversion_is_independent_of_evidence(saved):
    from interlock import evidence
    from interlock.schema import Cite

    _, doc = saved
    quote = "Length: 1 ft"  # the production parser converts feet to inches; an SI prefix step cannot
    pages = ["OURS synthetic page for independent verification. " + quote]
    doc.write_text(json.dumps(pages), encoding="utf-8")
    cite = Cite(doc=str(doc), page=1, quote=quote)
    assert evidence.check_cite(cite, pages, "12", "in").ok
    assert reverify.verify_citation(cite.model_dump(), {"value": "12", "unit": "in"}) == \
        "quote does not contain the value"


def test_recheck_does_not_trust_production_matcher(saved, monkeypatch):
    from interlock import evidence

    _, doc = saved
    def accept_everything(*args, **kwargs):
        return evidence.CiteCheck(True, 1, "quote verified")
    monkeypatch.setattr(evidence, "check_cite", accept_everything)
    raw = {"doc": str(doc), "page": 1, "quote": "An invented quote absent from this page."}
    assert reverify.verify_citation(raw, {}) == "quote not found on page 1"


@pytest.mark.parametrize(("pages", "page", "quote", "reason"), [
    (["OURS synthetic page. " + "x" * 60], 1, "", "quote is empty"),
    (["OURS synthetic page. " + "x" * 60], 1, "...", "quote contains an ellipsis"),
    (["OURS synthetic page. " + "x" * 60], 2, "quote", "page is out of range"),
    ([""], 1, "quote", "page has no text layer"),
    (["x" * 60, "quote " + "x" * 60], 1, "quote", "quote is on page 2, not saved page 1"),
    (["x" * 60, "quote " + "x" * 60, "quote " + "x" * 60], 1, "quote", "quote is ambiguous across pages"),
    (["OURS synthetic typography: \u201cRated\u201d\u00a0500\n kVA. " + "x" * 60], 1, '"rated" 500 kVA', None),
])
def test_independent_page_matching(saved, pages, page, quote, reason):
    _, doc = saved
    doc.write_text(json.dumps(pages), encoding="utf-8")
    assert reverify.verify_citation({"doc": str(doc), "page": page, "quote": quote}, {}) == reason


def test_range_checks_both_printed_endpoints(saved):
    _, doc = saved
    raw = {"doc": str(doc), "page": 1, "quote": "Capacity Rating: 500 kVA"}
    assert reverify.verify_citation(raw, {"value": "500", "value_max": "750", "unit": "kVA"}) == \
        "quote does not contain the value"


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
    for name in ("reverify.json", "reverify_2.json", "scorecard.json", "scorecard_2.json", "summary.json"):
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


@pytest.mark.parametrize("quote,value,unit", [
    ("Minimum: 0 degrees F.", "0", "degF"), ("Maximum: 100 degrees F.", "100", "degF"),
    ("Temperature: -20 degrees F", "-20", "degF"),
    ("Temperature: minus 30 degrees F", "-30", "degF"),
    ("Control voltage: 24 VDC", "24", "VDC"), ("Control voltage: 120 volts AC", "120", "VAC"),
    ("Control voltage: 0.024 kVDC", "24", "VDC"),
    ("steady state modulation not exceeding plus 1/2%", "0.5", "%"),
])
def test_reverify_new_quantity_spellings(saved, quote, value, unit):
    _, doc = saved
    doc.write_text(json.dumps(["OURS synthetic page for independent verification. " + quote]), encoding="utf-8")
    cite = {"doc": str(doc), "page": 1, "quote": quote}
    assert reverify.verify_citation(cite, {"value": value, "unit": unit}) is None


def test_reverify_sign_word_does_not_prove_positive_value(saved):
    _, doc = saved
    quote = "Temperature: minus 30 degrees F"
    doc.write_text(json.dumps(["OURS synthetic page for independent verification. " + quote]), encoding="utf-8")
    cite = {"doc": str(doc), "page": 1, "quote": quote}
    assert reverify.verify_citation(cite, {"value": "30", "unit": "degF"}) == "quote does not contain the value"


def test_reverify_reads_number_words(saved):
    _, doc = saved
    quote = "Furnish spare parts sufficient for one year of operation."
    doc.write_text(json.dumps(["OURS synthetic page for independent verification. " + quote]), encoding="utf-8")
    cite = {"doc": str(doc), "page": 1, "quote": quote}
    assert reverify.verify_citation(cite, {"value": "1", "unit": "year"}) is None
    assert reverify.verify_citation(cite, {"value": "2", "unit": "year"}) == "quote does not contain the value"


@pytest.mark.parametrize("value, unit, ok", [("1500", "kVA", True), ("1500", "V", False), ("1.5", "kVA", False),
                                             ("1.5", "MVA", True), ("1500000", "VA", True), ("1500", "%", False)])
def test_reverify_reads_each_number_in_its_own_printed_unit(tmp_path, value, unit, ok):
    """Codex review C17: a saved value must match the number in the unit printed after it."""
    from interlock.reverify import verify_citation
    doc = tmp_path / "ours_ratings.json"
    doc.write_text(json.dumps(["Capacity Rating: 1500 kVA\nGeneral equipment information for this unit."]), encoding="utf-8")
    raw = {"doc": str(doc), "page": 1, "quote": "Capacity Rating: 1500 kVA", "verified": True, "value": value, "unit": unit}
    assert (verify_citation(raw, {}) is None) is ok


@pytest.mark.parametrize("quote, value, unit, ok", [
    # Live EBMUD run, 27 Nov: the production answer was right and the recheck refused it.
    ("fully rated for a short circuit current of 65,000 rms symmetrical amperes", "65", "kA", True),
    ("fully rated for a short circuit current of 65,000 rms symmetrical amperes", "65", "%", False),
    ("fully rated for a short circuit current of 65,000 rms symmetrical amperes", "65", "kV", False),
    ("a rating of 480 volts at the service", "0.48", "kV", True),
    ("Noise: ≤59 dBA @ 3 ft", "≤59", "dBA", True),
    ("Noise: ≤59 dBA @ 3 ft", "≤58", "dBA", False),
    ("Noise: ≤59 dBA @ 3 ft", "≤", "dBA", False),
    ("Control power: 120 VDC", "120", "VAC", False),
])
def test_reverify_reads_spelled_units_and_printed_bounds(tmp_path, quote, value, unit, ok):
    from interlock.reverify import verify_citation
    doc = tmp_path / "ours_live_shapes.json"
    doc.write_text(json.dumps([quote + "\nGeneral equipment information for this unit."]), encoding="utf-8")
    raw = {"doc": str(doc), "page": 1, "quote": quote, "verified": True, "value": value, "unit": unit}
    assert (verify_citation(raw, {}) is None) is ok


@pytest.mark.parametrize("printed", ["Impedance: 15.75 %", "Impedance: -5.75 %"])
def test_reverify_does_not_find_a_quote_cut_out_of_a_longer_number(tmp_path, printed):
    from interlock.reverify import verify_citation
    doc = tmp_path / "ours_z.json"
    doc.write_text(json.dumps([printed + "\nGeneral equipment information for this unit."]), encoding="utf-8")
    raw = {"doc": str(doc), "page": 1, "quote": "5.75 %", "verified": True, "value": "5.75", "unit": "%"}
    assert "not found" in (verify_citation(raw, {}) or "")
