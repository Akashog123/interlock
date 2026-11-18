"""The review UI's HTTP API: runs, page images with highlights, reviews, and its safety limits."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from interlock import api

DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo"


@pytest.fixture
def client(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    run = runs / "demo"
    run.mkdir(parents=True)
    (run / "summary.json").write_text(json.dumps({"paths": [], "cost_usd": 0.15, "seconds": 226.0, "error": None,
                                                  "counts": {"ExtractResult": 1}, "steps": []}), encoding="utf-8")
    (run / "extract.json").write_text(json.dumps({"doc": str(DEMO / "ours_spec.pdf"), "requirements": []}),
                                      encoding="utf-8")
    monkeypatch.setenv("INTERLOCK_RUNS", str(runs))
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(DEMO))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path / "data"))
    return TestClient(api.create_app())


def test_config_never_returns_the_key(client, monkeypatch):
    monkeypatch.setenv("INTERLOCK_API_KEY", "sk-secret-value")
    body = client.get("/api/config").text
    assert "sk-secret-value" not in body and '"key_set":true' in body.replace(" ", "")


def test_runs_and_run_detail(client):
    runs = client.get("/api/runs").json()
    assert runs[0]["id"] == "demo" and runs[0]["project"] == "ours_spec"
    detail = client.get("/api/runs/demo").json()
    assert set(detail) == {"id", "summary", "steps", "reviews", "revisions"} and "extract" in detail["steps"]


@pytest.mark.parametrize("name", ["..", "../demo", "a/b", "x" * 81, "demo%2F..%2F.."])
def test_run_names_cannot_escape_the_runs_folder(client, name):
    assert client.get(f"/api/runs/{name}").status_code in (400, 404)


def test_page_image_highlights_the_quote(client):
    found = client.get("/api/page", params={"doc": str(DEMO / "ours_spec.pdf"), "page": 1,
                                            "quote": "Capacity Rating: 3000 kVA"})
    assert found.status_code == 200 and found.headers["content-type"] == "image/png"
    assert found.headers["x-highlight"] == "found" and found.content[:4] == b"\x89PNG"
    missing = client.get("/api/page", params={"doc": str(DEMO / "ours_spec.pdf"), "page": 1, "quote": "not on this page at all"})
    assert missing.headers["x-highlight"] == "none"


@pytest.mark.parametrize("doc, page", [("C:/Windows/win.ini", 1), ("../../pyproject.toml", 1), (None, 99)])
def test_page_image_refuses_outside_documents_and_bad_pages(client, doc, page):
    doc = doc or str(DEMO / "ours_spec.pdf")
    assert client.get("/api/page", params={"doc": doc, "page": page}).status_code == 404


def test_reviews_are_appended_and_validated(client):
    ok = client.post("/api/runs/demo/reviews", json={"key": "submittal:R011", "decision": "accept", "reviewer": "ours"})
    assert ok.status_code == 201
    assert client.post("/api/runs/demo/reviews", json={"key": "x", "decision": "override"}).status_code == 400
    assert client.post("/api/runs/demo/reviews", json={"key": "x", "decision": "delete"}).status_code == 400
    assert [r["decision"] for r in client.get("/api/runs/demo").json()["reviews"]] == ["accept"]


def test_start_run_needs_an_allowed_manifest(client):
    assert client.post("/api/runs", json={"name": "x", "manifest": "C:/Windows/system.ini"}).status_code == 400
    assert client.post("/api/runs", json={"name": "../x", "manifest": str(DEMO / "project.json")}).status_code == 400


def test_unbuilt_ui_says_how_to_build(client, monkeypatch, tmp_path):
    monkeypatch.setattr(api, "DIST", tmp_path / "nothing")
    response = client.get("/runs/demo")
    assert response.status_code == 503 and "npm run build" in response.text


def test_report_download(client, tmp_path):
    assert client.get("/api/runs/demo/report.xlsx").status_code == 404
    (tmp_path / "runs" / "demo" / "interlock_report.xlsx").write_bytes(b"PK\x03\x04")
    got = client.get("/api/runs/demo/report.xlsx")
    assert got.status_code == 200 and "spreadsheetml" in got.headers["content-type"]


def test_repo_relative_demo_manifest_is_accepted(client, monkeypatch):
    started = []
    monkeypatch.setattr(api.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: started.append(1)})())
    got = client.post("/api/runs", json={"name": "demo-new", "manifest": "examples/demo/project.json"})
    assert got.status_code == 202 and started == [1]


def test_existing_run_name_is_refused(client, monkeypatch):
    monkeypatch.setattr(api.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: None})())
    assert client.post("/api/runs", json={"name": "demo", "manifest": "examples/demo/project.json"}).status_code == 409


def test_run_detail_shows_only_the_files_this_run_wrote(client, tmp_path):
    run = tmp_path / "runs" / "demo"
    proof = {"total": 3, "found": 3, "failures": [], "summary": "3 of 3 quotes re-found"}
    (run / "reverify.json").write_text(json.dumps({**proof, "found": 1, "summary": "1 of 3"}), encoding="utf-8")
    (run / "reverify_2.json").write_text(json.dumps(proof), encoding="utf-8")
    (run / "changes_1.json").write_text(json.dumps({"left": "by an earlier run"}), encoding="utf-8")
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    summary["paths"] = [str(run / "extract.json"), r"C:\elsewhere\runs\demo\reverify_2.json", str(run / "summary.json")]
    (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    steps = client.get("/api/runs/demo").json()["steps"]
    assert set(steps) == {"extract", "reverify"} and steps["reverify"]["found"] == 3
