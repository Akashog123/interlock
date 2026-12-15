"""Schedule CSV (K1 §3.4): one pure parser, contained resolution, and the run_project step that turns
rows into required-on-site dates without changing a run that names no schedule."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_service import fake_models as fake_models  # noqa: PLC0414
from test_service import offline as offline  # noqa: PLC0414
from test_service import tiny_project
from test_service import tmp_path as tmp_path  # noqa: PLC0414

from interlock import manifest, paths, service
from interlock.manifest import ScheduleError, parse_schedule

DEMO_ROW = "Energise main switchboard MSB-1,2027-09-20,t1"
HEADER = "activity,need_by,item"


def csv_text(*rows: str, header: str = HEADER, end: str = "\n") -> str:
    return end.join([header, *rows]) + end


def link_dir(link: Path, target: Path) -> None:
    """A directory symlink, or on Windows without the symlink privilege a junction."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("cannot create a directory link here")
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


# --- Parser ---------------------------------------------------------------------------------------------------

def test_demo_format_parses_into_rows():
    assert parse_schedule(csv_text(DEMO_ROW)) == [
        {"row": 2, "activity": "Energise main switchboard MSB-1", "need_by": "2027-09-20", "item": "t1"}]


@pytest.mark.parametrize("text", [
    "\ufeff" + csv_text(DEMO_ROW),                       # Excel's UTF-8 BOM
    csv_text(DEMO_ROW, end="\r\n"),                      # CRLF line ends
    "\ufeff" + csv_text(DEMO_ROW, end="\r\n"),
    HEADER + "\n" + DEMO_ROW,                            # no final newline
])
def test_bom_and_crlf_are_accepted(text):
    [row] = parse_schedule(text)
    assert row == {"row": 2, "activity": "Energise main switchboard MSB-1", "need_by": "2027-09-20", "item": "t1"}


def test_quoted_cells_and_blank_rows_keep_row_numbers():
    rows = parse_schedule(csv_text('"Pull feeders, east riser",2027-08-01,t1', "", ",,", "Test,2027-08-02,msb1"))
    assert [(r["row"], r["activity"], r["item"]) for r in rows] == [
        (2, "Pull feeders, east riser", "t1"), (5, "Test", "msb1")]


@pytest.mark.parametrize("text,message", [
    ("", "schedule is empty"),
    ("\ufeff", "schedule is empty"),
    (csv_text(), "no rows under its header"),             # header only
    (csv_text("", ",,"), "no rows under its header"),
    (csv_text(DEMO_ROW, header="Activity,Need_By,Item"), "first line must be exactly activity,need_by,item"),
    (csv_text(DEMO_ROW, header="activity,need_by,item,notes"), "first line must be exactly"),
    (csv_text(DEMO_ROW, header="item,need_by,activity"), "first line must be exactly"),
    (csv_text(DEMO_ROW, header="activity;need_by;item"), "first line must be exactly"),
])
def test_empty_header_only_and_wrong_header_are_refused(text, message):
    with pytest.raises(ScheduleError, match=message):
        parse_schedule(text)


@pytest.mark.parametrize("need_by", ["2027-02-30", "20270920", "2027/09/20", "27-09-20", "2027-9-20",
                                     "2027-09-20T00:00", " 2027-09-20", "=TODAY()", ""])
def test_bad_date_names_its_row(need_by):
    with pytest.raises(ScheduleError) as caught:
        parse_schedule(csv_text(DEMO_ROW, f"Second,{need_by},t1"))
    assert caught.value.errors == ["schedule row 3: need_by must be a date written YYYY-MM-DD"]
    assert str(caught.value) == "schedule row 3: need_by must be a date written YYYY-MM-DD"


def test_every_bad_row_is_reported_once_as_structured_text():
    text = csv_text("A,2027-01-01,t1", "B,soon,t1", "C,2027-01-01", ",2027-01-01,t1", "x" * 201 + ",2027-01-01,t1",
                    "E,2027-01-01, t1", "F,2027-01-01,", '"two\nlines",2027-01-01,t1')
    with pytest.raises(ScheduleError) as caught:
        parse_schedule(text)
    assert caught.value.errors == [
        "schedule row 3: need_by must be a date written YYYY-MM-DD",
        "schedule row 4: needs exactly 3 cells: activity, need_by, item",
        "schedule row 5: activity must be 1 to 200 characters",
        "schedule row 6: activity must be 1 to 200 characters",
        "schedule row 7: item must not start or end with a space",
        "schedule row 8: item must be 1 to 200 characters on one line",
        "schedule row 9: activity must be one line of text",
    ]
    assert isinstance(caught.value, paths.InputError)  # every route reports it like any input error


def test_many_bad_rows_keep_every_error_but_shorten_the_message():
    with pytest.raises(ScheduleError) as caught:
        parse_schedule(csv_text(*[f"A,bad,t{n}" for n in range(30)]))
    assert len(caught.value.errors) == 30
    assert str(caught.value).endswith("; and 10 more rows with problems")


@pytest.mark.parametrize("activity", ['"=HYPERLINK(""http://evil.example"",""click"")"', "+1+1", "-2+3", "@SUM(A1:A9)",
                                      "=cmd|' /C calc'!A0", "<script>alert(1)</script>"])
def test_formula_like_cells_are_stored_raw(activity):
    [row] = parse_schedule(csv_text(f"{activity},2027-09-20,t1"))
    expected = activity[1:-1].replace('""', '"') if activity.startswith('"') else activity
    assert row["activity"] == expected  # unchanged: not evaluated, not prefixed, not escaped here


def test_duplicate_items_are_kept_as_separate_rows():
    rows = parse_schedule(csv_text("Energise,2027-09-20,t1", "Commission,2027-08-01,t1", "Energise,2027-09-20,t1"))
    assert [r["need_by"] for r in rows] == ["2027-09-20", "2027-08-01", "2027-09-20"]


def test_row_and_size_limits():
    assert len(parse_schedule(csv_text(*[f"A{n},2027-01-01,t1" for n in range(500)]))) == 500
    with pytest.raises(ScheduleError, match="more than 500 rows"):
        parse_schedule(csv_text(*[f"A{n},2027-01-01,t1" for n in range(501)]))
    with pytest.raises(ScheduleError, match="larger than 1000000 bytes"):
        parse_schedule(csv_text("x" * 1_000_000 + ",2027-01-01,t1"))


def test_unreadable_csv_is_refused():
    with pytest.raises(ScheduleError, match="could not be read as CSV"):
        parse_schedule(csv_text('"Energise"x,2027-01-01,t1'))
    with pytest.raises(ScheduleError, match="row 2: could not be read as CSV"):
        parse_schedule(HEADER + '\n"never closed,2027-01-01,t1')


@pytest.mark.parametrize("value", ["../x.csv", "sub/../../x.csv", "..\\x.csv", "C:/x.csv", "C:x.csv", "/x.csv",
                                   "\\x.csv", r"\\server\share\x.csv", "//server/share/x.csv", "x.txt", "x.csv.exe",
                                   "", " ", "x.csv:stream", 7, None])
def test_manifest_schedule_must_be_a_relative_csv_path(value):
    config = {"spec": {"doc": "spec.pdf"}, "schedule": value}
    with pytest.raises(paths.InputError, match="schedule"):
        manifest.validate_manifest(config)


@pytest.mark.parametrize("value", ["ours_schedule.csv", "plans/ours schedule (rev 2).CSV", "./x.csv"])
def test_manifest_schedule_accepts_relative_csv_paths(value):
    manifest.validate_manifest({"spec": {"doc": "spec.pdf"}, "schedule": value})


def test_manifest_files_adds_the_schedule_to_the_documents():
    config = {"spec": {"doc": "spec.pdf"}, "schedule": "ab12cd34_plan.csv"}
    assert manifest.manifest_docs(config) == ["spec.pdf"]  # documents stay PDFs only (api upload check)
    assert manifest.manifest_files(config) == ["spec.pdf", "ab12cd34_plan.csv"]
    assert manifest.manifest_files({"spec": {"doc": "spec.pdf"}}) == ["spec.pdf"]


# --- run_project ------------------------------------------------------------------------------------------------

def with_schedule(tmp_path: Path, text: str | bytes, *, name: str = "ours_schedule.csv", typed: bool = False,
                  **dates: object) -> Path:
    """tiny_project with a schedule CSV beside it; its dates entry loses the typed date unless asked."""
    path = tiny_project(tmp_path)
    config = json.loads(path.read_text(encoding="utf-8"))
    if not typed:
        del config["dates"][0]["required_on_site"]
    config["dates"][0].update(dates)
    config["schedule"] = name
    target = tmp_path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        target.write_bytes(text)
    else:
        target.write_text(text, encoding="utf-8", newline="")
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def date_inputs(out: Path) -> list[str]:
    records = [json.loads(line) for line in (out / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return [r["input_sha256"] for r in records if r.get("kind") == "tool" and r["tool"] == "date_consequence"]


def no_documents(monkeypatch):
    def extract(*args):
        pytest.fail("a schedule problem must stop the run before any document is read")
    monkeypatch.setattr(service, "extract", extract)


def test_schedule_sets_the_date_and_feeds_the_same_inputs_as_a_typed_date(tmp_path, fake_models):
    typed = service.run_project(tiny_project(tmp_path), tmp_path / "typed")
    assert typed["error"] is None and not (tmp_path / "typed" / "schedule.json").exists()
    manifest_path = with_schedule(tmp_path, csv_text("Energise,2027-04-30,source", "Set on pad,2027-03-15,source"))
    scheduled = service.run_project(manifest_path, tmp_path / "scheduled")
    assert scheduled["error"] is None
    # The earliest need_by becomes required_on_site; date_consequence sees exactly what a typed date gives it.
    assert date_inputs(tmp_path / "scheduled") == date_inputs(tmp_path / "typed") != []
    names = [Path(p).name for p in scheduled["paths"]]
    assert names.index("schedule.json") < names.index("extract.json") < names.index("dates.json")
    saved = json.loads((tmp_path / "scheduled" / "schedule.json").read_text(encoding="utf-8"))
    assert saved == {"rows": [{"activity": "Energise", "item": "source", "need_by": "2027-04-30", "row": 2},
                              {"activity": "Set on pad", "item": "source", "need_by": "2027-03-15", "row": 3}]}
    assert not any(step.get("step") == "schedule" for step in scheduled["steps"])
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["dates"][0].get("required_on_site") is None


def test_leveling_reads_the_schedule_date(tmp_path, fake_models, monkeypatch):
    seen = []
    level_bids = service.level_bids

    def capture(*args, **kwargs):
        seen.append(kwargs.get("required_on_site"))
        return level_bids(*args, **kwargs)

    monkeypatch.setattr(service, "level_bids", capture)
    summary = service.run_project(with_schedule(tmp_path, csv_text("Energise,2027-05-02,source")), tmp_path / "out")
    assert summary["error"] is None and [str(day) for day in seen] == ["2027-05-02"]


def test_formula_activity_reaches_schedule_json_raw(tmp_path, fake_models):
    activity = '=HYPERLINK("http://evil.example","x")'
    text = csv_text('"=HYPERLINK(""http://evil.example"",""x"")",2027-03-15,source', "@SUM(A1),2027-03-16,source")
    summary = service.run_project(with_schedule(tmp_path, text), tmp_path / "out")
    assert summary["error"] is None
    rows = json.loads((tmp_path / "out" / "schedule.json").read_text(encoding="utf-8"))["rows"]
    assert [r["activity"] for r in rows] == [activity, "@SUM(A1)"]


def test_same_typed_date_is_accepted(tmp_path, fake_models):
    summary = service.run_project(with_schedule(tmp_path, csv_text("Energise,2027-03-15,source"), typed=True),
                                  tmp_path / "out")
    assert summary["error"] is None


def test_a_different_typed_date_is_a_conflict_never_a_choice(tmp_path, monkeypatch):
    no_documents(monkeypatch)
    summary = service.run_project(with_schedule(tmp_path, csv_text("Energise,2027-04-01,source"), typed=True),
                                  tmp_path / "out")
    assert summary["error"] == ("dates item 'source' types required_on_site 2027-03-15, but the schedule needs it "
                                "by 2027-04-01; keep one of the two")
    assert not (tmp_path / "out" / "schedule.json").exists()


def test_no_typed_date_and_no_schedule_row_is_an_error(tmp_path, monkeypatch):
    no_documents(monkeypatch)
    summary = service.run_project(with_schedule(tmp_path, csv_text("Energise,2027-04-01,other")), tmp_path / "out")
    assert summary["error"] == "dates item 'source' has no required_on_site and no schedule row"


def test_unknown_item_rows_become_a_step_note(tmp_path, fake_models):
    text = csv_text("Energise,2027-03-15,source", "Stray,2027-01-01,t9", "Other,2027-01-02,T1")
    summary = service.run_project(with_schedule(tmp_path, text), tmp_path / "out")
    assert summary["error"] is None
    assert {"step": "schedule", "tool": "run_project",
            "skipped": "schedule rows 3, 4 name an item with no dates entry; they set no date"} in summary["steps"]


def test_bad_rows_stop_the_run_with_the_row_errors(tmp_path, monkeypatch):
    no_documents(monkeypatch)
    summary = service.run_project(with_schedule(tmp_path, csv_text("Energise,2027-13-01,source")), tmp_path / "out")
    assert summary["error"] == "schedule row 2: need_by must be a date written YYYY-MM-DD"
    assert json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))["error"] == summary["error"]


@pytest.mark.parametrize("body,error", [
    (b"\xef\xbb\xbfactivity,need_by,item\r\nEnergise,2027-03-15,source\r\n", None),
    ("activity,need_by,item\nÉnergie,2027-03-15,source\n".encode("cp1252"), "schedule must be UTF-8 text"),
    (b"", "schedule is empty; its first line must be activity,need_by,item"),
    (b"activity,need_by,item\r\n", "schedule has no rows under its header"),
])
def test_file_encoding_and_empty_files(tmp_path, fake_models, body, error):
    summary = service.run_project(with_schedule(tmp_path, body), tmp_path / "out")
    assert summary["error"] == error


def test_huge_schedule_is_refused_before_it_is_read(tmp_path, monkeypatch):
    no_documents(monkeypatch)
    big = csv_text("Energise,2027-03-15,source") + "#" * paths.MAX_SIDE_FILE
    summary = service.run_project(with_schedule(tmp_path, big), tmp_path / "out")
    assert summary["error"] == f"file is larger than {paths.MAX_SIDE_FILE} bytes"


@pytest.mark.parametrize("name", ["sub/ours_schedule.csv"])
def test_a_schedule_in_a_subfolder_of_the_manifest_is_read(tmp_path, fake_models, name):
    summary = service.run_project(with_schedule(tmp_path, csv_text("E,2027-03-15,source"), name=name),
                                  tmp_path / "out")
    assert summary["error"] is None


def test_a_link_out_of_the_manifest_folder_is_refused(tmp_path, monkeypatch):
    no_documents(monkeypatch)
    outside = tmp_path.parent / f"{tmp_path.name}_outside"
    outside.mkdir()
    (outside / "ours_schedule.csv").write_text(csv_text("E,2027-03-15,source"), encoding="utf-8")
    try:
        manifest_path = with_schedule(tmp_path, "", name="placeholder.csv")
        config = json.loads(manifest_path.read_text(encoding="utf-8"))
        config["schedule"] = "linked/ours_schedule.csv"
        manifest_path.write_text(json.dumps(config), encoding="utf-8")
        link_dir(tmp_path / "linked", outside)
        assert (tmp_path / "linked" / "ours_schedule.csv").is_file()  # the link really reaches the file
        summary = service.run_project(manifest_path, tmp_path / "out")
        assert summary["error"] == "file outside allowed folders"
    finally:
        if (tmp_path / "linked").exists():
            os.rmdir(tmp_path / "linked") if os.name == "nt" else (tmp_path / "linked").unlink()
        (outside / "ours_schedule.csv").unlink()
        outside.rmdir()


def test_a_folder_swapped_for_a_link_after_the_check_is_refused(tmp_path, monkeypatch):
    """The gap between resolve_file and open: a folder replaced by a link to an outside copy is not read."""
    no_documents(monkeypatch)
    outside = tmp_path.parent / f"{tmp_path.name}_swap"
    outside.mkdir()
    (outside / "ours_schedule.csv").write_text(csv_text("E,2027-03-15,source"), encoding="utf-8")
    manifest_path = with_schedule(tmp_path, csv_text("E,2027-03-15,source"), name="sub/ours_schedule.csv")
    resolve_file = service.resolve_file

    def swap_after_check(*args, **kwargs):
        checked = resolve_file(*args, **kwargs)
        (tmp_path / "sub").rename(tmp_path / "sub_checked")
        link_dir(tmp_path / "sub", outside)
        return checked

    monkeypatch.setattr(service, "resolve_file", swap_after_check)
    try:
        summary = service.run_project(manifest_path, tmp_path / "out")
        assert summary["error"] == "schedule file changed while it was being opened; run again"
        assert not (tmp_path / "out" / "schedule.json").exists()
    finally:
        if (tmp_path / "sub").exists():
            os.rmdir(tmp_path / "sub") if os.name == "nt" else (tmp_path / "sub").unlink()
        (outside / "ours_schedule.csv").unlink()
        outside.rmdir()


def test_an_open_file_that_is_not_the_checked_file_is_refused(tmp_path, monkeypatch):
    """Swapped and swapped back: the path looks clean again, but the open handle is another file."""
    no_documents(monkeypatch)
    other = tmp_path / "other.csv"
    other.write_text("x", encoding="utf-8")
    monkeypatch.setattr(service.os, "fstat", lambda fd: os.stat(other))
    summary = service.run_project(with_schedule(tmp_path, csv_text("E,2027-03-15,source")), tmp_path / "out")
    assert summary["error"] == "schedule file changed while it was being opened; run again"


def test_a_schedule_outside_the_manifest_folder_is_refused_even_inside_allowed_folders(tmp_path, monkeypatch):
    """INTERLOCK_ALLOWED_DIRS is tmp_path; the manifest sits one level down, and its schedule may not climb."""
    no_documents(monkeypatch)
    (tmp_path / "ours_schedule.csv").write_text(csv_text("E,2027-03-15,source"), encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    config = json.loads(tiny_project(project).read_text(encoding="utf-8"))
    config["schedule"] = "../ours_schedule.csv"
    (project / "ours_project.json").write_text(json.dumps(config), encoding="utf-8")
    summary = service.run_project(project / "ours_project.json", tmp_path / "out")
    assert "schedule" in summary["error"] and "relative path" in summary["error"]


def test_a_run_without_a_schedule_writes_no_schedule_file(tmp_path, fake_models):
    summary = service.run_project(tiny_project(tmp_path), tmp_path / "out")
    assert summary["error"] is None
    assert "schedule.json" not in {Path(p).name for p in summary["paths"]}
    assert not any(step.get("step") == "schedule" for step in summary["steps"])


def test_service_validate_manifest_accepts_a_schedule():
    service.validate_manifest({"spec": {"doc": "spec.pdf"}, "schedule": "ab12cd34_plan.csv"})
    with pytest.raises(service.InputError, match="schedule"):
        service.validate_manifest({"spec": {"doc": "spec.pdf"}, "schedule": "../plan.csv"})
