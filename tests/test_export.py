"""Export acceptance cases: request content, workbook rows, and inert PDF text."""
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from shutil import rmtree
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from interlock.export import study_update_request, to_xlsx
from interlock.interfaces import FAULT_ACTION
from interlock.leveling import to_table
from interlock.schema import (
    Award,
    Bid,
    Change,
    ChangeResult,
    Cite,
    Coverage,
    Evidence,
    ExtractResult,
    Finding,
    InterfaceInput,
    InterfaceResult,
    InterfaceRun,
    LevelCell,
    LevelResult,
    LevelRow,
    PageText,
    Repoint,
    Requirement,
    RunInfo,
    SubmittalResult,
)


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    """Inherit workspace permissions; Windows private temp ACLs exclude the sandbox."""
    path = Path.cwd() / ".cache" / "export-tests" / uuid4().hex
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        rmtree(path)


@pytest.fixture
def results():
    """The SPEC demo screen plus a passing screen and a missing-input screen."""
    inputs = [InterfaceInput(
        package="transformer", name="impedance_pct", value=5.75, unit="%",
        cite=Cite(doc="substitute", page=2, quote="Impedance: 5.75%", verified=True),
    ), InterfaceInput(
        package="switchboard", name="sccr_ka", value=65, unit="kA",
        cite=Cite(doc="board", page=98, quote="fully rated for a short circuit current of 65,000 rms symmetrical amperes",
                  verified=True),
    )]
    investigate = InterfaceResult(
        rule="fault_duty", from_package="transformer", to_package="switchboard",
        state="INVESTIGATE", inputs=inputs,
        calc="FLA = 3000000 / (1.732 x 480) = 3608 A; Zmin = 5.75 x 0.925 = 5.319 %; Isc = 3608 / 0.05319 = 67.8 kA",
        result=67.8, limit=65, margin_pct=-4.3,
        assumptions=["utility treated as unlimited", "motor contribution not included",
                     "three-phase symmetrical only; not valid for arc flash or ground faults",
                     "IEEE C57.12.00 two-winding tolerance -7.5%"],
        action="Update the fault study with the submittal impedance before release for manufacture.",
        confidence=0.95,
    )
    passed = investigate.model_copy(update={"state": "PASS", "result": 11.3, "from_package": "other_transformer"})
    unknown = InterfaceResult(rule="fault_duty", from_package="unknown_transformer", to_package="switchboard",
                              state="INDETERMINATE", needs=["impedance_pct", "which package feeds which"], confidence=0)
    return [investigate, passed, unknown]


@pytest.fixture
def outputs(results):
    requirement = Requirement(id="R1", doc="spec", page=12, package="switchboard", parameter="sccr_ka",
                              kind="numeric", operator=">=", value="65", value_max="70", unit="kA",
                              quote="Rating shall be at least 65 kA", verified=True)
    evidence = Evidence(doc="board", page=98, quote="Rating: 65 kA", value="65", unit="kA", verified=True)
    findings = [Finding(requirement_id="R1", doc="board", verdict=verdict, confidence=0.9,
                        evidence=evidence if verdict != "missing" else None, reason="Review rating",
                        decided_by="code", needs=["Confirm with engineer"] if verdict == "needs_human" else [])
                for verdict in ("complies", "deviates", "missing", "needs_human")]
    extract = ExtractResult(doc="spec", first_page=1, last_page=12, requirements=[requirement],
                            coverage=Coverage(units=10, accounted=10, requirements=1),
                            run=RunInfo(tool="extract", cost_usd=0.02, seconds=1.2))
    submittals = [SubmittalResult(doc="board", findings=findings,
                                  run=RunInfo(tool="submittal", cost_usd=0.03, seconds=2.3))]
    changes = ChangeResult(same_document=True, changes=[Change(
        type="modified", class_="value", requirement=True,
        old=PageText(page=12, text="Rating shall be 50 kA"), new=PageText(page=13, text="Rating shall be 65 kA"),
        affected_findings=["R1"], affected_interfaces=["fault_duty:transformer->switchboard"],
    )], repointed=[Repoint(id="R1", old_page=12, new_page=13, status="stale")],
        needs_human=["Recheck changed rating"], run=RunInfo(tool="changes", seconds=0.2))
    level = LevelResult(rows=[LevelRow(requirement_id="R1", shared_gap=False, cells=[
        LevelCell(bidder="Bid A", finding=findings[0]), LevelCell(bidder="Bid B", finding=findings[1]),
    ])], award=Award(state="needs_human", reasons=["Price not supplied"], open_items=["Confirm bid prices"], confidence=0),
        run=RunInfo(tool="level", seconds=0.1))
    return {"extract": extract, "submittals": submittals,
                "interfaces": InterfaceRun(results=results, run=RunInfo(tool="interfaces", seconds=0.01)),
                "changes": changes, "level": level}


@pytest.mark.parametrize("indices", [[], [1], [2], [1, 2]])
def test_request_none_without_investigate(results, indices):
    assert study_update_request([results[i] for i in indices]) is None


@pytest.mark.parametrize("study_impedance", [None, 5.75, 6.0])
def test_fault_study_draft_requires_evidence_of_changed_inputs(results, study_impedance):
    screen = results[0].model_copy(deep=True, update={"action": FAULT_ACTION})
    if study_impedance is not None:
        screen.inputs.append(InterfaceInput(
            package="transformer", name="study_impedance_pct", value=study_impedance, unit="%",
            cite=Cite(doc="study", page=4, quote=f"Transformer impedance: {study_impedance:g}%", verified=True),
        ))
    draft = study_update_request([screen])
    assert (FAULT_ACTION in draft) == (study_impedance == 6.0)
    assert ("Confirm whether the fault study used these values" in draft) == (study_impedance != 6.0)


def test_request_contains_demo_evidence_and_limits(results):
    text = study_update_request(results, "Example project")
    assert text.startswith("Subject: Fault study / interface check update requested: Example project\n\n")
    for i in results[0].inputs:
        assert f'{i.cite.doc} p.{i.cite.page} "{i.cite.quote}"' in text
        assert f"{i.name} = {i.value:g} {i.unit}" in text
    assert "From transformer to switchboard" in text
    assert "short-circuit current" in text and results[0].calc in text
    assert "Result: 67.8; limit: 65.0; margin: -4.3 %" in text
    assert all(a in text for a in results[0].assumptions)
    assert results[0].action in text
    assert "Also needs input:" in text and all(n in text for n in results[2].needs)
    assert "other_transformer" not in text
    assert all(word in text for word in ("motor contribution", "arc flash", "ground faults", "adopted code edition"))
    assert text.endswith("This screen is not a fault study.")
    assert all(word not in text.lower() for word in ("unsafe", "fails", "violation", "non-compliant"))


def test_each_investigation_is_a_paragraph_with_a_plain_rule(results):
    rules = ["fault_duty", "voltage_match", "secondary_protection", "ups_bypass", "chiller_feeder"]
    investigations = [results[0].model_copy(update={"rule": rule}) for rule in rules]
    text = study_update_request(investigations)
    assert len(text.split("\n\n")) == len(rules) + 2
    assert all(rule not in text for rule in rules)


def test_request_missing_details_are_named(results):
    item = results[0]
    item.inputs = []
    item.assumptions = []
    item.action = ""
    results[2].needs = []
    text = study_update_request([item, results[2]])
    assert "needs verified inputs" in text and "confirm the input evidence" in text
    assert "confirm with the engineer" in text and "Review the interface" in text
    assert "Confirm missing inputs" in text


def rows(sheet):
    return list(sheet.values)


def test_workbook_has_known_rows_on_all_sheets(tmp_path, outputs):
    path = tmp_path / "report.xlsx"
    assert to_xlsx(str(path), **outputs) == path
    with_workbook = load_workbook(path)
    try:
        book = with_workbook
        assert book.sheetnames == ["Summary", "Requirements", "Findings", "Interfaces", "Changes", "Bids", "Needs a person"]
        assert rows(book["Summary"])[0] == ("category", "item", "count", "cost USD", "seconds")
        assert ("Count", "Requirements", 1, None, None) in rows(book["Summary"])
        assert ("Coverage", "10 of 10 text units accounted for", None, None, None) in rows(book["Summary"])
        assert ("Tool", "submittal", 1, 0.03, 2.3) in rows(book["Summary"])
        for state in ("complies", "deviates", "missing", "needs_human"):
            assert ("Verdict", state, 1, None, None) in rows(book["Summary"])
        for state in ("PASS", "INVESTIGATE", "INDETERMINATE"):
            assert ("Interface", state, 1, None, None) in rows(book["Summary"])
        assert rows(book["Requirements"])[1] == ("R1", 12, "switchboard", "sccr_ka", "numeric", ">=", "65", "70", "kA",
                                                  "Rating shall be at least 65 kA")
        assert rows(book["Findings"])[1] == ("R1", "Rating shall be at least 65 kA", 12, "board", "complies", 0.9,
                                            98, "Rating: 65 kA", "Review rating", "code", None)
        interface = rows(book["Interfaces"])[1]
        assert interface[:7] == ("fault_duty", "transformer", "switchboard", "INVESTIGATE", 67.8, 65, -4.3)
        assert interface[7] == outputs["interfaces"].results[0].calc
        assert 'substitute p.2 "Impedance: 5.75%"' in interface[8]
        assert all(a in interface[9] for a in outputs["interfaces"].results[0].assumptions)
        assert rows(book["Changes"])[1] == ("modified", "value", True, 12, "Rating shall be 50 kA", 13,
                                           "Rating shall be 65 kA", "R1", "fault_duty:transformer->switchboard")
        assert rows(book["Changes"])[3][:4] == ("Repoint table", "old page", "new page", "status")
        assert rows(book["Changes"])[4][:4] == ("R1", 12, 13, "stale")
        assert book["Changes"]["A4"].font.bold
        grid = to_table(outputs["level"].rows, [Bid(bidder=b, doc="") for b in ("Bid A", "Bid B")])
        assert [list(r) for r in rows(book["Bids"])[:2]] == grid
        assert ("Award state", "needs_human", None) in rows(book["Bids"])
        assert ("Reasons", "Price not supplied", None) in rows(book["Bids"])
        assert ("Open item", "Confirm bid prices", None) in rows(book["Bids"])
        queue = rows(book["Needs a person"])[1:]
        assert len(queue) == 5
        assert {r[0] for r in queue} == {"Findings", "Interfaces", "Changes", "Bids"}
        assert ("Findings", "board: R1", "needs_human", "Confirm with engineer") in queue
        assert ("Count", "Hand-off notes", len(queue), None, None) in rows(book["Summary"])
        assert any("impedance_pct" in r[3] for r in queue)
    finally:
        with_workbook.close()


def test_workbook_formatting_and_status_fills(tmp_path, outputs):
    book = load_workbook(to_xlsx(tmp_path / "styled.xlsx", **outputs))
    try:
        for sheet in book:
            assert sheet.freeze_panes == "A2"
            assert sheet.auto_filter.ref == sheet.dimensions
            assert all(cell.font.bold for cell in sheet[1])
            assert all(12 <= dim.width <= 80 for dim in sheet.column_dimensions.values())
        assert book["Requirements"]["J2"].alignment.wrap_text
        assert book["Findings"]["H2"].alignment.wrap_text
        assert book["Changes"]["E2"].alignment.wrap_text
        for address, color in [("E2", "C6EFCE"), ("E3", "FFEB9C"), ("E4", "D9D9D9"), ("E5", "D9D9D9")]:
            assert book["Findings"][address].fill.fgColor.rgb == "00" + color
        for address, color in [("D2", "FFEB9C"), ("D3", "C6EFCE"), ("D4", "D9D9D9")]:
            assert book["Interfaces"][address].fill.fgColor.rgb == "00" + color
        assert book["Bids"]["B2"].fill.fgColor.rgb == "00C6EFCE"
        assert book["Bids"]["C2"].fill.fgColor.rgb == "00FFEB9C"
    finally:
        book.close()


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@"])
def test_pdf_formula_injection_is_stored_as_text(tmp_path, outputs, prefix):
    quote = prefix + 'HYPERLINK("https://example.invalid", "PDF text")'
    outputs["extract"].requirements[0].quote = quote
    outputs["submittals"][0].findings[0].evidence.quote = quote
    outputs["changes"].changes[0].new.text = quote
    outputs["level"].award.reasons = [quote]
    book = load_workbook(to_xlsx(tmp_path / "inert.xlsx", **outputs), data_only=False)
    try:
        for sheet, address in [("Requirements", "J2"), ("Findings", "H2"), ("Changes", "G2"), ("Bids", "B6")]:
            assert book[sheet][address].value == quote
            assert book[sheet][address].data_type == "s"
        assert all(c.data_type != "f" for sheet in book for row in sheet for c in row)
    finally:
        book.close()


@pytest.mark.parametrize("length", [32000, 32001, 40000])
def test_long_text_is_truncated_with_notice(tmp_path, outputs, length):
    outputs["changes"].changes[0].new.text = "x" * length
    book = load_workbook(to_xlsx(tmp_path / "long.xlsx", **outputs))
    try:
        value = book["Changes"]["G2"].value
        assert len(value) == min(32000, length)
        assert value.endswith(" [truncated]") == (length > 32000)
    finally:
        book.close()


@pytest.mark.parametrize("kind", ["empty", "empty_outputs", "repoint", "award", "missing", "error"])
def test_only_sheets_with_data_exist(tmp_path, outputs, kind):
    args = {}
    expected = ["Summary"]
    if kind == "empty_outputs":
        args = {"extract": outputs["extract"].model_copy(update={"requirements": []}),
                    "interfaces": InterfaceRun(run=RunInfo(tool="interfaces")),
                    "submittals": [SubmittalResult(doc="board", run=RunInfo(tool="submittal"))],
                    "changes": ChangeResult(same_document=True, run=RunInfo(tool="changes")),
                    "level": LevelResult(run=RunInfo(tool="level"))}
    elif kind == "repoint":
        args = {"changes": outputs["changes"].model_copy(update={"changes": [], "needs_human": []})}
        expected.append("Changes")
    elif kind == "award":
        args = {"level": outputs["level"].model_copy(update={"rows": []})}
        expected.extend(["Bids", "Needs a person"])
    elif kind == "missing":
        args = {"changes": outputs["changes"].model_copy(update={"changes": [], "repointed": []})}
        expected.append("Needs a person")
    elif kind == "error":
        args = {"interfaces": InterfaceRun(error="No input provided", run=RunInfo(tool="interfaces"))}
        expected.append("Needs a person")
    book = load_workbook(to_xlsx(tmp_path / "minimal.xlsx", **args))
    try:
        assert book.sheetnames == expected
        if kind == "repoint":
            assert book["Changes"]["A3"].value == "R1"
        if kind == "award":
            assert book["Bids"]["B3"].value == "needs_human"
    finally:
        book.close()


def test_run_metrics_are_summed_per_tool_and_all_submittals_exported(tmp_path, outputs):
    outputs["submittals"].append(deepcopy(outputs["submittals"][0]))
    outputs["submittals"][1].counts = {"complies": 99}  # Stored summaries cannot override actual rows.
    book = load_workbook(to_xlsx(tmp_path / "multiple.xlsx", **outputs))
    try:
        assert book["Findings"].max_row == 9
        assert ("Verdict", "complies", 2, None, None) in rows(book["Summary"])
        assert ("Tool", "submittal", 2, 0.06, 4.6) in rows(book["Summary"])
    finally:
        book.close()


def test_unverified_evidence_is_withheld_and_queued(tmp_path, outputs):
    outputs["extract"].requirements[0].verified = False
    for f in outputs["submittals"][0].findings:
        if f.evidence:
            f.evidence.verified = False
    outputs["interfaces"].results[0].inputs[0].cite.verified = False
    text = study_update_request(outputs["interfaces"].results)
    assert "Impedance: 5.75%" not in text and "needs verified input" in text
    assert "67.8" not in text
    book = load_workbook(to_xlsx(tmp_path / "unchecked.xlsx", **outputs))
    try:
        assert book["Requirements"]["G2"].value is None
        assert book["Requirements"]["J2"].value == "needs verified quote"
        assert book["Findings"]["B2"].value is None
        assert book["Findings"]["H2"].value is None
        assert book["Interfaces"]["E2"].value is None
        assert "Impedance: 5.75%" not in book["Interfaces"]["I2"].value
        assert book["Bids"]["C2"].value == "deviates"
        assert any(row[0] == "Requirements" for row in rows(book["Needs a person"])[1:])
    finally:
        book.close()


def test_additional_input_needs_and_coverage_are_visible(tmp_path, outputs):
    outputs["extract"].coverage.accounted = 8
    outputs["extract"].coverage.empty_pages = [3]
    outputs["extract"].coverage.unaccounted = ["Unclassified sentence"]
    outputs["extract"].needs_human = ["Review table columns"]
    outputs["submittals"][0].needs_human = ["Check alternate model"]
    book = load_workbook(to_xlsx(tmp_path / "coverage.xlsx", **outputs))
    try:
        assert ("Coverage", "8 of 10 text units accounted for", None, None, None) in rows(book["Summary"])
        queue = str(rows(book["Needs a person"]))
        assert all(text in queue for text in ("spec p.3", "no text layer", "Unclassified sentence",
                                               "Review table columns", "Check alternate model"))
    finally:
        book.close()


@pytest.mark.parametrize("word", ["unsafe", "fails", "violation", "non-compliant"])
def test_prohibited_source_wording_is_withheld_instead_of_rewritten(tmp_path, outputs, word):
    outputs["interfaces"].results[0].inputs[0].cite.quote = f"Source says {word.upper()}"
    outputs["submittals"][0].findings[0].reason = word
    text = study_update_request(outputs["interfaces"].results)
    assert word not in text.lower() and "wording withheld" in text
    book = load_workbook(to_xlsx(tmp_path / "wording.xlsx", **outputs))
    try:
        values = str([list(sheet.values) for sheet in book])
        assert word not in values.lower() and "wording withheld" in values
    finally:
        book.close()


def test_export_does_not_mutate_schema_models(tmp_path, outputs):
    before = deepcopy(outputs)
    study_update_request(outputs["interfaces"].results)
    to_xlsx(tmp_path / "unchanged.xlsx", **outputs)
    assert outputs == before


def test_duplicate_requirement_ids_keep_both_rows_without_guessing_a_join(tmp_path, outputs):
    duplicate = outputs["extract"].requirements[0].model_copy(update={"page": 14, "quote": "Rating shall be 80 kA"})
    outputs["extract"].requirements.append(duplicate)
    book = load_workbook(to_xlsx(tmp_path / "ambiguous.xlsx", **outputs))
    try:
        assert book["Requirements"].max_row == 3
        assert ("Count", "Requirements", 2, None, None) in rows(book["Summary"])
        assert book["Findings"]["B2"].value is None
        assert any("Ambiguous requirement id" in row[3] for row in rows(book["Needs a person"])[1:])
    finally:
        book.close()


def test_change_reruns_are_reported_and_queued(tmp_path, outputs):
    changes = outputs["changes"]
    changes.changes = []
    changes.repointed = []
    changes.needs_human = []
    changes.rerun = [outputs["interfaces"].results[0]]
    book = load_workbook(to_xlsx(tmp_path / "rerun.xlsx", changes=changes))
    try:
        assert book.sheetnames == ["Summary", "Interfaces", "Needs a person"]
        assert book["Interfaces"]["E2"].value == 67.8
        assert ("Interface", "INVESTIGATE", 1, None, None) in rows(book["Summary"])
        assert book["Needs a person"]["A2"].value == "Interfaces"
    finally:
        book.close()


def test_not_screened_row_exports_without_key_error(tmp_path, outputs) -> None:
    need = "no screening rule for switchboard -> ups: an engineer checks this connection"
    row = InterfaceResult(
        rule="not_screened", from_package="msb1", to_package="ups1", state="INDETERMINATE",
        needs=[need], confidence=0.95,
    )
    bundle = {**outputs, "interfaces": InterfaceRun(results=[row], run=RunInfo(tool="interfaces", seconds=0.01))}
    path = tmp_path / "report.xlsx"
    to_xlsx(str(path), **bundle)
    book = load_workbook(path)
    try:
        need_rows = list(book["Needs a person"].iter_rows(min_row=2, values_only=True))
        row = next(r for r in need_rows if r[0] == "Interfaces" and r[1] == "not_screened:msb1->ups1")
        assert row[2] == "INDETERMINATE" and need in str(row[3])
    finally:
        book.close()


def test_study_request_names_every_interface_rule() -> None:
    """Every rule the contract allows can be drafted; an INVESTIGATE must never crash the request."""
    from typing import get_args

    for rule in get_args(InterfaceResult.model_fields["rule"].annotation):
        result = InterfaceResult(rule=rule, from_package="a", to_package="b", state="INVESTIGATE", confidence=0.8)
        assert "From a to b" in study_update_request([result])


@pytest.mark.parametrize("rule,phrases", [
    ("fault_duty", ("minimum %Z or construction tolerance", "unknown: -10%", "our 10% margin", "does not cover every motor load")),
    ("voltage_match", ("equipment maximum", "utilization rating", "matching phases and frequency", "slash ratings not checked")),
    ("secondary_protection", ("450.3(A) above 1000 V primary", "450.3(B) otherwise", "125%", "not always required",
                              "both if unknown", "table exceptions need review")),
    ("ups_bypass", ("neutral depends on the feeder", "generator frequency synchronisation not screened")),
    ("chiller_feeder", ("Max Fuse permits fuses only", "chiller short-circuit rating not checked")),
    ("generator_ats", ("convert X″d to generator kVA base, then -10%", "unknown base: lower bound", "below rating: needs basis",
                       "WCR basis and utility-side fault current not checked")),
])
def test_request_rule_descriptions_match_screening_scope(results, rule: str, phrases: tuple[str, ...]) -> None:
    item = results[0].model_copy(update={"rule": rule})
    text = study_update_request([item])
    assert all(phrase in text for phrase in phrases)


def test_rule_descriptions_are_under_200_characters() -> None:
    from interlock.export import _RULES

    assert all(len(description) < 200 for description in _RULES.values())


def test_bids_sheet_lists_the_ledger_and_supplier_questions(tmp_path, outputs):
    from interlock.schema import LedgerRow
    outputs = deepcopy(outputs)
    outputs["level"].award.ledger = [LedgerRow(bidder="Bid B", currency="USD", base=398500, known_total=398500,
                                               unknown_items=["factory witness testing"],
                                               notes=["R036 deviates: excluded scope added back (unknown)"])]
    outputs["level"].award.questions = ["Please confirm a firm price for factory witness testing"]
    path = tmp_path / "ledger.xlsx"
    to_xlsx(str(path), **outputs)
    book = load_workbook(path)
    try:
        bid_rows = rows(book["Bids"])
        assert ("Ledger", "currency", "base", "firm", "estimate", "known total", "not priced",
                "allowances (in base)", "notes") in bid_rows
        assert ("Bid B", "USD", 398500, 0, 0, 398500, "factory witness testing", None,
                "R036 deviates: excluded scope added back (unknown)") in bid_rows
        assert ("Supplier question", "Please confirm a firm price for factory witness testing") in [r[:2] for r in bid_rows]
    finally:
        book.close()


def test_ledger_shows_converted_total_only_when_a_bid_was_converted(tmp_path, outputs):
    from interlock.schema import LedgerRow
    outputs = deepcopy(outputs)
    outputs["level"].award.ledger = [
        LedgerRow(bidder="Bid A", currency="EUR", base=100000, known_total=105000, converted_total=131250.0),
        LedgerRow(bidder="Bid B", currency="USD", base=134000, known_total=134000)]
    path = tmp_path / "converted.xlsx"
    to_xlsx(str(path), **outputs)
    book = load_workbook(path)
    try:
        bid_rows = rows(book["Bids"])
        assert ("Ledger", "currency", "base", "firm", "estimate", "known total", "not priced",
                "allowances (in base)", "notes", "converted total") in bid_rows
        assert ("Bid A", "EUR", 100000, 0, 0, 105000, None, None, None, 131250) in bid_rows
        assert ("Bid B", "USD", 134000, 0, 0, 134000, None, None, None, None) in [r[:10] for r in bid_rows]
    finally:
        book.close()
