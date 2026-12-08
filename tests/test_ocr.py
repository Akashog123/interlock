"""Scanned pages: OCR finds the text, a person confirms every quote and number on the page image."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pymupdf
import pytest
from starlette.testclient import TestClient
from test_service import tmp_path as scratch_path
from test_submittal import PADDING, FakeLLM, candidate, located, requirement

from interlock import api, docs, evidence, extract, llm, reverify, submittal
from interlock.schema import Cite, Evidence, Finding

tmp_path = scratch_path
WORDS = [[72.0, 90.0, 108.0, 101.0, "Rated"], [113.0, 90.0, 132.0, 101.0, "7.2"],
         [137.0, 90.0, 156.0, 101.0, "kW"]]


def _engine() -> bool:
    try:
        return bool(pymupdf.get_tessdata())
    except Exception:  # noqa: BLE001
        return False


needs_engine = pytest.mark.skipif(not _engine(), reason="OCR language data (TESSDATA_PREFIX) is not installed")


SCANNED = "Rated 7.2 kW at 240 VAC for indoor and outdoor charging stations"


def scanned_pdf(path: Path, text: str = SCANNED, size: tuple[float, float] = (612, 792),
                native: str = "Page one prints its ratings in the text layer of this test document.") -> Path:
    """Page 1 has a text layer; page 2 is the same kind of text as a picture only."""
    source = pymupdf.open()
    drawn = source.new_page(width=size[0], height=size[1])
    drawn.insert_text((72, 100), text, fontsize=14)
    picture = drawn.get_pixmap(dpi=200 if size[0] < 1000 else 20)
    out = pymupdf.open()
    out.new_page().insert_text((72, 100), native, fontsize=11)
    page = out.new_page(width=size[0], height=size[1])
    page.insert_image(page.rect, pixmap=picture)
    out.save(path)
    return path


@pytest.fixture
def data(tmp_path, monkeypatch):
    """Page caches and OCR records go to a scratch folder, never the shared data folder."""
    monkeypatch.setattr(docs, "DATA", tmp_path / "data")
    monkeypatch.delenv("INTERLOCK_OCR", raising=False)
    return tmp_path


@needs_engine
def test_ocr_only_on_image_pages(data, monkeypatch):
    pdf = scanned_pdf(data / "scan.pdf")
    pages = docs.load(pdf)
    assert "240" in pages[1] and "Rated" in pages[1]
    assert pages[0].startswith("Page one prints")  # the text page is as printed, not OCR'd
    assert list(docs.ocr_pages(pdf)) == [2] and docs.empty_pages(pages) == []
    monkeypatch.setenv("INTERLOCK_OCR", "0")
    assert docs.empty_pages(docs.load(pdf)) == [2] and docs.ocr_pages(pdf) == {}


def test_text_only_pdf_never_ocrd(data, monkeypatch):
    """Recorded answers are keyed on page text: a PDF with a text layer on every page is unchanged."""
    def no_ocr(*args, **kwargs):
        pytest.fail("a text page was sent to OCR")
    monkeypatch.setattr(pymupdf.Page, "get_textpage_ocr", no_ocr)
    pdf = data / "text.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 100), "Capacity Rating: 500 kVA, with enough text to be a page.")
    document.save(pdf)
    assert docs.load(pdf, ocr=True) == docs.load(pdf, ocr=False)
    assert not list((data / "data" / "text").glob("*.ocr1*.json"))
    monkeypatch.setattr(docs, "ocr_enabled", lambda: True)
    assert docs.ocr_pages(pdf) == {}


def test_ocr_engine_absent_or_switched_off(monkeypatch):
    monkeypatch.setenv("INTERLOCK_OCR", "0")
    assert not docs.ocr_enabled()
    monkeypatch.delenv("INTERLOCK_OCR")
    monkeypatch.setattr(docs, "_tessdata", lambda prefix: False)
    assert not docs.ocr_enabled()


def fake_ocr(seen: list[int]):
    def read(page, full=True, dpi=None, language=None, **kwargs):
        seen.append(dpi)
        return page.get_textpage()  # stands in for the engine: an empty text page
    return read


def test_ocr_pixel_cap(data, monkeypatch):
    seen: list[int] = []
    monkeypatch.setattr(pymupdf.Page, "get_textpage_ocr", fake_ocr(seen))
    docs.load(scanned_pdf(data / "sheet.pdf", size=(3080, 2592)), ocr=True)
    assert len(seen) == 1 and (3080 / 72 * seen[0]) * (2592 / 72 * seen[0]) <= 25e6
    assert docs.ocr_dpi(612, 792) == 300


def test_ocr_page_limit(data, monkeypatch):
    seen: list[int] = []
    monkeypatch.setattr(pymupdf.Page, "get_textpage_ocr", fake_ocr(seen))
    monkeypatch.setenv("INTERLOCK_OCR_MAX_PAGES", "0")
    pages = docs.load(scanned_pdf(data / "scan.pdf"), ocr=True)
    assert seen == [] and docs.empty_pages(pages) == [2]  # past the limit: still a page with no text layer


@pytest.fixture
def ocr_page_two(monkeypatch):
    monkeypatch.setattr(docs, "ocr_pages", lambda doc: {2: WORDS})


@pytest.mark.parametrize("value, unit", [("7.2", "kW"), (None, None)])
def test_ocr_page_cite_needs_human(ocr_page_two, value, unit):
    pages = ["Native text page " + "x" * 60, "Rated 7.2 kW " + "x" * 60]
    check = evidence.check_cite(Cite(doc="x", page=2, quote="Rated 7.2 kW"), pages, value=value, unit=unit)
    assert not check.ok and check.needs_human and check.reason.startswith("page was read by OCR")
    allowed = evidence.check_cite(Cite(doc="x", page=2, quote="Rated 7.2 kW"), pages, value, unit, ocr=True)
    assert allowed.ok and allowed.ocr


def test_page_correction_onto_ocr_page_rejected(ocr_page_two):
    pages = ["Native text page " + "x" * 60, "Rated 7.2 kW " + "x" * 60]
    check = evidence.check_cite(Cite(doc="x", page=1, quote="Rated 7.2 kW"), pages, "7.2", "kW")
    assert not check.ok and check.page == 2 and check.reason == evidence.OCR_PAGE


def test_ocr_page_fails_reverify(tmp_path, ocr_page_two):
    doc = tmp_path / "ours_scan.json"
    doc.write_text(json.dumps(["Native " + "x" * 60, "Rated 7.2 kW " + "x" * 60]), encoding="utf-8")
    assert reverify.verify_citation({"doc": str(doc), "page": 2, "quote": "Rated 7.2 kW"}, {}) == "page was read by OCR"
    assert reverify.verify_citation({"doc": str(doc), "page": 1, "quote": "Native"}, {}) is None


def test_page_image_highlights_ocr_words(data, monkeypatch):
    pdf = scanned_pdf(data / "scan.pdf")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(data))
    monkeypatch.setenv("INTERLOCK_RUNS", str(data / "runs"))
    monkeypatch.setattr(docs, "ocr_pages", lambda doc: {2: WORDS})
    api._render.cache_clear()
    client = TestClient(api.create_app(), base_url="http://localhost:8770")
    found = client.get("/api/page", params={"doc": str(pdf), "page": 2, "quote": "Rated 7.2 kW"})
    assert found.status_code == 200
    assert found.headers["x-highlight"] == "found" and found.headers["x-text-source"] == "ocr"
    printed = client.get("/api/page", params={"doc": str(pdf), "page": 1, "quote": "Page one prints"})
    assert printed.headers["x-highlight"] == "found" and printed.headers["x-text-source"] == "pdf"
    assert api._find_ocr(WORDS, "rated 7.2 kw.") and not api._find_ocr(WORDS, "Rated 9.2 kW")


def test_ocr_requirement_handoff_carries_quote(tmp_path, monkeypatch):
    from test_extract import FakeClient, document, proposed

    for name in list(os.environ):  # no recorded-answer cache, key or offline switch from the shell
        if name.startswith(("INTERLOCK_", "OPENAI_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("INTERLOCK_MODEL", "test-model")
    monkeypatch.setenv("INTERLOCK_CONCURRENCY", "1")
    monkeypatch.setattr(llm, "OpenAI", lambda **kw: pytest.fail("network is prohibited"))
    monkeypatch.setattr(docs, "ocr_pages", lambda doc: {2: WORDS})
    monkeypatch.chdir(tmp_path)
    quote = "Capacity Rating: 500 kVA"
    path = document("A native page of general context that is long enough to be read as text.",
                    f"{quote}. This scanned paragraph supplies context for this specification.")
    proposal = proposed(quote)
    fake = FakeClient(lambda items: {"units": [
        {"id": item["id"], "requirements": [proposal], "category": None} if docs.on_page(quote, item["text"])
        else {"id": item["id"], "requirements": [], "category": "informational"} for item in items]})
    result = extract.extract_requirements(path, llm=llm.LLM(client=fake))
    assert result.requirements == [] and result.coverage.ocr_pages == [2] and result.coverage.empty_pages == []
    assert any(note.startswith("U") and evidence.OCR_PAGE in note and f'"{quote}"' in note
               for note in result.needs_human)


# Submittal: OCR pages are read for a suggestion and searched like blank pages for absence.

def screen(monkeypatch, pages, req=None, model=None):
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    monkeypatch.setenv("INTERLOCK_CONCURRENCY", "1")
    monkeypatch.setattr(docs, "load", lambda doc: pages)
    return submittal.check_submittal([req or requirement()], "ours_supplier", "ours_package",
                                     "transformer", model or FakeLLM())


def test_numeric_finding_on_ocr_page_is_a_suggestion(monkeypatch, ocr_page_two):
    pages = [PADDING, "Capacity Rating: 500 kVA" + PADDING]
    result = screen(monkeypatch, pages, model=FakeLLM(numeric=[located(**candidate("500", page=2))]))
    finding = result.findings[0]
    assert finding.verdict == "needs_human" and finding.confidence == submittal.HANDOFF_CONFIDENCE
    assert finding.reason.startswith("page 2 read by OCR; suggested: complies, 500 kVA;")
    assert '"Capacity Rating: 500 kVA"' in finding.reason and finding.evidence.page == 2
    assert any("suggested: complies" in note for note in result.needs_human)


def test_words_and_standard_findings_on_ocr_page_are_suggestions(monkeypatch, ocr_page_two):
    req = requirement(kind="words", operator="text", quote="Furnish lugs", parameter="")
    item = {"id": "R1", "judgment": "complies", "page": 2, "quote": "The lug is supplied.", "confidence": .9,
            "reason": "quoted"}
    words = screen(monkeypatch, [PADDING, "The lug is supplied." + PADDING], req, FakeLLM(words=[item])).findings[0]
    assert words.verdict == "needs_human" and "suggested: complies;" in words.reason
    req = requirement(operator="standard", standard="IEEE C57.12.00")
    pages = [PADDING, "Designed and tested in accordance with IEEE C57.12.00." + PADDING]
    standard = screen(monkeypatch, pages, req).findings[0]
    assert standard.verdict == "needs_human" and "suggested: complies;" in standard.reason


def test_standard_search_counts_ocr_page_as_incomplete(monkeypatch, ocr_page_two):
    """Blank-page site 2: a standard not found while a page was read by OCR is not 'missing'."""
    req = requirement(operator="standard", standard="IEEE C57.12.00")
    finding = screen(monkeypatch, [PADDING, PADDING], req).findings[0]
    assert finding.verdict == "needs_human"
    assert finding.reason == "standard search incomplete: a page has no text layer or was read by OCR"


def test_not_found_with_ocr_page_is_not_missing(monkeypatch, ocr_page_two):
    """Blank-page site 3: absence is in doubt when a page was read by OCR."""
    finding = screen(monkeypatch, [PADDING, PADDING], model=FakeLLM(numeric=[located(found=False, value=None)])).findings[0]
    assert finding.verdict == "needs_human"
    assert "page(s) 2 have no text layer or were read by OCR" in finding.reason


def test_competing_value_on_ocr_page_treated_like_blank(monkeypatch, ocr_page_two):
    """Blank-page site 1: an OCR'd number is not read as a competing rating, as a blank page is not."""
    quote = "Short-circuit rating: 65 kA"
    req = requirement(quote="Short-circuit rating shall be at least 65 kA.", parameter="sccr_ka",
                      operator=">=", value="65", unit="kA")
    model = FakeLLM(numeric=[located(**candidate("65", "kA", quote))])
    finding = screen(monkeypatch, [quote + PADDING, "Short-circuit current rating: 42 kA" + PADDING], req,
                     model).findings[0]
    assert finding.verdict == "complies" and "42" not in finding.reason


def test_recheck_caps_supplied_finding_on_ocr_page(ocr_page_two):
    pages = [PADDING, "Capacity Rating: 500 kVA" + PADDING]
    supplied = Finding(requirement_id="R1", doc="ours_supplier", verdict="complies", confidence=.95,
                       evidence=Evidence(doc="ours_supplier", page=2, quote="Capacity Rating: 500 kVA",
                                         verified=True, value="500", unit="kVA"),
                       reason="supplied", decided_by="model")
    rechecked = submittal.recheck(requirement(), supplied, pages)
    assert rechecked.verdict == "needs_human" and "suggested: complies, 500 kVA" in rechecked.reason


def test_package_rating_on_ocr_page_is_not_used(monkeypatch, ocr_page_two):
    rating = {"name": "kva", "page": 2, "quote": "Capacity Rating: 500 kVA", "value": "500", "unit": "kVA"}
    result = screen(monkeypatch, [PADDING, "Capacity Rating: 500 kVA" + PADDING], model=FakeLLM(ratings=[rating]))
    assert result.package.values["kva"] is None
    assert any(evidence.OCR_PAGE in note for note in result.needs_human)


def test_ocr_skips_a_sheet_too_large_for_72_dpi(data, monkeypatch):
    """A 14,400-point page would need 207 megapixels at 72 dpi: it is not read and stays without text."""
    seen: list[int] = []
    monkeypatch.setattr(pymupdf.Page, "get_textpage_ocr", fake_ocr(seen))
    pages = docs.load(scanned_pdf(data / "huge.pdf", size=(14400, 14400)), ocr=True)
    assert seen == [] and docs.empty_pages(pages) == [2]
    assert docs.ocr_dpi(14400, 14400) == 0 and docs.ocr_dpi(5000, 5000) == 72


def test_raising_the_ocr_page_limit_reads_the_pages_a_smaller_one_skipped(data, monkeypatch):
    seen: list[int] = []
    monkeypatch.setattr(pymupdf.Page, "get_textpage_ocr", fake_ocr(seen))
    one = scanned_pdf(data / "one_scan.pdf")
    pdf = data / "two_scans.pdf"
    with pymupdf.open(one) as source, pymupdf.open(one) as document:
        document.insert_pdf(source, from_page=1, to_page=1)  # a second picture-only page
        document.save(pdf)
    monkeypatch.setenv("INTERLOCK_OCR_MAX_PAGES", "1")
    docs.load(pdf, ocr=True)
    assert len(seen) == 1
    monkeypatch.setenv("INTERLOCK_OCR_MAX_PAGES", "2")
    docs.load(pdf, ocr=True)
    assert len(seen) == 3  # read again under the new limit, not served from the one-page record
