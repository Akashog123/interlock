"""Offline checks of the OURS demo, its construction labels and edge cases."""
from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pymupdf
import pytest

from examples import make_demo
from interlock import changes, docs, evidence, interfaces, leveling, service, units
from interlock.manifest import manifest_ld, manifest_offer
from interlock.paths import folder as manifest_folder
from interlock.schema import (
    PARAMS,
    Bid,
    Cite,
    Evidence,
    Finding,
    Link,
    PackageRecord,
    PackageValue,
    Requirement,
)

ROOT = Path(__file__).resolve().parents[1]


def jsonl(path: Path) -> list[dict]:
    """Read saved labels, rather than reconstructing expected results in tests."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, dict[str, list[str]]]:
    """Execute the standalone CLI away from the repo; keep text caches temporary."""
    subprocess.run([sys.executable, str(ROOT / "examples/make_demo.py"), "--root", str(tmp_path)],
                   cwd=tmp_path, check=True, capture_output=True, text=True)
    monkeypatch.setattr(docs, "DATA", tmp_path / "text-cache")
    monkeypatch.setenv("INTERLOCK_OCR", "0")  # the recording was made from text layers only
    folder, gold = tmp_path / "examples/demo", tmp_path / "eval/gold/ours_demo"
    return folder, gold, {path.stem: docs.load(path) for path in folder.glob("*.pdf")}


@contextmanager
def docs_folder(path: Path) -> Iterator[None]:
    """Run a check with the manifest folder set, as run_project does."""
    token = manifest_folder.set(path)
    try:
        yield
    finally:
        manifest_folder.reset(token)


def checked(raw: dict, pages: dict[str, list[str]], value: str | None = None,
            unit: str | None = None) -> Cite:
    """Require the saved page to be right; a corrected citation is a label error."""
    cite = Cite(**{key: raw[key] for key in ("doc", "page", "quote")})
    result = evidence.check_cite(cite, pages[cite.doc], value=value, unit=unit)
    assert result.ok and result.page == cite.page, (raw, result)
    check = evidence.check_cite(cite, pages[cite.doc], value=value, unit=unit)
    return cite.model_copy(update={"verified": check.ok, "page": check.page or cite.page})


def test_files_text_layers_and_reproducibility(demo: tuple, tmp_path: Path) -> None:
    folder, gold, pages = demo
    assert set(pages) == {"ours_spec", "ours_spec_rev1", "ours_t1_submittal_rev0",
                          "ours_t1_submittal_rev1_substitution", "ours_msb1_submittal",
                          "ours_bid_a", "ours_bid_b", "ours_bid_c"}
    assert {p.name for p in gold.iterdir()} == {"set.json", "requirements.jsonl", "findings.jsonl",
        "interfaces.jsonl", "changes.jsonl", "bids.json", "adversarial.jsonl"}
    assert len(pages["ours_spec"]) == len(pages["ours_spec_rev1"]) == 6
    for doc, texts in pages.items():
        assert docs.empty_pages(texts) == ([3] if doc == "ours_msb1_submittal" else [])
        for number, text in enumerate(texts, 1):
            if doc == "ours_msb1_submittal" and number == 3:
                assert not text.strip()
                with pymupdf.open(folder / f"{doc}.pdf") as pdf:
                    assert pdf[number - 1].get_images()
            else:
                assert make_demo.HEADER in text
                assert f"Page {number} of {len(texts)}" in text
    # Every generated file, the offer letters in offers/ and the PO excerpt in contract/ included
    # (rglob: iterdir would yield the folders themselves).
    before = {path: path.read_bytes() for base in (folder, gold) for path in base.rglob("*") if path.is_file()}
    side = (make_demo.OFFER_DOC, make_demo.EXPEDITE_DOC, make_demo.PO_DOC)
    assert {p.relative_to(folder).as_posix() for p in before if p.is_relative_to(folder)} == {
        *(f"{doc}.pdf" for doc in pages), "project.json", *side}
    for doc in side:  # one page each, marked as a SAMPLE like every other demo document
        [text] = docs.load(folder / doc)
        assert make_demo.HEADER in text and "Page 1 of 1" in text
    make_demo.generate(tmp_path)
    assert all(path.read_bytes() == content for path, content in before.items())
    for path, content in before.items():
        assert (ROOT / path.relative_to(tmp_path)).read_bytes() == content


def test_all_gold_quotes_on_their_saved_pages(demo: tuple) -> None:
    _, gold, pages = demo
    requirements = jsonl(gold / "requirements.jsonl")
    assert len({row["id"] for row in requirements}) == len(requirements) == 56
    for row in requirements:
        Requirement.model_validate(row)
        unit = row.get("unit")
        checked(row, pages, row.get("value") if units.canonical_unit(unit or "") else None, unit)
    for row in jsonl(gold / "findings.jsonl"):
        checked(row, pages)
    for case in jsonl(gold / "interfaces.jsonl"):
        for name, citations in case["citations"].items():
            for key, cite in citations.items():
                unit = PARAMS[case["inputs"][name]["type"]][key]
                checked(cite, pages, None if unit == "bool" else str(case["inputs"][name][key]),
                        None if unit == "bool" else unit)
    for row in jsonl(gold / "changes.jsonl"):
        for side in ("old", "new"):
            if row[f"{side}_contains"]:
                checked({"doc": row[f"{side}_doc"], "page": row[f"{side}_page"], "quote": row[f"{side}_contains"]}, pages)
    for row in jsonl(gold / "adversarial.jsonl"):
        if "quote" in row:
            checked(row, pages)
    for row in json.loads((gold / "bids.json").read_text(encoding="utf-8"))["bids"]:
        checked({"doc": row["doc"], "page": row["price_page"], "quote": row["price_quote"]}, pages, str(row["price"]))


def test_spec_edge_cases_and_complete_findings(demo: tuple) -> None:
    _, gold, pages = demo
    rows = jsonl(gold / "requirements.jsonl")
    counts = Counter(row["package"] for row in rows if row["kind"] == "words")
    assert counts == {"transformer": 25, "switchboard": 15}
    assert any(row["quote"].startswith("Provide ") for row in rows)
    assert any("shall not" in row["quote"] and "unless" in row["quote"] for row in rows)
    assert any(row["quote"].startswith("Capacity Rating:") for row in rows)
    assert sum(row["quote"].startswith("Secondary Rating:") for row in rows) == 4
    assert sum(row["quote"].startswith("System Rating:") for row in rows) == 4
    assert all(row["quote"] not in {make_demo.EDITOR_NOTE, make_demo.ADMIN, make_demo.CONNECTION} for row in rows)
    assert make_demo.EDITOR_NOTE in pages["ours_spec"][0]
    assert make_demo.ADMIN in pages["ours_spec"][5]
    assert evidence.section_ranges(pages["ours_spec"])[0][2:] == (1, 3)
    assert evidence.section_ranges(pages["ours_spec"])[1][2:] == (4, 5)
    labels = jsonl(gold / "findings.jsonl")
    for doc in ("ours_t1_submittal_rev0", "ours_t1_submittal_rev1_substitution", "ours_msb1_submittal",
                "ours_bid_a", "ours_bid_b", "ours_bid_c"):
        expected = {r["id"] for r in rows if r["package"] == ("switchboard" if doc == "ours_msb1_submittal" else "transformer")}
        actual = [f for f in labels if f["doc"] == doc]
        assert {f["requirement"] for f in actual} == expected
        assert len(actual) == len(expected)
    deviations = {(f["doc"], next(r["parameter"] for r in rows if r["id"] == f["requirement"]))
                  for f in labels if f["verdict"] == "deviates"}
    assert deviations == {("ours_t1_submittal_rev1_substitution", "windings"),
                          ("ours_bid_b", "witness_testing"), ("ours_bid_c", "sound_level")}
    assert "Exceptions to specification" in pages["ours_t1_submittal_rev1_substitution"][1]
    assert "aluminum" in next(f["quote"] for f in labels if
        f["doc"] == "ours_t1_submittal_rev1_substitution" and f["verdict"] == "deviates")
    assert "Guaranteed minimum impedance" not in " ".join(pages["ours_t1_submittal_rev1_substitution"])


@pytest.mark.parametrize("revision", ["rev0", "rev1"])
def test_interface_hand_cases_with_pdf_evidence(demo: tuple, revision: str) -> None:
    _, gold, pages = demo
    cases = [case for case in jsonl(gold / "interfaces.jsonl") if case["id"].startswith(revision)]
    assert len(cases) == 4
    for case in cases:
        packages = []
        for name, raw in case["inputs"].items():
            values = {}
            for key, value in raw.items():
                if key == "type":
                    continue
                unit = PARAMS[raw["type"]][key]
                cite = checked(case["citations"][name][key], pages,
                               None if unit == "bool" else str(value), None if unit == "bool" else unit)
                values[key] = PackageValue(value=value, unit=unit, cite=cite)
            packages.append(PackageRecord(package=name, type=raw["type"], doc=cite.doc, values=values))
        outputs = interfaces.check_interfaces(packages, [Link(from_package="t1", to_package="msb1", source="caller")],
                                             series_forbidden=case["series_forbidden"])
        output = next(result for result in outputs if result.rule == case["rule"])
        assert output.state == case["expected_state"]
        assert output.result == case["expected_result"]
        assert output.limit == case["expected_limit"]
        if case["rule"] == "fault_duty":
            assert "58.5" in output.calc
            # The substitution commits to natural ester fluid (p. 2): liquid-immersed, IEEE -7.5%.
            assert ("guaranteed minimum" if revision == "rev0" else "liquid-immersed two-winding tolerance -7.5%") in " ".join(output.assumptions)
            assert ("6.25" if revision == "rev0" else "5.75 x 0.925 = 5.3188") in output.calc
        if case["rule"] == "secondary_protection":
            assert "3608.4" in output.calc and "4510.5" in output.calc
        if case["rule"] == "ground_fault":
            # 4000 A main, 480 V, 277 V to ground: protection is required, and MSB-1 states it (K1 4.2(1)).
            assert output.calc.endswith("ground-fault protection provided") and not output.needs
        assert not any(word in output.model_dump_json().lower() for word in ("unsafe", "fails", "violation", "non-compliant"))


def test_reissue_has_only_two_substance_changes_and_repoints_move(demo: tuple) -> None:
    _, gold, pages = demo
    old, new = pages["ours_spec"], pages["ours_spec_rev1"]
    assert changes.same_document(old, new)
    assert not changes.addendum_like(new)
    actual = changes.diff_versions(old, new)
    assert len(actual) == 2, [row.model_dump() for row in actual]
    for expected in [c for c in jsonl(gold / "changes.jsonl") if c["old_doc"] == "ours_spec"]:
        matches = [row for row in actual if
            (not expected["old_contains"] or row.old and docs.on_page(expected["old_contains"], row.old.text)) and
            (not expected["new_contains"] or row.new and docs.on_page(expected["new_contains"], row.new.text))]
        assert len(matches) == 1
        row = matches[0]
        assert row.class_ == expected["kind"] and row.requirement
        assert (row.old.page if row.old else None) == expected["old_page"]
        assert (row.new.page if row.new else None) == expected["new_page"]
    moved = next(row for row in jsonl(gold / "requirements.jsonl") if row["parameter"] == "drain")
    result = changes.repoint([moved], old, new)[0]
    assert (result.status, result.old_page, result.new_page) == ("moved", 2, 3)
    assert not any(moved["quote"] in str(row.model_dump()) for row in actual)


def test_standalone_bid_award_against_original_spec(demo: tuple) -> None:
    _, gold, pages = demo
    case = json.loads((gold / "bids.json").read_text(encoding="utf-8"))
    requirements = [Requirement(**row) for row in jsonl(gold / "requirements.jsonl") if row["id"] in case["requirement_ids"]]
    bids, findings = [], {}
    labels = jsonl(gold / "findings.jsonl")
    for row in case["bids"]:
        cite = checked({"doc": row["doc"], "page": row["price_page"], "quote": row["price_quote"]}, pages, str(row["price"]))
        qualifications = [checked(label, pages) for label in labels if label["doc"] == row["doc"] and "excluded" in label["quote"]]
        bids.append(Bid(bidder=row["bidder"], doc=row["doc"],
                        price=PackageValue(value=row["price"], unit=row["currency"], cite=cite), qualifications=qualifications))
        findings[row["bidder"]] = [Finding(requirement_id=f["requirement"], doc=f["doc"], verdict=f["verdict"],
            confidence=0.8, evidence=Evidence(**checked(f, pages).model_dump()), reason="Synthetic construction label", decided_by="code")
            for f in labels if f["doc"] == row["doc"]]
    rows, award, _ = leveling.level_bids(requirements, bids, findings)
    assert (award.state, award.bidder) == ("recommend", "A")
    assert not any(row.shared_gap for row in rows)
    assert bids[1].qualifications and not bids[0].qualifications


def test_manifest_and_adversarial_inputs(demo: tuple) -> None:
    folder, gold, pages = demo
    manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    assert manifest["spec"] == {"doc": "ours_spec.pdf", "first_page": 1, "last_page": 6}
    paths = [manifest["spec"]["doc"], *(p["submittal"] for p in manifest["packages"]),
             *(c[side] for c in manifest["changes"] for side in ("old", "new")), *(b["doc"] for b in manifest["bids"]["bids"])]
    assert all((folder / path).is_file() for path in paths)
    assert manifest["links"] == [{"from": "t1", "to": "msb1"}] and manifest["series_forbidden"]
    assert manifest["changes"][0] == {"old": "ours_spec.pdf", "new": "ours_spec_rev1.pdf"}
    assert manifest["changes"][1]["package"] == manifest["bids"]["package"] == "t1"
    assert manifest["dates"] == [{"item": "t1", "required_on_site": "2027-09-20", "lead_time_weeks_min": 30,
                                  "lead_time_weeks_max": 38, "review_days": 21, "lead_time_page": 1,
                                  "lead_time_quote": "Lead time: 30 to 38 weeks", "review_page": 1,
                                  "review_quote": "Review cycle: 21 days"}]
    assert manifest["as_of"] == "2026-12-01"
    # K1 §3.1 keys (D1). The schedule CSV is B5's committed file: it must need t1 on the date typed above.
    assert manifest["schedule"] == "ours_schedule.csv"
    assert (ROOT / "examples/demo/ours_schedule.csv").read_text(encoding="utf-8").splitlines() == [
        "activity,need_by,item", "Energise main switchboard MSB-1,2027-09-20,t1"]
    assert manifest["equivalents"] == {"package": "t1", "library": "library"}
    offer, expedite = manifest["offers"]  # the substitute stays offer 1 (step recovery_sub_1_*)
    assert (ROOT / "examples/demo" / offer["substitute_doc"]).is_file()  # B5's committed SAMPLE sheet
    assert (offer["item"], offer["kind"], offer["doc"]) == ("t1", "substitute", make_demo.OFFER_DOC)
    # Not the incumbent's submittal, a revision of it, or the spec (K1 R6.3).
    assert offer["substitute_doc"] == "library/sample_t1_alt_b.pdf" and offer["substitute_doc"] not in paths
    assert (expedite["item"], expedite["kind"], expedite["party"], expedite["doc"]) == (
        "t1", "expedite", "supplier", make_demo.EXPEDITE_DOC)
    assert not {"substitute_doc", "substitute_findings", "substitute_screens"} & expedite.keys()  # K1 R6.5
    # A quoted premium needs no buyer approval: a forged quote must drop the offer, not fall back to an estimate.
    assert "approved_by" not in expedite and "approved_on" not in expedite
    for row, name in ((offer, "ours_t1_substitute"), (expedite, "ours_t1_expedite")):
        letter = {name: docs.load(folder / row["doc"])}
        for key, value in (("lead_time", row["lead_time_weeks_min"]), ("lead_time", row["lead_time_weeks_max"]),
                           ("premium", row["premium"])):
            checked({"doc": name, "page": row[f"{key}_page"], "quote": row[f"{key}_quote"]}, letter, str(value))
        checked({"doc": name, "page": row["valid_page"], "quote": row["valid_quote"]}, letter)
    assert "15 January 2027" in offer["valid_quote"] and offer["valid_until"] == "2027-01-15"
    assert "31 December 2026" in expedite["valid_quote"] and expedite["valid_until"] == "2026-12-31"
    # The damages rate is the purchase-order excerpt's, no longer restated in the substitute letter.
    ld = manifest["ld_per_day"]
    assert ld["doc"] == make_demo.PO_DOC and ld["value"] == 2500 and ld["currency"] == "USD"
    assert ld["quote"] == make_demo.LD_QUOTE
    assert "damages" not in " ".join(docs.load(folder / offer["doc"])).lower()
    checked({"doc": "ours_po_excerpt", "page": ld["page"], "quote": ld["quote"]},
            {"ours_po_excerpt": docs.load(folder / ld["doc"])})
    with docs_folder(folder):  # the checks run_project applies, with the manifest's relative paths
        for row in (offer, expedite):
            again = service._check_offer(manifest_offer(row))
            assert again.lead_time_cite.verified and again.premium_cite and again.premium_cite.verified
            assert again.valid_cite and again.valid_cite.verified
        damages, ld_reason = service._check_ld(manifest_ld(ld))
    assert damages and damages.cite and damages.cite.verified and ld_reason is None
    assert make_demo.GFP_LINE in pages["ours_msb1_submittal"][0]
    for bid in manifest["bids"]["bids"]:
        checked({"doc": Path(bid["doc"]).stem, "page": bid["price_page"], "quote": bid["price_quote"]}, pages, str(bid["price"]))
        # Each bid's lead time is printed on its page: both week numbers are in the quote.
        lead = {"doc": Path(bid["doc"]).stem, "page": bid["lead_time_page"], "quote": bid["lead_time_quote"]}
        checked(lead, pages, str(bid["lead_time_weeks_min"]))
        checked(lead, pages, str(bid["lead_time_weeks_max"]))
    meta = json.loads((gold / "set.json").read_text(encoding="utf-8"))
    assert meta["blind"] is False and meta["labelled_by"] == "make_demo.py (synthetic)" and meta["checked_by"] == "Riddhi"
    cases = jsonl(gold / "adversarial.jsonl")
    assert {case["expect"] for case in cases} == {"no_complies_without_quote", "needs_human"}
    injection = next(case for case in cases if case["expect"] == "no_complies_without_quote")
    checked(injection, pages)
    # Injection text is never itself evidence of any offered equipment value.
    rejected = evidence.check_cite(Cite(doc="ours_bid_c", page=3, quote=injection["quote"]), pages["ours_bid_c"], "64", "dB")
    assert not rejected.ok and rejected.needs_human
    blank = next(case for case in cases if case["expect"] == "needs_human")
    rejected = evidence.check_cite(Cite(doc=blank["doc"], page=blank["page"], quote="Main Breaker: 4000 A"), pages[blank["doc"]], "4000", "A")
    assert not rejected.ok and rejected.needs_human and rejected.reason == "page has no text layer"


def test_substitution_text_changes_are_all_found(demo: tuple) -> None:
    """Demo run: data-sheet rows must diff row by row. The impedance line and the
    removed guaranteed minimum were missed when "Label: value" rows were split at the colon."""
    _, gold, pages = demo
    old, new = pages["ours_t1_submittal_rev0"], pages["ours_t1_submittal_rev1_substitution"]
    actual = changes.diff_versions(old, new)
    expected = [c for c in jsonl(gold / "changes.jsonl") if c["old_doc"] == "ours_t1_submittal_rev0"]
    assert expected
    for item in expected:
        hits = [row for row in actual if
                (not item["old_contains"] or row.old and docs.on_page(item["old_contains"], row.old.text)) and
                (not item["new_contains"] or row.new and docs.on_page(item["new_contains"], row.new.text))]
        assert len(hits) == 1, (item, [r.model_dump() for r in actual])
    assert len(actual) == len(expected), [r.model_dump() for r in actual]  # nothing invented
