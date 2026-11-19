"""The review UI's HTTP API: runs, page images with highlights, reviews, and its safety limits."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from test_service import tmp_path as scratch_path

from interlock import api

DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo"
tmp_path = scratch_path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "_jobs", {})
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
    return TestClient(api.create_app(), base_url="http://localhost:8770")


def test_detail_preserves_draft_confidence_and_cost_known(client, tmp_path):
    folder = tmp_path / "runs/demo"
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    summary["cost_known"] = False
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    change = {"study_update_request": "OURS server draft", "changes": [{"confidence": .9}],
              "run": {"cost_usd": 0, "cost_known": False}}
    (folder / "changes_0.json").write_text(json.dumps(change), encoding="utf-8")
    response = client.get("/api/runs/demo")
    assert response.status_code == 200
    result = response.json()
    assert result["summary"]["cost_known"] is False
    assert result["steps"]["changes_0"] == change


@pytest.mark.parametrize("endpoint", ["/api/runs/demo/reviews", "/api/runs"])
@pytest.mark.parametrize("content_type", ["text/plain", "application/json"])
def test_cross_site_posts_are_refused_before_work(client, monkeypatch, tmp_path, endpoint, content_type):
    def unexpected(*args, **kwargs):
        pytest.fail("A refused request must not start work")

    monkeypatch.setattr(api.threading, "Thread", unexpected)
    body = {"key": "x", "decision": "accept", "reviewer": "Chief Engineer",
            "name": "cross-site", "manifest": "examples/demo/project.json"}
    response = client.post(endpoint, content=json.dumps(body),
                           headers={"Origin": "https://evil.example", "Content-Type": content_type})
    assert response.status_code == 403
    assert not (tmp_path / "runs/demo/reviews.jsonl").exists()
    assert not (tmp_path / "runs/cross-site").exists()


@pytest.mark.parametrize("content_type", [None, "text/plain", "application/jsonp", "application/json-extra"])
def test_post_requires_json_content_type(client, tmp_path, content_type):
    headers = {"Content-Type": content_type} if content_type else {}
    response = client.post("/api/runs/demo/reviews", content='{"key":"x","decision":"accept"}', headers=headers)
    assert response.status_code == 415
    assert not (tmp_path / "runs/demo/reviews.jsonl").exists()


@pytest.mark.parametrize("host", ["attacker.example:8770", "localhost.attacker.example", "localhost@attacker.example",
                                  "attacker.example@localhost", "localhost/path", "0.0.0.0:8770", "[::1", ""])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_unlisted_or_malformed_host_is_refused(client, host, method):
    assert client.request(method, "/api/runs", headers={"Host": host}).status_code == 403


@pytest.mark.parametrize("origin", ["null", "", "localhost", "http://localhost.attacker.example",
                                    "http://attacker.example@localhost", "http://localhost/path", "http://[::1"])
def test_unlisted_or_malformed_origin_is_refused(client, origin):
    assert client.post("/api/runs/demo/reviews", json={"key": "x", "decision": "accept"},
                       headers={"Origin": origin}).status_code == 403


@pytest.mark.parametrize("host", ["localhost", "LOCALHOST:8770", "127.0.0.1:12345", "[::1]:8770"])
def test_local_get_and_same_origin_json_post_work(client, host):
    assert client.get("/api/runs", headers={"Host": host}).status_code == 200
    assert client.post("/api/runs/demo/reviews", content='{"key":"x","decision":"accept"}',
                       headers={"Host": host, "Origin": f"http://{host}",
                                "Content-Type": "application/json; charset=utf-8"}).status_code == 201


def test_same_origin_json_run_starts(client, monkeypatch):
    started = []
    monkeypatch.setattr(api.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: started.append(1)})())
    assert client.post("/api/runs", json={"name": "same-origin", "manifest": "examples/demo/project.json"},
                       headers={"Origin": "http://localhost:8770"}).status_code == 202
    assert started == [1]


@pytest.mark.parametrize("host", ["192.0.2.1", "ours-host.example", "::1"])
def test_configured_bind_host_is_allowed(host):
    authority = f"[{host}]" if ":" in host else host
    with TestClient(api.create_app(host), base_url=f"http://{authority}:9000") as bound:
        assert bound.get("/api/runs").status_code == 200
        # A missing run reaches the handler after the configured Origin is accepted.
        assert bound.post("/api/runs/ours-missing/reviews", json={"key": "x", "decision": "accept"},
                          headers={"Origin": f"http://{authority}:9000"}).status_code == 404


def test_wildcard_bind_keeps_only_local_authorities():
    with TestClient(api.create_app("0.0.0.0"), base_url="http://127.0.0.1:8770") as docker:
        assert docker.get("/api/runs").status_code == 200
        assert docker.get("/api/runs", headers={"Host": "attacker.example:8770"}).status_code == 403
        assert docker.get("/api/runs", headers={"Host": "0.0.0.0:8770"}).status_code == 403


@pytest.mark.parametrize("header,values,status", [("Host", ["localhost", "attacker.example"], 403),
                                                 ("Origin", ["http://localhost", "https://evil.example"], 403),
                                                 ("Content-Type", ["application/json", "text/plain"], 415)])
def test_duplicate_security_headers_are_refused(client, header, values, status):
    assert client.post("/api/runs/demo/reviews", json={"key": "x", "decision": "accept"},
                       headers=[(header, value) for value in values]).status_code == status


def test_config_never_returns_the_key(client, monkeypatch):
    monkeypatch.setenv("INTERLOCK_API_KEY", "sk-secret-value")
    body = client.get("/api/config").text
    assert "sk-secret-value" not in body and '"key_set":true' in body.replace(" ", "")


def test_runs_and_run_detail(client):
    runs = client.get("/api/runs").json()
    assert runs[0]["id"] == "demo" and runs[0]["project"] == "ours_spec"
    detail = client.get("/api/runs/demo").json()
    assert set(detail) == {"id", "summary", "steps", "reviews", "revisions"} and "extract" in detail["steps"]


@pytest.mark.parametrize("doc", [r"examples\demo\ours_spec.pdf", "examples/demo/ours_spec.pdf", "ours_spec"])
def test_saved_document_project_name(client, tmp_path, doc):
    path = tmp_path / "runs" / "demo" / "extract.json"
    path.write_text(json.dumps({"doc": doc}), encoding="utf-8")
    assert client.get("/api/runs").json()[0]["project"] == "ours_spec"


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
