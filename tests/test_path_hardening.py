"""K1 R9: UNC, device and drive-relative paths are refused on their spelling, before anything touches them.

On Windows, resolve() or stat() on \\\\host\\share opens an SMB connection, which can send the account's NTLM
hash to that host before any containment check runs. Every bad form below carries the word "sentinel"; a
guard fails the test if Path.resolve, os.stat, os.lstat or an os.path probe is called on any path holding it.
"""
from __future__ import annotations

import builtins
import io
import os
import re
from pathlib import Path

import pytest
from starlette.responses import JSONResponse
from starlette.testclient import TestClient

from interlock import api, discovery, docs, paths, service

BAD = [
    r"\\host\share\sentinel.pdf",
    "//host/share/sentinel.pdf",
    r"\\?\C:\sentinel.pdf",
    r"\\.\C:\sentinel.pdf",
    "C:sentinel.pdf",
    "c:sentinel.pdf",
    r"C:..\sentinel.pdf",
    r"\\localhost\c$\sentinel.pdf",
    r"\/host/share\sentinel.pdf",
    r"/\host\share/sentinel.pdf",
    r"//host\share\sentinel.pdf",
    r"\\?\UNC\host\share\sentinel.pdf",
    "//?/C:/sentinel.pdf",
    r"\??\UNC\host\share\sentinel.pdf",
    r"\\sentinel-host",
]
DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo"
OUTSIDE_DOC = "document outside allowed folders"
OUTSIDE_FILE = "file outside allowed folders"
OUTSIDE_OUT = "output folder must be inside the runs folder (INTERLOCK_RUNS) or INTERLOCK_ALLOWED_DIRS"


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    tmp_path = tmp_path.resolve()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("INTERLOCK_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setattr(docs, "DATA", tmp_path / "data")
    (tmp_path / "runs").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "ok.pdf").write_bytes(b"%PDF-1.4\n")
    (tmp_path / "plan.csv").write_text("activity,need_by,item\n", encoding="utf-8")
    return tmp_path


def guard(monkeypatch):
    """Fail on any filesystem probe of a refused path; everything else passes through unchanged."""
    def wrap(original):
        def probe(*args, **kwargs):
            path = args[0] if args else None
            if isinstance(path, (str, bytes, os.PathLike)) and "sentinel" in os.fsdecode(path):
                pytest.fail(f"filesystem touched a refused path: {path!r}")
            return original(*args, **kwargs)
        return probe

    for owner, name in [(Path, "resolve"), (os, "stat"), (os, "lstat"), (os.path, "realpath"),
                        (os.path, "exists"), (os.path, "isdir"), (os.path, "isfile"), (os, "listdir"),
                        (os, "scandir"), (builtins, "open"), (io, "open")]:
        monkeypatch.setattr(owner, name, wrap(getattr(owner, name)))


def side_dir(path):
    return paths.resolve_dir(path)


def side_file(path):
    return paths.resolve_file(path, (".csv", ".pdf"))


def side_file_within(path):
    return paths.resolve_file(path, (".csv", ".pdf"), within=Path.cwd())


RAISING = [
    (paths.resolve_doc, OUTSIDE_DOC),
    (paths.resolve_out_dir, OUTSIDE_OUT),
    (side_dir, OUTSIDE_FILE),
    (side_file, OUTSIDE_FILE),
    (side_file_within, OUTSIDE_FILE),
    (discovery.resolve_dir, OUTSIDE_FILE),
]


@pytest.mark.parametrize("bad", BAD)
def test_helper_refuses_every_bad_form(bad):
    assert paths.refused(bad)


@pytest.mark.parametrize("good", ["ok.pdf", r"sub\ok.pdf", "sub/ok.pdf", "./ok.pdf", "/x/ok.pdf", r"\x\ok.pdf",
                                  "doc-id", "a//b.pdf"])
def test_helper_allows_ordinary_paths(good):
    assert not paths.refused(good)


@pytest.mark.parametrize("drive", [r"C:\x\ok.pdf", "C:/x/ok.pdf"])
def test_helper_allows_a_full_drive_path_only_on_windows(drive):
    assert paths.refused(drive) is (os.name != "nt")


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize("call,message", RAISING, ids=lambda v: getattr(v, "__name__", "msg"))
def test_resolvers_refuse_lexically(monkeypatch, call, message, bad):
    guard(monkeypatch)
    with pytest.raises(paths.InputError, match=f"^{re.escape(message)}$"):
        call(bad)


@pytest.mark.parametrize("bad", BAD)
def test_list_documents_refuses_lexically(monkeypatch, bad):
    guard(monkeypatch)
    assert service.list_documents(bad)["error"] == "folder outside allowed folders"


@pytest.mark.parametrize("bad", BAD)
def test_run_project_manifest_and_out_dir_refuse_lexically(monkeypatch, folders, bad):
    guard(monkeypatch)
    manifest = bad.replace(".pdf", ".json")
    summary = service.run_project(manifest, folders / "runs" / "r1", require_allowed_manifest=True)
    assert summary["error"] == "manifest outside allowed folders"
    summary = service.run_project(folders / "project.json", bad, require_allowed_manifest=True)
    assert summary["error"] == OUTSIDE_OUT


@pytest.mark.parametrize("bad", BAD)
def test_saved_run_and_gold_refuse_lexically(monkeypatch, folders, bad):
    guard(monkeypatch)
    assert service._resolve_saved_run(bad) is None
    summary = service._empty_summary()
    service._scorecard(folders / "runs", folders / "project.json", {"gold": bad}, summary)
    assert summary["steps"][-1]["skipped"] == "labelled folder outside allowed folders"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api, "_jobs", {})
    monkeypatch.setattr(api, "_launch", lambda name, folder, manifest_path, manifest=None:
                        JSONResponse({"manifest": str(manifest_path)}, status_code=202))
    return TestClient(api.create_app(), base_url="http://localhost:8770")


@pytest.mark.parametrize("bad", BAD)
def test_start_run_manifest_refuses_lexically(client, monkeypatch, bad):
    guard(monkeypatch)
    response = client.post("/api/runs", json={"name": "r1", "manifest": bad.replace(".pdf", ".json")})
    assert response.status_code == 400
    assert response.json() == {"error": OUTSIDE_DOC}


# --- The same entry points still accept ordinary relative and absolute in-folder paths -----------------------

def test_in_folder_paths_still_resolve(monkeypatch, folders):
    guard(monkeypatch)
    pdf = str(folders / "ok.pdf")
    assert paths.resolve_doc("ok.pdf") == pdf
    assert paths.resolve_doc(pdf) == pdf
    assert paths.resolve_out_dir("runs/r1") == folders / "runs" / "r1"
    assert paths.resolve_out_dir(folders / "runs" / "r1") == folders / "runs" / "r1"
    assert paths.resolve_dir("lib") == paths.resolve_dir(folders / "lib") == folders / "lib"
    assert discovery.resolve_dir("lib") == discovery.resolve_dir(str(folders / "lib")) == folders / "lib"
    assert side_file("plan.csv") == side_file(str(folders / "plan.csv")) == folders / "plan.csv"
    assert side_file_within("plan.csv") == folders / "plan.csv"
    for folder in ("lib", str(folders / "lib")):
        listing = service.list_documents(folder)
        assert listing["error"] is None and listing["folder"] == str(folders / "lib")


def test_in_folder_manifest_and_run_paths_pass_the_refusal(monkeypatch, folders):
    guard(monkeypatch)
    for out, manifest in (("r1", "missing.json"), ("r2", folders / "missing.json")):
        summary = service.run_project(manifest, folders / "runs" / out, require_allowed_manifest=True)
        assert summary["error"] == "manifest file was not found"  # reached the read, past the refusal
    (folders / "runs" / "saved").mkdir()
    (folders / "runs" / "saved" / "summary.json").write_text("{}", encoding="utf-8")
    assert service._resolve_saved_run("saved") == folders / "runs" / "saved"
    summary = service._empty_summary()
    service._scorecard(folders / "runs", folders / "project.json", {"gold": "labels"}, summary)
    assert summary["steps"][-1]["skipped"] == "labelled folder not found: labels"


def test_start_run_accepts_in_folder_manifests(client, monkeypatch, folders):
    (folders / "project.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", f"{folders}{os.pathsep}{DEMO}")  # relative = repository copy
    guard(monkeypatch)
    for manifest in (str(folders / "project.json"), "examples/demo/project.json"):
        response = client.post("/api/runs", json={"name": "r1", "manifest": manifest})
        assert response.status_code == 202, response.json()


# --- The UI route: a URL path is caller input from any web page the user visits (R9) -------------------------

@pytest.mark.parametrize("url", ["/%5C%5Csentinel%5Cs%5Cx.png", "/%2F%2Fsentinel/s/x.png", "/%5C%5C%3F%5CUNC%5Csentinel%5Cs%5Cx",
                                 "/C:sentinel.png", "/%5C%3F%3F%5CUNC%5Csentinel%5Cs"])
def test_ui_route_never_touches_a_remote_path(client, monkeypatch, tmp_path, url):
    (tmp_path / "index.html").write_text("<html>ui</html>", encoding="utf-8")
    monkeypatch.setattr(api, "DIST", tmp_path)
    guard(monkeypatch)
    response = client.get(url)
    assert response.status_code == 200 and "ui" in response.text


def test_ui_route_still_serves_its_own_files(client, monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<html>ui</html>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    monkeypatch.setattr(api, "DIST", tmp_path)
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert "ui" in client.get("/schedule").text


@pytest.mark.parametrize("bad", BAD)
def test_helper_refuses_path_objects_too(bad):
    assert paths.refused(Path(bad))
