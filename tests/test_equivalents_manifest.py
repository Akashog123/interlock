"""The manifest's equivalents key (K1 §3.8): shape, local manifests only, the library resolved within the
manifest's folder, and run_project's step arguments. No model is called: find_equivalents is replaced."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from test_api import client, no_thread, own_manifest, uploaded  # noqa: F401  (fixture and helpers)
from test_service import tmp_path  # noqa: F401  (scratch folders under .cache)

from interlock import manifest, service
from interlock.paths import InputError
from interlock.schema import EquivalentsResult, RunInfo

DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo"
BASE = {"spec": {"doc": "spec.pdf"},
        "packages": [{"name": "t1", "type": "transformer", "spec_section": "transformer", "submittal": "t1.pdf"},
                     {"name": "msb1", "type": "switchboard", "spec_section": "switchboard"}]}


def with_equivalents(value: object) -> dict:
    return BASE | {"equivalents": value}


def test_the_demo_manifest_names_the_sample_library():
    config = json.loads((DEMO / "project.json").read_text(encoding="utf-8"))
    manifest.validate_manifest(config)  # a local manifest may run discovery
    assert config["equivalents"] == {"package": "t1", "library": "library"}


@pytest.mark.parametrize(("value", "error"), [
    ("library", "manifest 'equivalents' must be an object"),
    ({"package": "t1"}, "equivalents has no 'library'"),
    ({"library": "library"}, "equivalents has no 'package'"),
    ({"package": "t1", "library": "library", "connected": []}, "equivalents has unknown field 'connected'"),
    ({"package": "t9", "library": "library"}, "equivalents names unknown package 't9'"),
    ({"package": "t1", "library": 7}, "equivalents 'library' must be text"),
])
def test_equivalents_shape(value, error):
    with pytest.raises(InputError) as raised:
        manifest.validate_manifest(with_equivalents(value))
    assert str(raised.value) == error


@pytest.mark.parametrize("library", ["", " ", ".", "..", "../library", "a/../../b", "/library", r"\library",
                                     "C:/library", "C:library", r"\\host\share\library", "//host/share",
                                     r"\\?\C:\library", "./."])
def test_library_must_be_a_relative_folder_under_the_manifest(library):
    with pytest.raises(InputError, match="relative folder inside the manifest's folder"):
        manifest.validate_manifest(with_equivalents({"package": "t1", "library": library}))


@pytest.mark.parametrize("library", ["library", "a/b", r"a\b", "./library"])
def test_relative_library_folders_are_accepted(library):
    manifest.validate_manifest(with_equivalents({"package": "t1", "library": library}))


def test_an_uploaded_manifest_cannot_run_discovery():
    with pytest.raises(InputError) as raised:
        service.validate_manifest(with_equivalents({"package": "t1", "library": "library"}))
    assert str(raised.value) == "discovery needs a local manifest"


def test_the_upload_run_refuses_equivalents_before_any_work(client, monkeypatch, tmp_path):  # noqa: F811
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    bad = own_manifest(spec, t1) | {"equivalents": {"package": "t1", "library": "library"}}
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": bad})
    assert got.status_code == 400 and got.json()["error"] == "discovery needs a local manifest"
    assert started == [] and not (tmp_path / "data/uploads/site-a/project_r1.json").exists()


def test_library_resolves_strictly_within_the_manifest_folder(tmp_path):  # noqa: F811
    project = tmp_path / "project"
    (project / "library").mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    assert service._library_within("library", project) == (project / "library").resolve()
    with pytest.raises(InputError, match="folder not found"):
        service._library_within("missing", project)
    link = project / "escape"
    try:
        if os.name == "nt":  # a junction needs no symlink privilege
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(tmp_path / "elsewhere")],
                           check=True, capture_output=True)
        else:
            link.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    except (OSError, subprocess.CalledProcessError):  # no link privilege on this machine
        pytest.skip("cannot create a directory link here")
    with pytest.raises(InputError, match="folder outside allowed folders"):
        service._library_within("escape", project)


def project_for(root: Path, config: dict) -> service._Project:
    project = service._Project(service._empty_summary())
    project.dest = root / "out"
    project.dest.mkdir(parents=True)
    project.manifest = root / "project" / "project.json"
    project.config = config
    project.requirements = {"t1": ["requirement"], "msb1": []}  # type: ignore[dict-item]
    project.definitions = {"t1": {"type": "transformer"}, "msb1": {"type": "switchboard"}}
    return project


def test_the_step_passes_the_incumbent_documents_and_the_resolved_library(tmp_path, monkeypatch):  # noqa: F811
    (tmp_path / "project" / "library").mkdir(parents=True)
    config = BASE | {"changes": [{"old": "spec.pdf", "new": "spec_rev1.pdf"},
                                 {"old": "t1.pdf", "new": "t1_rev1.pdf", "package": "t1"},
                                 {"old": "m.pdf", "new": "m_rev1.pdf", "package": "msb1"}],
                     "series_forbidden": True, "equivalents": {"package": "t1", "library": "library"}}
    project = project_for(tmp_path, config)
    calls = []

    def fake(*args, **kwargs):
        calls.append((args, kwargs))
        return EquivalentsResult(package="t1", package_type="transformer", library="library",
                                 verdict="no_verified_equivalent", run=RunInfo(tool="find_equivalents"))

    monkeypatch.setattr(service, "find_equivalents", fake)
    project.equivalents()
    [(args, kwargs)] = calls
    assert args == (["requirement"], str((tmp_path / "project" / "library").resolve()), "t1", "transformer")
    assert kwargs["exclude_docs"] == ["spec.pdf", "t1.pdf", "spec_rev1.pdf", "t1_rev1.pdf"]
    assert kwargs["series_forbidden"] is True and kwargs["connected"] == [] and kwargs["links"] == []
    assert project.summary["paths"] == [str(project.dest / "equivalents.json")]


def test_the_step_is_skipped_with_a_reason(tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "find_equivalents", lambda *a, **k: pytest.fail("must not run"))
    project = project_for(tmp_path, BASE | {"equivalents": {"package": "t1", "library": "missing"}})
    project.equivalents()
    assert project.summary["steps"] == [{"step": "equivalents", "tool": "find_equivalents", "skipped": "folder not found"}]
    project = project_for(tmp_path / "b", BASE | {"equivalents": {"package": "msb1", "library": "library"}})
    project.equivalents()
    assert project.summary["steps"][-1]["skipped"] == "no requirements for package msb1"
    project = project_for(tmp_path / "c", BASE)
    project.equivalents()  # no key: nothing is read or written
    assert project.summary["steps"] == [] and project.summary["paths"] == []
