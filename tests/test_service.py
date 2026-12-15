"""Service trust boundaries, orchestration and server edge cases."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from interlock import docs, service


@pytest.mark.parametrize("item", [{"id": "ours"}, {"id": "ours", "page": 1}, {"id": "ours", "quote": "text"}])
def test_compact_findings_need_page_and_quote(item):
    with pytest.raises(ValueError, match="page and quote"):
        service.change_findings([item])


@pytest.mark.parametrize("error", [PermissionError, OSError])
def test_list_documents_contains_directory_errors(tmp_path, monkeypatch, error):
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    def broken(_):
        raise error("ours-private-detail")
    monkeypatch.setattr(Path, "iterdir", broken)
    result = service.list_documents(str(tmp_path))
    assert result["error"] == "document folder could not be read"
    assert result["documents"] == []


def test_check_documents_rejects_non_object_link(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    result = service.check_documents("ours_spec", [], [None])
    assert result["error"] == "each link must be an object"


def test_tool_exception_logs_traceback(monkeypatch, caplog):
    def broken(*args):
        raise RuntimeError("ours detail")
    monkeypatch.setattr(service.dates, "date_consequence", broken)
    service.date_consequence([])
    assert any(record.exc_info for record in caplog.records)
from interlock.schema import (
    CONFIDENCE,
    PARAMS,
    Bid,
    Cite,
    DateItem,
    InterfaceResult,
    Link,
    PackageRecord,
    PackageValue,
)

POST_STEPS = [{"step": "reverify", "tool": "reverify", "error": None},
              {"step": "scorecard", "tool": "scorecard", "skipped": "no labelled set for this project"}]


def assert_project_steps(steps: list, *, shared_routing: bool = False) -> None:
    if shared_routing:
        assert steps[0]["step"] == "routing_shared" and steps[0]["tool"] == "run_project"
        assert steps[-len(POST_STEPS):] == POST_STEPS
    else:
        assert steps == POST_STEPS

PADDING = " OURS synthetic equipment document; ratings are for software testing only."


@pytest.fixture
def tmp_path():
    """Use the repo's scratch convention; restricted Windows ACLs reject pytest temp dirs."""
    path = Path(__file__).resolve().parents[1] / ".cache" / "service-tests" / uuid4().hex
    path.mkdir(parents=True)
    return path


def page_file(folder: Path, name: str, text: str) -> str:
    """Write only synthetic page arrays, with an explicit ours_ filename."""
    path = folder / f"ours_{name}.json"
    path.write_text(json.dumps([text + PADDING]), encoding="utf-8")
    return str(path)


def package(folder: Path, name: str, kind: str, **values: float) -> PackageRecord:
    """Build independently quoted canonical values for boundary tests."""
    quotes = {key: f"{key}: {value:g} {PARAMS[kind][key]}" for key, value in values.items()}
    doc = page_file(folder, name, "; ".join(quotes.values()))
    return PackageRecord(package=name, type=kind, doc=doc, values={
        key: PackageValue(value=value, unit=PARAMS[kind][key],
                          cite=Cite(doc=doc, page=1, quote=quotes[key], verified=True))
        for key, value in values.items()})


def demo(folder: Path) -> tuple[list[PackageRecord], list[Link]]:
    """SPEC section 5 demo values, with real synthetic page quotes."""
    source = package(folder, "source", "transformer", kva=3000, secondary_v=480,
                     impedance_pct=5.75, phases=3, hz=60)
    board = package(folder, "board", "switchboard", sccr_ka=65, voltage_v=480,
                    phases=3, hz=60, main_breaker_a=600)
    return [source, board], [Link(from_package="source", to_package="board", source="caller")]


def fake_export(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub only the export boundary, keeping its exact signatures."""
    def to_xlsx(path: Path, *, extract=None, submittals=(), interfaces=None, changes=None, level=None) -> Path:
        from openpyxl import Workbook
        assert changes is None or isinstance(changes, service.ChangeResult)
        workbook = Workbook()
        workbook.active.append(["OURS export boundary test", len(submittals)])
        workbook.save(path)
        return Path(path)
    monkeypatch.setitem(sys.modules, "interlock.export", SimpleNamespace(
        study_update_request=lambda results, project="": "Have an engineer update the fault study.", to_xlsx=to_xlsx))


class FakeLLM:
    """Exercise the actual extractor/submittal code with deterministic model proposals."""

    concurrency = 1

    def json(self, system, user, schema, **kwargs):
        payload = json.loads(user)
        if schema.__name__ == "ExtractionResponse":
            return {"units": [{"id": unit["id"], "requirements": [{
                "quote": "Capacity Rating: 500 kVA", "parameter": "kva", "kind": "numeric",
                "operator": "=", "value": "500", "unit": "kVA", "package": "transformer",
            }] if "Capacity Rating: 500 kVA" in unit["text"] else [],
                "category": None if "Capacity Rating: 500 kVA" in unit["text"] else "informational"}
                for unit in payload["units"]]}, None
        if schema.__name__ == "Locations":
            return {"items": [{"id": req["id"], "found": True, "page": 1,
                               "quote": "Capacity Rating: 500 kVA", "value": "500", "unit": "kVA"}
                              for req in payload["requirements"]]}, None
        if schema.__name__ == "Ratings":
            return {"values": [{"name": "kva", "page": 1, "quote": "Capacity Rating: 500 kVA",
                                "value": "500", "unit": "kVA"}]}, None
        return {"items": []}, None

    def run_info(self, tool):
        return service.RunInfo(tool=tool, model="ours_fake", cache_hits=1)


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(docs, "DATA", tmp_path / "data")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    fake_export(monkeypatch)


@pytest.mark.parametrize("bad", ["missing", "../x.pdf", "C:/ours_elsewhere/x.pdf", r"\\server\share\x.pdf"])
@pytest.mark.parametrize("tool", ["extract", "check_submittal", "build_package", "check_changes",
                                   "check_interfaces", "level_bids", "date_consequence"])
def test_bad_documents_are_structured(tmp_path, monkeypatch, bad, tool):
    if bad.startswith("\\\\"):
        # Exercise Linux refusal without contacting a Windows network share.
        monkeypatch.setattr(docs.foreign_absolute, "__defaults__", (False,))
    source = PackageRecord(package="source", type="transformer", doc=bad)
    cite = Cite(doc=bad, page=1, quote="Capacity Rating: 500 kVA")
    calls = {
        "extract": lambda: service.extract(bad),
        "check_submittal": lambda: service.check_submittal([], bad, "source", "transformer"),
        "build_package": lambda: service.build_package_result(bad, "source", "transformer"),
        "check_changes": lambda: service.check_changes(bad, bad),
        "check_interfaces": lambda: service.check_interfaces([source], []),
        "level_bids": lambda: service.level_bids([], [Bid(bidder="ours", doc=bad)], {}),
        "date_consequence": lambda: service.date_consequence([DateItem(item="source", required_on_site=date(2027, 3, 15),
            lead_time_weeks_min=1, lead_time_weeks_max=2, cite=cite)]),
    }
    result = calls[tool]()
    error = result.error
    assert error == ("document not found" if bad == "missing" else "document outside allowed folders")
    assert result.run.log_id and result.run.seconds >= 0
    assert len(Path("logs/calls.jsonl").read_text(encoding="utf-8").splitlines()) == 1


@pytest.mark.parametrize("bad", ["C:/x.pdf", r"C:\x.pdf", r"\\server\share\x.pdf"])
def test_non_windows_refuses_foreign_paths(monkeypatch, bad):
    monkeypatch.setattr(docs.foreign_absolute, "__defaults__", (False,))
    with pytest.raises(service.InputError, match="^document outside allowed folders$"):
        service.resolve_doc(bad)


def test_non_windows_resolves_saved_relative_path(tmp_path, monkeypatch):
    monkeypatch.setattr(docs.doc_path, "__defaults__", (False,))
    assert service.resolve_doc(r"sub\ours_pages.json") == str(tmp_path / "sub" / "ours_pages.json")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path / "sub"))
    with pytest.raises(service.InputError, match="outside allowed folders"):
        service.resolve_doc(r"sub\..\ours_pages.json")


@pytest.mark.parametrize("first,last", [(0, 1), (2, 1), (1, 2), (-1, 1), (1.5, 1)])
def test_bad_page_range(tmp_path, first, last):
    doc = page_file(tmp_path, "range", "The supplier shall provide the required equipment.")
    assert "page range" in service.extract(doc, first, last).error


def test_manifest_folder_allowlist_and_parent_escape(tmp_path, monkeypatch):
    inside = tmp_path / "inside"
    inside.mkdir()
    doc = page_file(inside, "inside", "Capacity Rating: 500 kVA")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", "")
    token = service._folder.set(inside)
    try:
        assert service.resolve_doc(Path(doc).name) == doc
        assert service.resolve_doc("bare_id") == "bare_id"
        with pytest.raises(service.InputError, match="outside allowed"):
            service.resolve_doc("../outside.pdf")
    finally:
        service._folder.reset(token)


def test_data_root_and_extra_roots(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    doc = page_file(data, "data", "Capacity Rating: 500 kVA")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", os_pathsep(tmp_path / "extra", tmp_path / "second"))
    assert service.resolve_doc(doc) == doc
    assert service.resolve_doc(data / "sub" / ".." / Path(doc).name) == doc
    assert service.resolve_doc(tmp_path / "second" / "ours_more.pdf").endswith("ours_more.pdf")


def os_pathsep(*paths):
    import os
    return os.pathsep.join(map(str, paths))


@pytest.mark.parametrize("kind,reason", [("addendum", "addendum written as instructions"),
                                         ("unrelated", "not versions of the same document"),
                                         ("empty", "no text layer")])
def test_changes_stops(tmp_path, monkeypatch, kind, reason):
    old = page_file(tmp_path, "old", "The transformer shall have copper windings and a grounded enclosure.")
    text = {"addendum": "Addendum: change 5.75% to 5.5%.", "unrelated": "A garden picnic with lemon cake.", "empty": ""}[kind]
    new = page_file(tmp_path, "new", text)
    if kind == "unrelated":
        Path(new).write_text(json.dumps(["A garden picnic has lemon cake, sandwiches, games and music for all invited guests."]), encoding="utf-8")
        Path(old).write_text(json.dumps(["The transformer shall have copper windings and a grounded enclosure."]), encoding="utf-8")
    if kind == "empty":
        Path(new).write_text('[""]', encoding="utf-8")
    def no_diff(*args):
        pytest.fail("stopped inputs must not reach the diff")
    monkeypatch.setattr(service.changes, "diff_versions", no_diff)
    result = service.check_changes(old, new)
    assert result.error is None and reason in result.needs_human[0]
    assert result.addendum_like == (kind == "addendum")


def test_impedance_only_reruns_fault_duty(tmp_path):
    before, links = demo(tmp_path)
    previous = service.check_interfaces(before, links).results
    after = [p.model_copy(deep=True) for p in before]
    after[0] = package(tmp_path, "replacement", "transformer", kva=3000, secondary_v=480,
                       impedance_pct=5.5, phases=3, hz=60)
    after[0].package = "source"
    result = service.check_changes(before[0].doc, after[0].doc,
        [{"id": "impedance", "page": 1, "quote": docs.load(before[0].doc)[0]}], before, after, links, previous)
    assert result.error is None and result.same_document
    assert [r.rule for r in result.rerun] == ["fault_duty"]
    assert sorted(result.untouched) == ["ground_fault:source->board", "secondary_protection:source->board", "voltage_match:source->board"]
    assert result.counts["value"] == 1 and result.counts["stale"] == 1
    assert result.changes[0].affected_interfaces == ["fault_duty:source->board"]


def test_changed_package_without_previous_runs_all_rules(tmp_path):
    before, links = demo(tmp_path)
    after = [p.model_copy(deep=True) for p in before]
    after[0] = package(tmp_path, "replacement", "transformer", kva=3000, secondary_v=480,
                       impedance_pct=5.5, phases=3, hz=60)
    after[0].package = "source"
    result = service.check_changes(before[0].doc, after[0].doc, old_packages=before, new_packages=after, links=links)
    assert {r.rule for r in result.rerun} == {"fault_duty", "voltage_match", "secondary_protection", "ground_fault"}


@pytest.mark.parametrize("rating,state", [(3000, "INVESTIGATE"), (1000, "PASS"), (None, "INDETERMINATE")])
def test_changes_returns_shared_draft_only_for_investigation(tmp_path, monkeypatch, rating, state):
    before, links = demo(tmp_path)
    previous = service.check_interfaces(before, links).results
    replacement = package(tmp_path, "replacement", "transformer", secondary_v=480,
                          impedance_pct=5.5, phases=3, hz=60, **({"kva": rating} if rating else {}))
    replacement.package = "source"
    calls = []

    def draft(results, project):
        calls.append((results, project))
        return "OURS shared server draft"

    monkeypatch.setattr(sys.modules["interlock.export"], "study_update_request", draft)
    result = service.check_changes(before[0].doc, replacement.doc, old_packages=before,
                                   new_packages=[replacement, before[1]], links=links, previous=previous,
                                   project="OURS project")
    assert result.error is None and result.rerun[0].state == state
    assert result.study_update_request == ("OURS shared server draft" if state == "INVESTIGATE" else None)
    assert calls == ([(result.rerun, "OURS project")] if state == "INVESTIGATE" else [])
    unchanged = service.check_changes(before[0].doc, before[0].doc, old_packages=before,
                                      new_packages=before, links=links, previous=previous)
    assert not unchanged.rerun and unchanged.study_update_request is None


@pytest.mark.parametrize("known", [(True, True), (True, False), (False, True)])
def test_change_report_retains_last_draft_and_all_cost_flags(known):
    revisions = [service.ChangeResult(same_document=True, study_update_request=text,
                 run=service.RunInfo(tool="check_changes", cost_usd=cost, cost_known=flag))
                 for text, cost, flag in [("first", .1, known[0]), ("last", .2, known[1]), (None, 0, True)]]
    report = service._change_report(revisions)
    assert report.study_update_request == "last"
    assert report.run.cost_usd == pytest.approx(.3)
    assert report.run.cost_known == all(known)
    revisions[-1].study_update_request = ""
    assert service._change_report(revisions).study_update_request == ""
    for revision in revisions:
        revision.study_update_request = None
    assert service._change_report(revisions).study_update_request is None
    assert service._change_report([]) is None


def test_audit_hashes_no_credentials_and_one_line(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLOCK_API_KEY", "ours_secret_do_not_log")
    output = service.date_consequence([])
    text = Path("logs/calls.jsonl").read_text(encoding="utf-8")
    line = json.loads(text)
    assert "ours_secret_do_not_log" not in text and "INTERLOCK_API_KEY" not in text
    assert line["output_sha256"] == hashlib.sha256(service._json(output).encode("utf-8")).hexdigest()
    assert line["input_sha256"] == hashlib.sha256(service._json({"items": [], "today": None}).encode("utf-8")).hexdigest()
    assert line["run_id"] == output.run.log_id and line["seconds"] == output.run.seconds
    assert len(text.splitlines()) == 1 and line["time"] and line["cost_usd"] == 0


def test_audit_threaded_appends_are_complete_json_lines(tmp_path):
    start = threading.Barrier(8)

    def write(worker: int) -> None:
        start.wait(timeout=10)
        for index in range(50):
            service._audit("ours_threaded", {"worker": worker}, {"index": index},
                           f"{worker}:{index}", 0.0, 0.0, None)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(8)))
    lines = Path("logs/calls.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 400
    assert {json.loads(line)["run_id"] for line in lines} == {f"{worker}:{index}" for worker in range(8) for index in range(50)}


def test_arbitrary_exception_is_contained_and_redacted(tmp_path, monkeypatch):
    def broken(*args):
        raise RuntimeError("ours_secret_do_not_log")
    monkeypatch.setenv("INTERLOCK_API_KEY", "ours_secret_do_not_log")
    monkeypatch.setattr(service.dates, "date_consequence", broken)
    result = service.date_consequence([])
    assert result.error == "tool error (RuntimeError)"
    assert "ours_secret_do_not_log" not in Path("logs/calls.jsonl").read_text(encoding="utf-8")


def test_invalid_date_range():
    item = DateItem(item="ours", required_on_site=date(2027, 3, 15), lead_time_weeks_min=2, lead_time_weeks_max=1)
    assert service.date_consequence([item]).error == "invalid lead-time range or order-by date"


def test_forged_package_flag_and_price_are_rejected(tmp_path):
    packages, links = demo(tmp_path)
    packages[0].values["kva"].cite.quote = "Not printed on the page"
    assert service.check_interfaces(packages, links).error == "quote not found on page 1"
    doc = page_file(tmp_path, "bid", "Our total is 100 USD.")
    bid = Bid(bidder="ours", doc=doc, price=PackageValue(value=200, unit="USD",
        cite=Cite(doc=doc, page=1, quote="Our total is 100 USD.", verified=True)))
    # A forged flag is never trusted: the price stays in the table, unverified, and blocks the award.
    for value, unit in ((200, "USD"), (100, "EUR")):
        bid.price.value, bid.price.unit = value, unit
        result = service.level_bids([], [bid], {})
        assert result.error is None and result.award.state == "needs_human"
        assert any("price cite is not verified" in item for item in result.award.open_items)


def test_build_spec_side_and_fully_rated_board(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "LLM", FakeLLM)
    doc = page_file(tmp_path, "spec", "Capacity Rating: 500 kVA")
    result = service.build_package_result(doc, "source", "transformer", supplier_doc=False)
    assert result.error is None
    record = result.package
    assert not record.supplier_doc and record.values["kva"].value == 500
    assert record.values["kva"].cite.verified
    board_doc = page_file(tmp_path, "fully", "The switchboard shall be fully-rated.")
    board = PackageRecord(package="board", type="switchboard", doc=board_doc,
        values={"series_rated": PackageValue(value=0, unit="bool",
            cite=Cite(doc=board_doc, page=1, quote="fully-rated", verified=True))})
    assert service._packages([board])[0].values["series_rated"].value == 0


@pytest.mark.parametrize("name,quote,value", [
    ("series_rated", "The assembly is fully-rated.", 0),
    ("gfp", "Ground-fault protection of equipment: provided", 1),
    ("gfp", "Ground-fault protection of equipment: not provided", 0),
])
def test_service_rechecks_all_boolean_ratings(tmp_path, name, quote, value):
    doc = page_file(tmp_path, "boolean", quote)
    board = PackageRecord(package="board", type="switchboard", doc=doc, values={
        name: PackageValue(value=value, unit="bool", cite=Cite(doc=doc, page=1, quote=quote, verified=True))})
    assert service._packages([board])[0].values[name].value == value
    board.values[name].value = 1 - value
    with pytest.raises(service.InputError, match="does not match the quote"):
        service._packages([board])
    board.values[name].value = value
    board.values[name].unit = "A"
    with pytest.raises(service.InputError, match="unit bool"):
        service._packages([board])


def tiny_project(tmp_path: Path) -> Path:
    """A whole synthetic manifest, including substitutions, bids and dates."""
    text = "SECTION 26 12 19 - TRANSFORMER\nCapacity Rating: 500 kVA\nEND OF SECTION"
    spec = page_file(tmp_path, "spec", text)
    supplier = page_file(tmp_path, "supplier", "Capacity Rating: 500 kVA. Total price: 182000 USD.")
    replacement = page_file(tmp_path, "replacement", "Capacity Rating: 500 kVA. Total price: 183000 USD.")
    config = {"project": "ours", "spec": {"doc": Path(spec).name},
              "packages": [{"name": "source", "type": "transformer", "spec_section": "transformer",
                            "submittal": Path(supplier).name}], "links": [],
              "changes": [{"old": Path(supplier).name, "new": Path(replacement).name, "package": "source"}],
              "bids": {"package": "source", "bids": [{"bidder": "ours", "doc": Path(supplier).name,
                       "price": 182000, "currency": "USD", "price_page": 1, "price_quote": "Total price: 182000 USD."}]},
              "dates": [{"item": "source", "required_on_site": "2027-03-15", "lead_time_weeks_min": 1,
                         "lead_time_weeks_max": 2, "review_days": 3}]}
    path = tmp_path / "ours_project.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def test_project_writes_every_output_with_real_processors(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "LLM", FakeLLM)
    monkeypatch.setattr(service.extraction, "LLM", FakeLLM)
    monkeypatch.setattr(service.submittal, "LLM", FakeLLM)
    calls = []
    check_changes = service.check_changes
    def track_changes(*args, **kwargs):
        assert kwargs["project"] == "ours"
        calls.append(args)
        return check_changes(*args, **kwargs)
    monkeypatch.setattr(service, "check_changes", track_changes)
    manifest = tiny_project(tmp_path)
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", "")
    result = service.run_project(manifest, tmp_path / "runs" / "out")
    assert result["error"] is None
    stem = Path(json.loads(manifest.read_text(encoding="utf-8"))["packages"][0]["submittal"]).stem
    # Same PDF as submittal and bid: the second result gets a suffix instead of overwriting the first.
    # The substitution (ours_replacement) gets its own full spec check.
    expected = {"extract.json", f"submittal_{stem}.json", "interfaces.json",
                "submittal_ours_replacement.json", "changes_0.json", "changes.json", f"submittal_{stem}_2.json",
                "level.json", "bids.json", "dates.json", "interlock_report.xlsx", "summary.json", "reverify.json",
                "trace.jsonl", "interfaces_current.json"}  # screened again on the substitute
    assert {Path(p).name for p in result["paths"]} == expected
    assert all(Path(p).is_file() for p in result["paths"])
    assert json.loads((tmp_path / "runs" / "out" / "summary.json").read_text(encoding="utf-8")) == result
    assert result["cost_usd"] == 0 and result["seconds"] >= 0
    assert result["cost_known"] is True
    requirements = json.loads((tmp_path / "runs" / "out" / "extract.json").read_text(encoding="utf-8"))["requirements"]
    assert len(requirements) == 1 and requirements[0]["verified"]
    assert service._folder.get() is None
    assert calls[0][3][0].package == calls[0][4][0].package == "source"
    assert calls[0][3][0].doc != calls[0][4][0].doc
    logs = [json.loads(s) for s in Path("logs/calls.jsonl").read_text(encoding="utf-8").splitlines()]
    # no spec read for a package with a submittal; one more check_interfaces screens the substitute
    assert len(logs) == 10 and logs[-1]["tool"] == "run_project"
    assert logs[-1]["seconds"] == result["seconds"]
    assert logs[-1]["output_sha256"] == hashlib.sha256(service._json(result).encode("utf-8")).hexdigest()


def test_project_bad_document_saves_structured_summary(tmp_path):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["spec"]["doc"] = "../x.pdf"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    result = service.run_project(manifest, tmp_path / "out")
    assert result["error"] == "document outside allowed folders"
    assert (tmp_path / "out" / "extract.json").is_file()
    assert (tmp_path / "out" / "summary.json").is_file()


@pytest.mark.parametrize("field,value,reason", [
    ("spec", None, "manifest is missing 'spec'"),
    ("spec", [], "manifest 'spec' must be an object"),
    ("spec", {}, "spec has no 'doc'"),
    ("spec", {"doc": 1}, "spec 'doc' must be text"),
    ("spec", {"doc": "ours", "first_page": "1"}, "spec 'first_page' must be an integer"),
    ("packages", {}, "manifest 'packages' must be a list"),
    ("packages", [None], "package 1 must be an object"),
    ("packages", [{"name": "t1"}], "package 't1' has no 'type'"),
    ("packages", [{"name": "t1", "type": 1}], "package 't1' 'type' must be text"),
    ("packages", [{"name": "t1", "type": "unknown", "spec_section": "transformer"}], "package 't1' has unknown type 'unknown'"),
    ("links", [{"from": "unknown_source", "to": "source"}], "link 1 names unknown package 'unknown_source'"),
    ("links", [{"from": "source", "to": "unknown_target"}], "link 1 names unknown package 'unknown_target'"),
    ("changes", [None], "change 1 must be an object"),
    ("bids", {"package": "source", "bids": [{}]}, "bid 1 has no 'bidder'"),
    ("bids", {"package": "source", "bids": [{"bidder": "ours", "doc": "ours", "price": "12"}]}, "bid 1 'price' must be a number"),
    ("bids", {"package": "source", "bids": [{"bidder": "ours", "doc": "ours", "price": 12}]}, "bid 1 has no 'currency'"),
])
def test_project_names_invalid_manifest_fields(tmp_path, monkeypatch, field, value, reason):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    if value is None:
        del config[field]
    else:
        config[field] = value
    manifest.write_text(json.dumps(config), encoding="utf-8")

    def no_extract(*args):
        pytest.fail("invalid manifest must be explained before model work")

    monkeypatch.setattr(service, "extract", no_extract)
    out = tmp_path / "out"
    result = service.run_project(manifest, out)
    assert result["error"] == reason
    assert json.loads((out / "summary.json").read_text(encoding="utf-8"))["error"] == reason


@pytest.mark.parametrize("encoding,text", [("utf-16", '{}'), ("utf-8", '{broken JSON')])
def test_project_explains_unreadable_manifest(tmp_path, encoding, text):
    manifest = tmp_path / "ours_manifest.json"
    manifest.write_text(text, encoding=encoding)
    assert service.run_project(manifest, tmp_path / "out")["error"] == "manifest is not UTF-8 JSON"


@pytest.mark.parametrize("known", [True, False])
def test_project_summary_preserves_unknown_cost(tmp_path, monkeypatch, fake_models, known):
    original = service.extract

    def extract(*args):
        result = original(*args)
        result.run.cost_known = known
        return result

    monkeypatch.setattr(service, "extract", extract)
    out = tmp_path / "out"
    result = service.run_project(tiny_project(tmp_path), out)
    assert result["error"] is None and result["cost_known"] is known
    assert json.loads((out / "summary.json").read_text(encoding="utf-8"))["cost_known"] is known


@pytest.mark.parametrize("field,value", [("required_on_site", None), ("review_days", "unknown")])
def test_project_names_invalid_date_field(tmp_path, fake_models, field, value):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    if value is None:
        del config["dates"][0][field]
    else:
        config["dates"][0][field] = value
    manifest.write_text(json.dumps(config), encoding="utf-8")
    summary = service.run_project(manifest, tmp_path / "out")
    error = next(step["error"] for step in summary["steps"] if step["step"] == "dates")
    assert f"manifest field '{field}'" in error and "ValidationError" not in error


def test_project_refuses_output_outside_allowed_folders(tmp_path, monkeypatch):
    """`run_project` is an MCP tool, so a caller must not choose where it writes."""
    manifest = tiny_project(tmp_path)
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", "")
    outside = tmp_path.parent / f"outside_{tmp_path.name}"
    result = service.run_project(manifest, outside)
    assert "output folder must be inside" in result["error"]
    assert not outside.exists()


def test_project_refuses_a_folder_another_run_is_writing(tmp_path):
    """Two runs into one folder would mix their outputs; the second writes nothing and says why."""
    manifest = tiny_project(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    (out / service.RUN_CLAIM).write_text("123 now", encoding="utf-8")
    result = service.run_project(manifest, out)
    assert "another run is writing to this output folder" in result["error"]
    assert sorted(p.name for p in out.iterdir()) == [service.RUN_CLAIM]  # nothing written, claim untouched
    assert result["paths"] == []


def test_project_releases_its_folder_claim(tmp_path):
    """The claim goes when the run ends, whether it succeeded or failed, so the folder can be run again."""
    manifest = tiny_project(tmp_path)
    out = tmp_path / "out"
    first = service.run_project(manifest, out)
    assert not (out / service.RUN_CLAIM).exists()
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["spec"]["doc"] = "../x.pdf"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    failed = service.run_project(manifest, out)
    assert failed["error"] == "document outside allowed folders" and first["error"] != failed["error"]
    assert not (out / service.RUN_CLAIM).exists()
    assert json.loads((out / "summary.json").read_text(encoding="utf-8")) == failed


def test_project_takes_over_a_crashed_runs_claim(tmp_path):
    manifest = tiny_project(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    claim = out / service.RUN_CLAIM
    claim.write_text("123 long ago", encoding="utf-8")
    old = time.time() - service.RUN_CLAIM_STALE_SECONDS - 60
    os.utime(claim, (old, old))
    result = service.run_project(manifest, out)
    assert "another run" not in (result["error"] or "")
    assert (out / "summary.json").is_file() and not claim.exists()


def test_check_documents_folders_never_collide(tmp_path, monkeypatch):
    """A folder that appears between the name choice and mkdir (another process) gets the next name."""
    made = []
    real_mkdir = Path.mkdir

    def racing_mkdir(self, *args, **kwargs):
        if not made and self.name.startswith("ours-"):
            made.append(self)
            real_mkdir(self, parents=True)  # another process wins this name first
        return real_mkdir(self, *args, **kwargs)
    monkeypatch.setattr(Path, "mkdir", racing_mkdir)
    monkeypatch.setattr(service, "run_project", lambda manifest, dest: {"dest": dest})
    monkeypatch.setattr(service, "build_manifest", lambda *a: {"project": "ours"})
    monkeypatch.setattr(service, "write_manifest", lambda path, manifest: None)
    monkeypatch.setattr(service.settings_config, "runs_dir", lambda: tmp_path / "runs")
    result = service.check_documents("spec", [])
    assert made and result["dest"] != made[0] and result["dest"].name == made[0].name + "-2"


@pytest.fixture
def fake_models(monkeypatch):
    """Run the project processors without providers or network access."""
    for module in (service, service.extraction, service.submittal):
        monkeypatch.setattr(module, "LLM", FakeLLM)


@pytest.fixture
def competing_bids(tmp_path, fake_models):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config.pop("dates")
    bids = config["bids"]["bids"]
    quote = "Installation excluded."
    for bidder, price in (("A", 182000), ("B", 183000)):
        price_quote = f"Total price: {price} USD."
        doc = page_file(tmp_path, f"bid_{bidder}", f"Capacity Rating: 500 kVA. {price_quote} {quote}")
        entry = {**bids[0], "bidder": bidder, "doc": Path(doc).name, "price": price, "price_quote": price_quote}
        if bidder == "A":
            bids[0] = entry
        else:
            bids.append(entry)
    return manifest, config, quote


@pytest.mark.parametrize("qualified", [False, True])
def test_project_bid_qualifications_hold_the_award(tmp_path, competing_bids, qualified):
    manifest, config, quote = competing_bids
    if qualified:
        for bid in config["bids"]["bids"]:
            bid["qualifications"] = [{"doc": bid["doc"], "page": 1, "quote": quote}]
    manifest.write_text(json.dumps(config), encoding="utf-8")

    award = project_output(tmp_path, manifest, "level")["award"]
    if qualified:
        assert award["state"] == "needs_human"
        assert sum("open qualification" in item and quote in item for item in award["open_items"]) == 2
    else:
        assert (award["state"], award["bidder"]) == ("recommend", "A")


@pytest.mark.parametrize("qualifications", [None, {}, [{"doc": "ours_bid_A.json", "page": 0, "quote": "Excluded."}]])
def test_project_rejects_malformed_bid_qualifications(tmp_path, competing_bids, qualifications):
    manifest, config, _ = competing_bids
    config["bids"]["bids"][0]["qualifications"] = qualifications
    manifest.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(service.InputError, match="bid 1.*qualifications"):
        service.validate_manifest(config)
    assert "qualifications" in service.run_project(manifest, tmp_path / "out")["error"]
    assert not (tmp_path / "out" / "extract.json").exists()


def test_project_rechecks_qualification_quotes(tmp_path, competing_bids):
    manifest, config, _ = competing_bids
    bid = config["bids"]["bids"][0]
    bid["qualifications"] = [{"doc": bid["doc"], "page": 1, "quote": "This quote is absent.", "verified": True}]
    manifest.write_text(json.dumps(config), encoding="utf-8")

    level = project_output(tmp_path, manifest, "level")
    assert level["award"] is None and "quote" in level["error"]


def test_project_refuses_out_of_scope_qualification_before_saving_evidence(tmp_path, competing_bids):
    manifest, config, quote = competing_bids
    outside = tmp_path.with_name(f"{tmp_path.name}-outside")
    outside.mkdir()
    doc = page_file(outside, "qualification", quote)
    config["bids"]["bids"][0]["qualifications"] = [{"doc": doc, "page": 1, "quote": quote}]
    manifest.write_text(json.dumps(config), encoding="utf-8")

    level = project_output(tmp_path, manifest, "level")
    assert level["error"] == "document outside allowed folders"
    assert not (tmp_path / "out" / "bids.json").exists()


def test_ui_manifest_qualifications_only_reference_declared_uploads(competing_bids):
    _, config, quote = competing_bids
    bid = config["bids"]["bids"][0]
    cite = {"doc": bid["doc"], "page": 1, "quote": quote}
    bid["qualifications"] = [cite]
    service.validate_manifest(config)

    cite["doc"] = "undeclared.pdf"
    with pytest.raises(service.InputError, match="declared project upload"):
        service.validate_manifest(config)


@pytest.mark.parametrize("revision,expected_gap", [
    ("Capacity Rating: 750 kVA", "changed R001: \"Capacity Rating: 500 kVA\" is now \"Capacity Rating: 750 kVA\""),
    ("Capacity Rating: 500 kVA\nThe transformer shall include a permanent oil sampling port.",
     "added requirement"),
    ("Capacity Rating: 500 kVA", None),
])
def test_project_spec_revision_delays_award(tmp_path, competing_bids, revision, expected_gap):
    manifest, config, _ = competing_bids
    revised = page_file(tmp_path, "spec_rev1", f"SECTION 26 12 19 - TRANSFORMER\n{revision}\nEND OF SECTION")
    config["changes"].append({"old": config["spec"]["doc"], "new": Path(revised).name})
    manifest.write_text(json.dumps(config), encoding="utf-8")

    award = project_output(tmp_path, manifest, "level")["award"]
    if expected_gap:
        assert award["state"] == "needs_human"
        assert any(Path(revised).name in item and expected_gap in item for item in award["open_items"])
    else:
        assert (award["state"], award["bidder"]) == ("recommend", "A")


@pytest.mark.parametrize("first_kva,latest_kva", [(500, 750), (750, 500)])
def test_project_checks_latest_chained_spec_against_bid_issue(tmp_path, competing_bids, first_kva, latest_kva):
    manifest, config, _ = competing_bids
    old = config["spec"]["doc"]
    for issue, kva in [(1, first_kva), (2, latest_kva)]:
        doc = page_file(tmp_path, f"spec_rev{issue}",
                        f"SECTION 26 12 19 - TRANSFORMER\nCapacity Rating: {kva} kVA\nEND OF SECTION")
        config["changes"].append({"old": old, "new": Path(doc).name})
        old = Path(doc).name
    manifest.write_text(json.dumps(config), encoding="utf-8")

    award = project_output(tmp_path, manifest, "level")["award"]
    if latest_kva == 500:
        assert (award["state"], award["bidder"]) == ("recommend", "A")
    else:
        assert award["state"] == "needs_human"
        assert any(f"{old} changed R001" in item for item in award["open_items"])


def test_project_missing_second_submittal_continues(tmp_path, monkeypatch, fake_models):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["packages"].append({"name": "board", "type": "switchboard", "spec_section": "transformer",
                               "submittal": "ours_missing.json"})
    config["links"] = [{"from": "source", "to": "board"}]
    manifest.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", "")
    out = tmp_path / "runs" / "partial"
    summary = service.run_project(manifest, out)
    assert summary["error"] is None
    assert {"step": "submittal_ours_missing", "tool": "check_submittal", "error": "document not found"} in summary["steps"]
    assert (out / "submittal_ours_supplier.json").is_file()
    assert json.loads((out / "submittal_ours_missing.json").read_text(encoding="utf-8"))["error"] == "document not found"
    screens = json.loads((out / "interfaces.json").read_text(encoding="utf-8"))["results"]
    assert screens and all(r["state"] == "INDETERMINATE" for r in screens if r["to_package"] == "board")
    assert (out / "level.json").is_file() and (out / "dates.json").is_file()
    assert (out / "interlock_report.xlsx").is_file()
    assert service._folder.get() is None


def test_parallel_project_matches_sequential_files(tmp_path, monkeypatch, fake_models):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["packages"].append({**config["packages"][0], "name": "second"})
    config["bids"]["bids"].append({**config["bids"]["bids"][0], "bidder": "second"})
    manifest.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", "")

    def stable(value):
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                if key in ("seconds", "log_id"):
                    continue
                if key == "paths":
                    out[key] = [Path(p).name for p in item]
                elif key == "results" and isinstance(item, dict):
                    out[key] = stable({k: v for k, v in item.items() if k != "run"})
                else:
                    out[key] = stable(item)
            return out
        if isinstance(value, list):
            return [stable(item) for item in value]
        return value

    saved = []
    for concurrency in (1, 3):
        monkeypatch.setenv("INTERLOCK_PROJECT_CONCURRENCY", str(concurrency))
        out = tmp_path / "runs" / str(concurrency)
        summary = service.run_project(manifest, out)
        assert summary["error"] is None
        assert_project_steps(summary["steps"], shared_routing=True)
        saved.append({p.name: stable(json.loads(p.read_text(encoding="utf-8"))) for p in out.glob("*.json")})
    assert saved[0] == saved[1]


def test_package_and_bid_checks_overlap_with_manifest_context(tmp_path, monkeypatch, fake_models):
    from threading import Barrier, Lock

    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["packages"].append({**config["packages"][0], "name": "second"})
    manifest.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("INTERLOCK_PROJECT_CONCURRENCY", "3")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", "")
    barrier, lock = Barrier(3), Lock()
    original = service.check_submittal
    started = []

    def check(*args):
        assert service._folder.get() == manifest.parent
        with lock:
            started.append(args[2])
            first_batch = len(started) <= 3
        if first_batch:
            barrier.wait(timeout=10)
        return original(*args)

    monkeypatch.setattr(service, "check_submittal", check)
    summary = service.run_project(manifest, tmp_path / "runs" / "overlap")
    assert summary["error"] is None
    assert_project_steps(summary["steps"], shared_routing=True)
    assert sorted(started[:3]) == ["second", "source", "source"]


@pytest.mark.parametrize("tool,shape,step", [
    ("build_package_result", service.SubmittalResult, "package_source"),
    ("check_interfaces", service.InterfaceRun, "interfaces"),
    ("check_changes", service.ChangeResult, "changes_0"),
    ("level_bids", service.LevelResult, "level"),
    ("date_consequence", service.DateRun, "dates"),
])
def test_project_tool_errors_are_local(tmp_path, monkeypatch, fake_models, tool, shape, step):
    manifest = tiny_project(tmp_path)
    if tool == "build_package_result":  # the spec is read only for a package without its own submittal
        config = json.loads(manifest.read_text(encoding="utf-8"))
        config["packages"][0].pop("submittal")
        manifest.write_text(json.dumps(config), encoding="utf-8")
    fields = {"run": service.RunInfo(tool="build_package" if tool == "build_package_result" else tool),
              "error": "ours tool unavailable"}
    if shape is service.SubmittalResult:
        fields["doc"] = "ours_spec.json"
    if shape is service.ChangeResult:
        fields["same_document"] = False
    monkeypatch.setattr(service, tool, lambda *args, **kwargs: shape(**fields))
    out = tmp_path / "out"
    summary = service.run_project(manifest, out)
    assert summary["error"] is None
    assert any(s["step"] == step and s.get("error") == "ours tool unavailable" for s in summary["steps"])
    assert json.loads((out / f"{step}.json").read_text(encoding="utf-8"))["error"] == "ours tool unavailable"
    assert (out / "dates.json").is_file() and (out / "interlock_report.xlsx").is_file()


def test_project_missing_requirements_skips_dependent_steps(tmp_path, fake_models):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    # Two sections that name no heading: nothing routes (one section alone would take the whole range).
    config["packages"][0]["spec_section"] = "no matching section"
    config["packages"].append({"name": "other", "type": "switchboard", "spec_section": "no other section"})
    manifest.write_text(json.dumps(config), encoding="utf-8")
    summary = service.run_project(manifest, tmp_path / "out")
    assert summary["error"] is None
    routing = next(s for s in summary["steps"] if s["step"] == "routing")
    assert routing["tool"] == "run_project" and "were not checked" in routing["skipped"]
    skipped = [s for s in summary["steps"][:-2] if s.get("skipped") and s["step"] != "routing"]
    assert {s["tool"] for s in skipped} == {"check_submittal", "check_interfaces", "check_changes", "level_bids"}
    assert all("no requirements" in s["skipped"] or "record is missing" in s["skipped"] for s in skipped)
    assert (tmp_path / "out" / "dates.json").is_file()


@pytest.mark.parametrize("bad_step", ["bid_doc", "date", "revision", "replacement"])  # a bad price: see bid table test
def test_project_bad_step_input_keeps_report_and_later_steps(tmp_path, fake_models, bad_step):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    if bad_step == "bid_doc":
        config["bids"]["bids"][0]["doc"] = "ours_missing.json"
    elif bad_step == "date":
        config["dates"][0]["required_on_site"] = "not a date"
    elif bad_step == "revision":
        config["changes"][0] = {"old": "../outside.json", "new": "ours_missing.json"}
    else:
        config["changes"][0]["new"] = "ours_missing.json"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    out = tmp_path / "out"
    summary = service.run_project(manifest, out)
    assert summary["error"] is None and any(s.get("error") for s in summary["steps"])
    assert (out / "interfaces.json").is_file() and (out / "interlock_report.xlsx").is_file()
    assert (out / "dates.json").is_file()


@pytest.mark.parametrize("concurrency", ["invalid", "0"])
def test_project_concurrency_setting_is_contained(tmp_path, monkeypatch, fake_models, concurrency):
    monkeypatch.setenv("INTERLOCK_PROJECT_CONCURRENCY", concurrency)
    summary = service.run_project(tiny_project(tmp_path), tmp_path / "out")
    assert summary["error"] is None and summary["steps"] == POST_STEPS


def test_project_fatal_input_still_writes_workbook(tmp_path):
    out = tmp_path / "out"
    summary = service.run_project(tmp_path / "ours_missing_manifest.json", out)
    assert summary["error"] and (out / "interlock_report.xlsx").is_file()
    assert (out / "reverify.json").is_file() and summary["steps"][-2:] == POST_STEPS


def test_project_without_gold_saves_valid_quote_proof(tmp_path, fake_models):
    out = tmp_path / "out"
    summary = service.run_project(tiny_project(tmp_path), out)
    report = json.loads((out / "reverify.json").read_text(encoding="utf-8"))
    assert report["found"] == report["total"] > 0 and report["failures"] == []
    assert summary["steps"] == POST_STEPS
    assert not (out / "scorecard.json").exists()


def test_project_preserves_old_reports_and_ignores_stale_files(tmp_path, fake_models):
    out = tmp_path / "out"
    out.mkdir()
    (out / "reverify.json").write_text("old report", encoding="utf-8")
    (out / "stale.json").write_text("{bad stale output", encoding="utf-8")
    manifest = tiny_project(tmp_path)
    for name in ("reverify_2.json", "reverify_3.json"):
        summary = service.run_project(manifest, out)
        report = json.loads((out / name).read_text(encoding="utf-8"))
        assert summary["error"] is None and str(out / name) in summary["paths"]
        assert report["found"] == report["total"] > 0 and report["failures"] == []
    assert (out / "reverify.json").read_text(encoding="utf-8") == "old report"


@pytest.mark.parametrize("unreadable", [False, True])
def test_damaged_saved_output_does_not_stop_project(tmp_path, fake_models, monkeypatch, unreadable):
    from interlock import reverify

    original = service.reverify
    read_json = reverify.read_json

    def audit(pred, **kwargs):
        if not unreadable:
            (pred / "extract.json").write_text("{bad JSON", encoding="utf-8")
        return original(pred, **kwargs)

    def read(path):
        if unreadable and path.name == "extract.json":
            raise PermissionError(str(path))
        return read_json(path)

    monkeypatch.setattr(service, "reverify", audit)
    monkeypatch.setattr(reverify, "read_json", read)
    out = tmp_path / "out"
    summary = service.run_project(tiny_project(tmp_path), out)
    assert summary["error"] is None and (out / "summary.json").is_file()
    report = json.loads((out / "reverify.json").read_text(encoding="utf-8"))
    assert report["failures"][0]["file"] == "extract.json"
    assert report["failures"][0]["reason"]


def test_reverify_crash_is_a_post_step_error(tmp_path, fake_models, monkeypatch):
    def crash(*args, **kwargs):
        raise RuntimeError(str(tmp_path))

    monkeypatch.setattr(service, "reverify", crash)
    summary = service.run_project(tiny_project(tmp_path), tmp_path / "out")
    assert summary["error"] is None
    assert summary["steps"][-2] == {"step": "reverify", "tool": "reverify",
                                     "error": "quote reverification could not finish (RuntimeError)"}
    assert summary["steps"][-1] == POST_STEPS[-1]


def test_missing_gold_names_only_the_folder(tmp_path, fake_models):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["gold"] = "labels/ours_missing"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    summary = service.run_project(manifest, tmp_path / "out")
    assert summary["steps"][-1] == {"step": "scorecard", "tool": "scorecard",
                                     "skipped": "labelled folder not found: ours_missing"}
    assert not (tmp_path / "out" / "scorecard.json").exists()


def test_gold_outside_allowed_folders_is_not_read(tmp_path, tmp_path_factory, fake_models):
    # A manifest may not point the grader at label files elsewhere on the machine ("../../...").
    project = tmp_path / "project"
    project.mkdir()
    manifest = tiny_project(project)
    outside = tmp_path_factory.mktemp("elsewhere") / "labels"  # not under the data folder
    outside.mkdir(parents=True)
    (outside / "requirements.jsonl").write_text("{}\n", encoding="utf-8")
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["gold"] = str(outside)
    manifest.write_text(json.dumps(config), encoding="utf-8")
    summary = service.run_project(manifest, tmp_path / "out")
    assert summary["steps"][-1] == {"step": "scorecard", "tool": "scorecard",
                                     "skipped": "labelled folder outside allowed folders"}
    assert not (tmp_path / "out" / "scorecard.json").exists()


@pytest.mark.parametrize("problem", ["not_importable", "error", "invalid_labels"])
def test_unavailable_scorecard_is_skipped(tmp_path, fake_models, monkeypatch, problem):
    manifest = tiny_project(tmp_path)
    (tmp_path / "ours_labels").mkdir()
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["gold"] = "ours_labels"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    if problem == "not_importable":
        monkeypatch.setitem(sys.modules, "eval.scorecard", None)
    elif problem == "error":
        from eval import scorecard

        def crash(*args):
            raise RuntimeError(str(tmp_path))
        monkeypatch.setattr(scorecard, "score_set", crash)
    summary = service.run_project(manifest, tmp_path / "out")
    assert summary["error"] is None and summary["steps"][-1].get("skipped")
    if problem == "invalid_labels":
        assert summary["steps"][-1]["skipped"] == "labelled set could not be read"
    assert str(tmp_path) not in summary["steps"][-1]["skipped"]
    assert not (tmp_path / "out" / "scorecard.json").exists()


def test_demo_manifest_writes_scorecard_without_paths(tmp_path, monkeypatch):
    from eval.scorecard import score_set

    root = Path(__file__).resolve().parents[1]
    manifest = root / "examples/demo/project.json"
    cache = root / "examples/demo/recorded_cache"
    meta = json.loads((cache / "RECORDING.json").read_text(encoding="utf-8"))
    monkeypatch.setenv("INTERLOCK_CACHE", str(cache))
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    for key in ("provider", "model", "effort"):
        monkeypatch.setenv(f"INTERLOCK_{key.upper()}", meta[key])
    out = tmp_path / "out"
    out.mkdir()
    (out / "scorecard.json").write_text("old scorecard", encoding="utf-8")
    summary = service.run_project(manifest, out)
    assert summary["error"] is None
    assert summary["steps"][-1] == {"step": "scorecard", "tool": "scorecard", "error": None}
    assert (out / "scorecard.json").read_text(encoding="utf-8") == "old scorecard"
    report = json.loads((out / "scorecard_2.json").read_text(encoding="utf-8"))
    assert report["metrics"]["A4"]["value"] == 0
    assert report["metrics"]["T1"]["status"] == "PASS"
    assert report["gold"] == "ours_demo" and report["pred"] == out.name
    expected = score_set(root / "eval/gold/ours_demo", out)
    assert report == expected and report["exit_code"] == 0
    for name in ("reverify.json", "scorecard_2.json"):
        text = (out / name).read_text(encoding="utf-8")
        assert json.dumps(str(root))[1:-1] not in text
        assert json.dumps(str(tmp_path))[1:-1] not in text
        assert root.as_posix() not in text and tmp_path.as_posix() not in text
        assert ":\\" not in text


def test_scorecard_is_found_when_the_checkout_is_not_on_the_import_path(tmp_path, fake_models, monkeypatch):
    # The installed `interlock` command, the UI server and the Docker image start with the checkout's
    # root off sys.path; the grader in eval/ must still be found, or every run skips its scorecard.
    root = str(Path(__file__).resolve().parents[1])
    monkeypatch.setattr(sys, "path", [p for p in sys.path if Path(p or ".").resolve() != Path(root)])
    for name in [m for m in sys.modules if m == "eval" or m.startswith("eval.")]:
        monkeypatch.delitem(sys.modules, name)
    manifest = tiny_project(tmp_path)
    (tmp_path / "ours_labels").mkdir()
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["gold"] = "ours_labels"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    summary = service.run_project(manifest, tmp_path / "out")
    assert summary["steps"][-1]["skipped"] == "labelled set could not be read"  # imported, then read the labels


def _transformer(folder: Path, name: str, kva: float, lines: list[str] | None = None,
                 liquid: bool = False, phases: int | None = None) -> tuple[str, PackageRecord]:
    """A transformer snapshot whose quotes are on its own synthetic page; `liquid` states the construction."""
    rated = lines or [f"Capacity Rating: {kva:g} kVA", "Secondary Voltage: 480 V", "Impedance: 5.75 %"]
    construction = ["Construction: liquid-filled"] if liquid else []
    names = ("kva", "secondary_v", "impedance_pct")
    values = ((kva, "kVA"), (480, "V"), (5.75, "%"))
    if phases is not None:
        rated = [*rated, f"Phase count: {phases} phases"]
        names += ("phases",)
        values += ((phases, "count"),)
    path = folder / f"ours_{name}.json"
    path.write_text(json.dumps(["\n".join([*rated, *construction, "Windings shall be copper.", PADDING])]), encoding="utf-8")
    doc = str(path)
    record = PackageRecord(package="t1", type="transformer", doc=doc, values={
        key: PackageValue(value=value, unit=unit, cite=Cite(doc=doc, page=1, quote=quote))
        for key, (value, unit), quote in zip(names, values, rated, strict=True)})
    if liquid:
        record.values["dry_type"] = PackageValue(value=0, unit="bool", cite=Cite(doc=doc, page=1, quote=construction[0]))
    return doc, record


def _series_board(folder: Path) -> PackageRecord:
    doc = page_file(folder, "board", "Short circuit rating: 65 kA\nSeries rated: series rated")
    return PackageRecord(package="board", type="switchboard", doc=doc, values={
        "sccr_ka": PackageValue(value=65, unit="kA", cite=Cite(doc=doc, page=1, quote="Short circuit rating: 65 kA")),
        "series_rated": PackageValue(value=1, unit="bool", cite=Cite(doc=doc, page=1, quote="Series rated: series rated"))})


@pytest.mark.parametrize("settings", [{"series_forbidden": True}, {"iec": True}])
def test_change_rerun_keeps_the_project_settings(tmp_path, settings):
    board = _series_board(tmp_path)
    links = [Link(from_package="t1", to_package="board", source="caller")]
    old_doc, old = _transformer(tmp_path, "t1_rev0", 2000)
    new_doc, new = _transformer(tmp_path, "t1_rev1", 2550)  # IEEE -7.5%: 57.7 kA (PASS); IEC -10%: 59.3 kA
    first = service.check_interfaces([old, board], links, **settings)
    change = service.check_changes(old_doc, new_doc, [], [old, board], [new, board], links, first.results, **settings)
    full = service.check_interfaces([new, board], links, **settings)
    fault = lambda rows: next(r for r in rows if r.rule == "fault_duty")
    assert change.error is None and change.same_document
    assert fault(change.rerun).state == fault(full.results).state == "INVESTIGATE"


@pytest.mark.parametrize("new_lines", [
    ["OURS Maker B liquid filled unit data.", "Rated power 3000 kVA", "LV 480 V", "Percent impedance 5.75 %"],
    ["Addendum 2: revise the unit to the following.", "Rated power 3000 kVA", "LV 480 V", "Percent impedance 5.75 %"],
])
def test_substitution_from_another_document_is_still_screened(tmp_path, new_lines):
    board = _series_board(tmp_path)
    links = [Link(from_package="t1", to_package="board", source="caller")]
    old_doc, old = _transformer(tmp_path, "t1_maker_a", 2000, ["OURS Maker A cast coil submittal, sheet 1.",
                                                                "Capacity Rating: 2000 kVA", "Secondary Voltage: 480 V",
                                                                "Impedance: 5.75 %"][1:])
    new_doc, new = _transformer(tmp_path, "t1_maker_b", 3000, new_lines[1:])
    Path(new_doc).write_text(json.dumps(["\n".join(new_lines) + "\nAluminium conductors, FR3 fluid."]), encoding="utf-8")
    first = service.check_interfaces([old, board], links)
    change = service.check_changes(old_doc, new_doc, [], [old, board], [new, board], links, first.results)
    assert change.error is None and change.needs_human  # the text comparison still goes to a person
    assert [(r.rule, r.state, r.result) for r in change.rerun if r.rule == "fault_duty"] == [("fault_duty", "INVESTIGATE", 69.7)]


def _utility(folder: Path) -> PackageRecord:
    doc = page_file(folder, "utility", "Available fault level: 250 MVA")
    return PackageRecord(package="grid", type="utility", doc=doc, values={
        "fault_mva": PackageValue(value=250, unit="MVA", cite=Cite(doc=doc, page=1, quote="Available fault level: 250 MVA"))})


@pytest.mark.parametrize("setting", ["series_forbidden", "iec", "utility"])
def test_change_rerun_defaults_to_the_previous_settings(tmp_path, setting):
    """A caller who repeats only the documents and snapshots gets the screening it had before."""
    settings = {"utility": _utility(tmp_path)} if setting == "utility" else {setting: True}
    board = _series_board(tmp_path)
    links = [Link(from_package="t1", to_package="board", source="caller")]
    # Quote the phase count and construction so this isolates the inherited settings.
    old_doc, old = _transformer(tmp_path, "t1_rev0", 2000, liquid=True, phases=3)
    new_doc, new = _transformer(tmp_path, "t1_rev1", 2550, liquid=True, phases=3)
    first = service.check_interfaces([old, board], links, **settings)
    change = service.check_changes(old_doc, new_doc, [], [old, board], [new, board], links, first.results)
    full = service.check_interfaces([new, board], links, **settings)
    fault = lambda rows: next(r for r in rows if r.rule == "fault_duty")
    assert change.error is None
    assert (fault(change.rerun).state, fault(change.rerun).result) == (fault(full.results).state, fault(full.results).result)
    # An explicit setting still wins over what the previous results show.
    if setting != "utility":
        plain = service.check_changes(old_doc, new_doc, [], [old, board], [new, board], links, first.results, **{setting: False})
        assert fault(plain.rerun).state == "PASS"


def test_project_bad_price_keeps_the_bid_table(tmp_path, fake_models):
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["bids"]["bids"][0]["price_quote"] = "not on this page"
    manifest.write_text(json.dumps(config), encoding="utf-8")
    service.run_project(manifest, tmp_path / "out")
    level = json.loads((tmp_path / "out" / "level.json").read_text(encoding="utf-8"))
    assert level["error"] is None and level["rows"]
    assert level["award"]["state"] == "needs_human"
    assert any("price cite is not verified" in item for item in level["award"]["open_items"])


def test_project_reads_spec_ratings_in_range_and_only_when_used(tmp_path, monkeypatch):
    pages_seen = []

    class Counting(FakeLLM):
        def json(self, system, user, schema, **kwargs):
            if schema.__name__ == "Ratings":
                pages_seen.append([page["page"] for page in json.loads(user)["pages"]])
            return super().json(system, user, schema, **kwargs)

    for module in (service, service.extraction, service.submittal):
        monkeypatch.setattr(module, "LLM", Counting)
    manifest = tiny_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    other = "SECTION 26 32 13 - GENERATORS\nOURS other section: Capacity Rating: 2500 kVA\nEND OF SECTION" + PADDING
    spec = tmp_path / "ours_bigspec.json"
    spec.write_text(json.dumps(["SECTION 26 12 19 - TRANSFORMER\nCapacity Rating: 500 kVA\nEND OF SECTION" + PADDING]
                               + [other] * 24), encoding="utf-8")
    config["spec"] = {"doc": spec.name, "first_page": 1, "last_page": 1}
    config["packages"].append({"name": "board", "type": "switchboard", "spec_section": "transformer"})
    for key in ("bids", "changes"):
        config.pop(key)
    manifest.write_text(json.dumps(config), encoding="utf-8")
    summary = service.run_project(manifest, tmp_path / "out")
    names = {Path(p).name for p in summary["paths"]}
    assert summary["error"] is None and pages_seen
    assert all(page == 1 for request in pages_seen for page in request), pages_seen
    # A package with a submittal takes its ratings from it; only "board" needs the spec's values.
    assert "package_board.json" in names and "package_source.json" not in names


def test_malformed_finding_stays_inside_service_error_boundary(tmp_path):
    """A malformed direct caller payload must still return a tool error envelope."""
    doc = page_file(tmp_path, "bad_finding", "The transformer shall be rated 500 kVA.")
    result = service.check_changes(doc, doc, [{"requirement_id": "R001"}])
    assert result.error == "tool error (ValidationError)"
    assert result.run.log_id


def timed_project(tmp_path: Path, replacement: str = "Capacity Rating: 500 kVA. Total price: 183000 USD.",
                  **date_keys) -> Path:
    """tiny_project with cited lead times on the latest submittal and the bid, and a fixed as_of."""
    manifest = tiny_project(tmp_path)
    page_file(tmp_path, "supplier", "Capacity Rating: 500 kVA. Total price: 182000 USD.\n"
              "Lead time: 10 to 12 weeks after approved submittals.\nReview cycle: 14 days.")
    page_file(tmp_path, "replacement", replacement + "\nLead time: 10 to 12 weeks.\nReview cycle: 14 days.")
    config = json.loads(manifest.read_text(encoding="utf-8"))
    config["as_of"] = "2026-12-01"
    config["dates"] = [{"item": "source", "required_on_site": "2027-06-01", "lead_time_weeks_min": 10,
                        "lead_time_weeks_max": 12, "review_days": 14, "lead_time_page": 1,
                        "lead_time_quote": "Lead time: 10 to 12 weeks", "review_page": 1,
                        "review_quote": "Review cycle: 14 days", **date_keys}]
    config["bids"]["bids"][0].update({"lead_time_weeks_min": 10, "lead_time_weeks_max": 12, "lead_time_page": 1,
                                      "lead_time_quote": "Lead time: 10 to 12 weeks after approved submittals",
                                      "lead_time_basis": "approval"})
    manifest.write_text(json.dumps(config), encoding="utf-8")
    return manifest


def project_output(tmp_path: Path, manifest: Path, name: str) -> dict:
    result = service.run_project(manifest, tmp_path / "out")
    assert result["error"] is None, result["error"]
    return json.loads((tmp_path / "out" / f"{name}.json").read_text(encoding="utf-8"))


def test_project_dates_use_as_of_and_verified_quotes(tmp_path, fake_models):
    row = project_output(tmp_path, timed_project(tmp_path), "dates")["results"][0]
    assert (date.fromisoformat(row["order_by_earliest"]) - date(2026, 12, 1)).days == row["spare_days_min"]
    assert row["confidence"] == CONFIDENCE["code_calc"] and row["rank"] == 1
    assert any("p. 1" in driver for driver in row["drivers"]) and "typed by the caller" not in row["calc"]


@pytest.mark.parametrize("key,quote", [("lead_time_quote", "Lead time: 9 to 12 weeks"),
                                       ("lead_time_quote", "Lead time is quoted on request"),
                                       ("review_quote", "Review cycle: 30 days")])
def test_project_date_quote_that_does_not_check_out_counts_as_typed(tmp_path, fake_models, key, quote):
    row = project_output(tmp_path, timed_project(tmp_path, **{key: quote}), "dates")["results"][0]
    if key == "lead_time_quote":
        assert row["confidence"] == CONFIDENCE["code_calc_uncited"]
    else:
        assert "review period typed by the caller" in row["calc"]


def test_project_open_findings_come_from_the_latest_revision(tmp_path, fake_models):
    first = project_output(tmp_path, timed_project(tmp_path), "dates")["results"][0]
    assert first["cycles"] == 1
    revised = timed_project(tmp_path, "Capacity Rating: 450 kVA. Total price: 183000 USD.",
                            open_findings=["ignored"])  # the run's own findings win over the manifest
    row = project_output(tmp_path, revised, "dates")["results"][0]
    assert row["cycles"] == 2 and any("R001" in driver for driver in row["drivers"])
    assert not any("ignored" in driver for driver in row["drivers"])
    assert (date.fromisoformat(first["submit_by"]) - date.fromisoformat(row["submit_by"])).days == 14


def test_project_leveling_gets_the_required_on_site_date(tmp_path, fake_models):
    level = project_output(tmp_path, timed_project(tmp_path), "level")
    assert [(row["item"], row["state"]) for row in level["delivery"]] == [("ours", "on_track")]
    assert level["delivery"][0]["submit_by"] is not None
    assert level["award"]["open_items"] == ["one bid, no competition"]  # the single-bid policy still applies


@pytest.mark.parametrize("change,reason", [
    (lambda c: c.update(as_of="2026-13-01"), "manifest 'as_of' must be a date written YYYY-MM-DD"),
    (lambda c: c["bids"]["bids"][0].pop("lead_time_weeks_max"), "bid 1 'lead_time_weeks_max' must be a number"),
    (lambda c: c["bids"]["bids"][0].pop("lead_time_quote"), "bid 1 has no 'lead_time_quote'"),
    (lambda c: c["bids"]["bids"][0].update(lead_time_basis="eventually"),
     "bid 1 'lead_time_basis' must be approval, order or unknown"),
])
def test_project_names_invalid_time_keys(tmp_path, change, reason):
    manifest = timed_project(tmp_path)
    config = json.loads(manifest.read_text(encoding="utf-8"))
    change(config)
    manifest.write_text(json.dumps(config), encoding="utf-8")
    assert service.run_project(manifest, tmp_path / "out")["error"] == reason


def test_level_bids_tool_reverifies_lead_time_cites(tmp_path):
    doc = page_file(tmp_path, "bid", "Lead time: 10 to 12 weeks after approved submittals")
    lead = service.LeadTime(weeks_min=10, weeks_max=14, cite=Cite(doc=doc, page=1, quote="Lead time: 10 to 12 weeks",
                                                                  verified=True))
    bid = Bid(bidder="ours", doc=doc, lead_time=lead)
    result = service.level_bids([], [bid], {"ours": []}, date(2027, 6, 1), 14, date(2026, 12, 1))
    assert result.error is None and result.delivery == []
    assert "lead time cite is not verified for this bid" in " ".join(result.award.open_items)


# Requirement routing (route_requirements): subheadings follow their section; nothing vanishes.
def _routed_req(rid: str, package: str):
    from interlock.schema import Requirement
    return Requirement(id=rid, doc="ours_spec", page=1, package=package, quote=f"quote {rid}",
                       parameter="p", kind="words", operator="text")


def test_routing_single_section_takes_every_requirement():
    from interlock.service import route_requirements
    reqs = [_routed_req("R1", ""), _routed_req("R2", "engine"), _routed_req("R3", "generator set")]
    routed, unrouted = route_requirements(reqs, {"g1": "generator", "g2": "Generator"})
    assert [r.id for r in routed["g1"]] == ["R1", "R2", "R3"] == [r.id for r in routed["g2"]]
    assert unrouted == []


def test_routing_subheadings_inherit_the_last_matched_section():
    from interlock.service import route_requirements
    reqs = [_routed_req("R1", "general"), _routed_req("R2", "pad-mounted transformers"),
            _routed_req("R3", "accessories"), _routed_req("R4", "switchboards"), _routed_req("R5", "")]
    routed, unrouted = route_requirements(reqs, {"t1": "transformer", "msb1": "switchboard"})
    assert [r.id for r in routed["t1"]] == ["R2", "R3"]
    assert [r.id for r in routed["msb1"]] == ["R4", "R5"]
    assert [r.id for r in unrouted] == ["R1"]


def test_routing_heading_naming_two_sections_goes_to_both():
    from interlock.service import route_requirements
    reqs = [_routed_req("R1", "transformer and switchboard interface"), _routed_req("R2", "ratings")]
    routed, _ = route_requirements(reqs, {"t1": "transformer", "msb1": "switchboard"})
    assert [r.id for r in routed["t1"]] == ["R1", "R2"] == [r.id for r in routed["msb1"]]


def test_routing_empty_section_name_gets_nothing():
    from interlock.service import route_requirements
    reqs = [_routed_req("R1", "transformer")]
    routed, unrouted = route_requirements(reqs, {"t1": "transformer", "x": ""})
    assert routed["x"] == [] and [r.id for r in routed["t1"]] == ["R1"] and unrouted == []


def test_shared_section_warns_without_blocking_award(monkeypatch, tmp_path):
    from interlock.schema import Coverage, ExtractResult, RunInfo

    project = service._Project({"paths": [], "steps": [], "counts": {}, "cost_usd": 0.0,  # type: ignore[typeddict-item]
                                "cost_known": True, "seconds": 0.0, "error": None})
    project.dest = tmp_path
    project.config = {
        "spec": {"doc": "ours"},
        "packages": [
            {"name": "g1", "type": "generator", "spec_section": "generator"},
            {"name": "g2", "type": "generator", "spec_section": "Generator"},
        ],
    }

    def fake_extract(*_args):
        return ExtractResult(doc="ours", first_page=1, last_page=1, requirements=[],
                             coverage=Coverage(units=0, accounted=0, requirements=0), run=RunInfo(tool="extract"))

    monkeypatch.setattr(service, "extract", fake_extract)
    project.extract()
    shared = [step for step in project.summary["steps"] if step.get("step") == "routing_shared"]
    assert len(shared) == 1 and "g1" in shared[0]["skipped"] and "g2" in shared[0]["skipped"]
    assert not any("share spec section" in gap for gap in project.spec_gaps())


def test_distinct_sections_do_not_warn(monkeypatch, tmp_path):
    from interlock.schema import Coverage, ExtractResult, RunInfo

    project = service._Project({"paths": [], "steps": [], "counts": {}, "cost_usd": 0.0,  # type: ignore[typeddict-item]
                                "cost_known": True, "seconds": 0.0, "error": None})
    project.dest = tmp_path
    project.config = {
        "spec": {"doc": "ours"},
        "packages": [
            {"name": "t1", "type": "transformer", "spec_section": "transformer"},
            {"name": "msb1", "type": "switchboard", "spec_section": "switchboard"},
        ],
    }

    def fake_extract(*_args):
        return ExtractResult(doc="ours", first_page=1, last_page=1, requirements=[],
                             coverage=Coverage(units=0, accounted=0, requirements=0), run=RunInfo(tool="extract"))

    monkeypatch.setattr(service, "extract", fake_extract)
    project.extract()
    assert not any(step.get("step") == "routing_shared" for step in project.summary["steps"])


def test_investigate_screen_counts_as_an_open_item_for_its_packages():
    project = service._Project({})  # type: ignore[arg-type]
    project.latest = {}
    screen = {"rule": "fault_duty", "from_package": "t1", "to_package": "msb1", "state": "INVESTIGATE", "confidence": 0.9}
    project.screens = [InterfaceResult(**screen), InterfaceResult(**screen | {"rule": "voltage_match", "state": "PASS"})]
    entry = {"item": "t1", "required_on_site": "2027-09-01", "lead_time_weeks_min": 30, "lead_time_weeks_max": 38}
    assert project.date_item(entry).open_findings == ["fault duty screen t1->msb1"]
    assert project.date_item(entry | {"item": "msb1"}).open_findings == ["fault duty screen t1->msb1"]
    assert project.date_item(entry | {"item": "ups1"}).open_findings == []


@pytest.mark.parametrize("name", ["x/../../../outside", r"..\..\x", "..", "a b", "", "x" * 41])
def test_package_names_that_could_leave_the_run_folder_are_refused(tmp_path, name):
    manifest = {"spec": {"doc": "s.pdf"}, "packages": [{"name": name, "type": "transformer", "spec_section": "t"}]}
    with pytest.raises(service.InputError, match="name must be"):
        service.validate_manifest(manifest)


def test_saving_an_output_outside_the_run_folder_is_refused(tmp_path):
    project = service._Project({"paths": [], "steps": [], "counts": {}, "cost_usd": 0.0,  # type: ignore[typeddict-item]
                                "cost_known": True, "seconds": 0.0, "error": None})
    project.dest = tmp_path / "out"
    project.dest.mkdir()
    with pytest.raises(service.InputError, match="not allowed"):
        project.save("package_x/../../escaped", service.DateRun(run=service.RunInfo(tool="t")))
    assert not (tmp_path / "escaped.json").exists()


@pytest.mark.parametrize("quote, numbers, unit, ok", [
    ("Lead time: 30 to 38 weeks after approved submittals", [30, 38], "weeks", True),
    ("Lead time 30-38 wks ARO", [30, 38], "weeks", True),
    ("Lead time: 12 months after approval.", [12, 12], "weeks", False),
    ("Main breaker: 600 A.", [600, 600], "weeks", False),
    ("Review cycle: 14 days", [14], "days", True),
    ("Engineer review within 21 calendar days.", [21], "days", True),
    ("Review: 10 working days", [10], "days", False),
    ("Lead time: 38 weeks; review 14 days", [14], "weeks", False),  # 14 is days, not weeks
    ("Lead time 14 to 30 weeks", [14, 14], "weeks", False),  # the optimistic end alone is not the quote
    ("Lead time 14 to 30 weeks", [30, 30], "weeks", False),
    ("Lead time 14 weeks for the frame, 30 weeks for the core", [14, 30], "weeks", True),
])
def test_time_quotes_verify_only_in_their_own_unit(tmp_path, monkeypatch, quote, numbers, unit, ok):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    doc = tmp_path / "ours_sheet.json"
    doc.write_text(json.dumps([quote + PADDING]), encoding="utf-8")
    cite = Cite(doc=str(doc), page=1, quote=quote)
    if ok:
        assert service._number_cite(cite, numbers, unit).verified
    else:
        with pytest.raises(service.InputError):
            service._number_cite(cite, numbers, unit)


def test_an_unfinished_check_or_a_screen_missing_inputs_is_open_on_the_schedule():
    # A package whose check errored must stay open on the schedule.
    project = service._Project({})  # type: ignore[arg-type]
    project.definitions = {"t1": {"name": "t1", "type": "transformer", "spec_section": "t", "submittal": "t1.pdf"},
                           "t2": {"name": "t2", "type": "transformer", "spec_section": "t"}}
    project.latest = {}
    gap = {"rule": "fault_duty", "from_package": "t1", "to_package": "msb1", "state": "INDETERMINATE", "confidence": 0.95}
    project.screens = [InterfaceResult(**gap)]
    entry = {"item": "t1", "required_on_site": "2027-09-01", "lead_time_weeks_min": 30, "lead_time_weeks_max": 38}
    assert project.date_item(entry).open_findings == ["submittal check did not finish",
                                                      "fault duty screen t1->msb1 (inputs missing)"]
    assert project.date_item(entry | {"item": "t2"}).open_findings == []  # no submittal declared yet: nothing to clear


def test_spec_context_is_path_guarded(monkeypatch):
    loaded, called = [], []
    monkeypatch.setattr(service, "_load", lambda doc: loaded.append(doc) or (doc, [f"{doc} page"]))
    monkeypatch.setattr(service.submittal, "check_submittal",
                        lambda *args, **kwargs: called.append(kwargs) or service.SubmittalResult(doc=args[1]))
    req = {"id": "R1", "doc": "C:/ours_elsewhere/spec.pdf", "page": 1, "package": "generator",
           "quote": "c. Run time meter.", "parameter": "run_time_meter", "kind": "words", "operator": "text"}
    result = service.check_submittal([req], "ours_supplier", "g1", "generator")
    # The requirement check refuses the spec path before any spec page is read for list context.
    assert result.error == "document outside allowed folders" and loaded == ["ours_supplier"] and called == []

    monkeypatch.setattr(service, "_requirements", lambda items: [service.Requirement.model_validate(i) for i in items])
    service.check_submittal([req | {"doc": "ours_spec"}], "ours_supplier", "g1", "generator")
    assert called == [{"spec_pages": {"ours_spec": ["ours_spec page"]}}]


# Commercial ledger inputs: adjustment quotes are re-checked on the bid's own document.
def test_level_bids_reverifies_adjustment_cites(tmp_path):
    from interlock.schema import Adjustment
    text = "Total price: 100 USD. Installation excluded. Installation adder: USD 20."
    files = {name: page_file(tmp_path, f"bid_{name}", text.replace("100", price))
            for name, price in (("a", "100"), ("b", "150"))}

    def priced(name: str, scope_quote: str, amount_quote: str) -> Bid:
        doc = files[name]
        price_quote = f"Total price: {100 if name == 'a' else 150} USD."
        return Bid(bidder=name, doc=doc, price=PackageValue(
            value=100 if name == "a" else 150, unit="USD", cite=Cite(doc=doc, page=1, quote=price_quote)),
            adjustments=[Adjustment(kind="add_back", item="installation", basis="firm", amount=20,
                                    scope=Cite(doc=doc, page=1, quote=scope_quote, verified=True),
                                    amount_cite=Cite(doc=doc, page=1, quote=amount_quote, verified=True))])

    good = service.level_bids([], [priced("a", "Installation excluded.", "Installation adder: USD 20."),
                                   priced("b", "Installation excluded.", "Installation adder: USD 20.")], {})
    assert good.error is None
    assert {row.bidder: row.known_total for row in good.award.ledger} == {"a": 120, "b": 170}
    # Forged flags are not trusted: an absent scope quote or a wrong amount leaves the line unknown.
    forged = service.level_bids([], [priced("a", "Installation included.", "Installation adder: USD 20."),
                                     priced("b", "Installation excluded.", "Installation adder: USD 25.")], {})
    assert forged.error is None
    assert {row.bidder: row.unknown_items for row in forged.award.ledger} == {"a": ["installation"],
                                                                               "b": ["installation"]}
    assert all(row.firm == 0 for row in forged.award.ledger)


@pytest.mark.parametrize("change, reason", [
    ({"basis": "guess"}, "bid 1 adjustment 1: manifest field 'basis'"),
    ({"amount": -5}, "bid 1 adjustment 1: manifest field 'amount'"),
    ({"doc": "elsewhere.pdf"}, "bid 1 adjustment 1 has unknown field 'doc'"),
    ({"amount_page": 1}, "bid 1 adjustment 1 needs both 'amount_page' and 'amount_quote'"),
    ({"quote": None}, "bid 1 adjustment 1: manifest field 'scope.quote'"),
])
def test_manifest_adjustment_fields_named(competing_bids, change, reason):
    _, config, quote = competing_bids
    entry = {"kind": "add_back", "item": "installation", "page": 1, "quote": quote, "basis": "unknown"}
    config["bids"]["bids"][0]["adjustments"] = [entry]
    service.validate_manifest(config)
    entry.update(change)
    with pytest.raises(service.InputError, match=re.escape(reason)):
        service.validate_manifest(config)


def test_project_unpriced_add_back_on_cheapest_holds_award(tmp_path, competing_bids):
    manifest, config, quote = competing_bids
    config["bids"]["bids"][0]["adjustments"] = [
        {"kind": "add_back", "item": "installation", "page": 1, "quote": quote, "basis": "unknown"}]
    manifest.write_text(json.dumps(config), encoding="utf-8")

    level = project_output(tmp_path, manifest, "level")
    award = level["award"]
    assert (award["state"], award["bidder"]) == ("needs_human", None)
    assert "A stays lowest while installation total at most USD 1000; above that the award moves to B" \
        in award["open_items"]
    assert award["questions"] == [f'Please confirm a firm price for installation, excluded at ours_bid_A.json p1: "{quote}"']
    saved = json.loads((tmp_path / "out" / "bids.json").read_text(encoding="utf-8"))
    assert saved[0]["adjustments"][0]["scope"]["doc"] == saved[0]["doc"]


# Exchange rates: a rate quote is re-checked at the boundary and must print the rate; a supplied flag is not trusted.
def test_level_bids_reverifies_exchange_rate_cites(tmp_path):
    from interlock.schema import FxRate
    bid_a = page_file(tmp_path, "bid_a", "Total price: 100000 EUR.")
    bid_b = page_file(tmp_path, "bid_b", "Total price: 112000 USD.")
    rates = page_file(tmp_path, "rates", "Reference rate 7 December 2026: EUR/USD 1.0832.")
    bids = [Bid(bidder=name, doc=doc, price=PackageValue(value=value, unit=unit, cite=Cite(
        doc=doc, page=1, quote=f"Total price: {value} {unit}."))) for name, doc, value, unit in
        (("a", bid_a, 100000, "EUR"), ("b", bid_b, 112000, "USD"))]

    def level(quote: str, rate: float = 1.0832):
        fx = FxRate(from_ccy="EUR", to_ccy="USD", rate=rate, rate_date=date(2026, 12, 7),
                    source=Cite(doc=rates, page=1, quote=quote, verified=True))
        return service.level_bids([], bids, {}, fx_rates=[fx], decision_date=date(2026, 12, 8),
                                  base_currency="USD")

    good = level("EUR/USD 1.0832")
    assert good.error is None
    assert any("converted EUR 100,000 × 1.0832 (rate 2026-12-07, ours_rates.json p1)" in r for r in good.award.reasons)
    for forged in (level("EUR/USD 1.0900"), level("EUR/USD 1.0832", rate=1.09)):
        assert forged.error is None
        assert "prices in different currencies" in forged.award.reasons
        assert any("has no verified quote or approval" in item for item in forged.award.open_items)


def test_exchange_rate_quote_must_state_the_direction(tmp_path):
    """"USD per EUR 1.2" is EUR -> USD; supplied as USD -> EUR it would turn EUR 100,000 into USD 83,333."""
    from interlock.schema import FxRate
    bid_a = page_file(tmp_path, "bid_a", "Total price: 100000 EUR.")
    bid_b = page_file(tmp_path, "bid_b", "Total price: 110000 USD.")
    rates = page_file(tmp_path, "rates", "Reference rate 7 December 2026: USD per EUR 1.2, and 1 GBP = 1.27 USD.")
    bids = [Bid(bidder=name, doc=doc, price=PackageValue(value=value, unit=unit, cite=Cite(
        doc=doc, page=1, quote=f"Total price: {value} {unit}."))) for name, doc, value, unit in
        (("a", bid_a, 100000, "EUR"), ("b", bid_b, 110000, "USD"))]

    def level(from_ccy: str, to_ccy: str, quote: str):
        fx = FxRate(from_ccy=from_ccy, to_ccy=to_ccy, rate=1.2, rate_date=date(2026, 12, 7),
                    source=Cite(doc=rates, page=1, quote=quote, verified=True))
        return service.level_bids([], bids, {}, fx_rates=[fx], decision_date=date(2026, 12, 8),
                                  base_currency="USD").award

    reversed_pair = level("USD", "EUR", "USD per EUR 1.2")
    assert any("has no verified quote or approval" in item for item in reversed_pair.open_items)
    assert not any("converted" in reason for reason in reversed_pair.reasons)
    right = level("EUR", "USD", "USD per EUR 1.2")
    assert any("converted EUR 100,000 × 1.2 (rate 2026-12-07, ours_rates.json p1) = USD 120,000.00" in reason
               for reason in right.reasons)
    undirected = level("EUR", "USD", "rate 1.2")  # no direction printed
    assert any("has no verified quote or approval" in item for item in undirected.open_items)


def test_run_project_contains_an_invalid_output_path(tmp_path):
    """A null byte in out_dir is the caller's input: the reply says so and nothing raises."""
    summary = service.run_project(tmp_path / "missing.json", "bad\x00dir")
    assert summary["error"] and "not a valid path" in summary["error"]


def test_changes_on_an_ocr_read_page_go_to_a_person(tmp_path, monkeypatch):
    """Two versions that differ only on a page read by OCR: the diff is a reading of a picture, so a person
    confirms it instead of the tool marking it changed at high confidence."""
    old = page_file(tmp_path, "old", "The transformer impedance shall be 5.75 percent at the rated kVA.")
    new = page_file(tmp_path, "new", "The transformer impedance shall be 5.50 percent at the rated kVA.")
    monkeypatch.setattr(service.docs, "ocr_pages", lambda doc: {1: [[0, 0, 1, 1, "x"]]} if "new" in str(doc) else {})
    result = service.check_changes(old, new)
    assert result.error is None and result.changes == []
    assert any("confirm document changes by hand" in note for note in result.needs_human)


@pytest.mark.parametrize("dated", [False, True])
def test_manifest_fx_rechecked_with_decision_date(tmp_path, monkeypatch, fake_models, dated):
    path = tiny_project(tmp_path)
    config = json.loads(path.read_text(encoding="utf-8"))
    quote = "EUR/USD 1.0832"
    doc = page_file(tmp_path, "rates", quote)
    config.update(as_of="2026-12-08", base_currency="USD",
                  fx_rates=[{"from_ccy": "EUR", "to_ccy": "USD", "rate": 1.0832, "rate_date": "2026-12-07",
                             "doc": Path(doc).name, "page": 1, "quote": quote}])
    if dated:
        config["decision_date"] = "2026-12-09"
    else:
        del config["dates"]
    path.write_text(json.dumps(config), encoding="utf-8")
    seen = []
    original = service.leveling.level_bids

    def capture(*args):
        rates, decision, base = args[-3:]
        seen.append((rates[0].source.verified, decision, base))
        return original(*args)

    monkeypatch.setattr(service.leveling, "level_bids", capture)
    assert service.run_project(path, tmp_path / "out")["error"] is None
    assert seen == [(True, date(2026, 12, 9 if dated else 8), "USD")]
