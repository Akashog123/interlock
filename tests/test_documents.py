"""A buyer's PDFs can be checked with no manifest to write."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_service import tmp_path as scratch_path

from interlock import service

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo"
tmp_path = scratch_path


@pytest.fixture
def replay(monkeypatch, tmp_path):
    """Only the recorded demo answers; documents readable from the demo folder."""
    monkeypatch.setenv("INTERLOCK_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(DEMO))
    meta = json.loads((DEMO / "recorded_cache" / "RECORDING.json").read_text(encoding="utf-8"))
    for key, value in {"INTERLOCK_OFFLINE": "1", "INTERLOCK_OCR": "0", "INTERLOCK_CACHE": str(DEMO / "recorded_cache"),
                       "INTERLOCK_PROVIDER": meta["provider"], "INTERLOCK_MODEL": meta["model"],
                       "INTERLOCK_EFFORT": meta["effort"], "INTERLOCK_REASONING_EFFORT": ""}.items():
        monkeypatch.setenv(key, value)


def test_list_documents_names_each_pdf_with_pages_and_first_line(replay):
    listed = service.list_documents(str(DEMO))
    assert listed["error"] is None and listed["more"] == 0
    names = [d["name"] for d in listed["documents"]]
    assert names == sorted(p.name for p in DEMO.glob("*.pdf")) and len(names) == 8
    sheet = next(d for d in listed["documents"] if d["name"] == "ours_t1_submittal_rev1_substitution.pdf")
    assert sheet["pages"] == 3 and sheet["empty_pages"] == [] and sheet["title"].startswith("SAMPLE DOCUMENT")
    assert Path(sheet["path"]).is_file()


@pytest.mark.parametrize("folder", ["{tmp}/elsewhere", "{demo}/../..", "", "{demo}/missing"])
def test_list_documents_refuses_folders_it_may_not_read(replay, tmp_path, folder):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "ours_secret.pdf").write_bytes(b"%PDF-1.4")
    listed = service.list_documents(folder.format(tmp=tmp_path, demo=DEMO))
    assert listed["documents"] == [] and listed["error"] in {"folder outside allowed folders", "folder not found"}


def packages(t1: str) -> list:
    return [{"name": "t1", "type": "transformer", "submittal": str(DEMO / t1)},
            {"name": "msb1", "type": "switchboard", "submittal": str(DEMO / "ours_msb1_submittal.pdf")}]


def test_check_documents_matches_run_project_on_the_same_documents(replay, tmp_path):
    summary = service.check_documents(str(DEMO / "ours_spec.pdf"), packages("ours_t1_submittal_rev1_substitution.pdf"),
                                      [{"from_package": "t1", "to_package": "msb1"}], 1, 6, "Electrical room")
    assert summary["error"] is None
    folder = Path(summary["paths"][0]).parent
    assert folder.parent == tmp_path / "runs" and folder.name.startswith("Electrical-room-")
    manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    service.validate_manifest(manifest)
    again = service.run_project(folder / "project.json", tmp_path / "runs" / "again")
    assert again["error"] is None
    assert again["results"]["interfaces"] == summary["results"]["interfaces"]
    assert [c["counts"] for c in again["results"]["compliance"]] == [c["counts"] for c in summary["results"]["compliance"]]
    fault = next(s for s in summary["results"]["interfaces"] if s["rule"] == "fault_duty")
    assert (fault["state"], fault["result"]) == ("INVESTIGATE", 67.8)


def test_a_package_without_a_submittal_takes_its_values_from_the_spec(replay):
    summary = service.check_documents(str(DEMO / "ours_spec.pdf"),
                                      [packages("ours_t1_submittal_rev1_substitution.pdf")[0],
                                       {"name": "msb1", "type": "switchboard"}],
                                      [{"from_package": "t1", "to_package": "msb1"}], 1, 6)
    assert summary["error"] is None and summary["results"]["interfaces"]


@pytest.mark.parametrize("change, reason", [
    ({"submittal": "{tmp}/ours_elsewhere.pdf"}, "document outside allowed folders"),
    ({"name": "../t1"}, "name must be 1-40"),
    ({"type": "spaceship"}, "unknown type"),
])
def test_bad_inputs_are_a_structured_error_and_write_nothing(replay, tmp_path, change, reason):
    entry = {**packages("ours_t1_submittal_rev0.pdf")[0],
             **{k: v.format(tmp=tmp_path) for k, v in change.items()}}
    summary = service.check_documents(str(DEMO / "ours_spec.pdf"), [entry])
    assert reason in (summary["error"] or "") and summary["paths"] == []
    assert not (tmp_path / "runs").exists()
