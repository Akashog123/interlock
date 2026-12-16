"""The review UI's HTTP API: runs, page images with highlights, reviews, and its safety limits."""
from __future__ import annotations

import json
import os
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient
from test_service import tmp_path as scratch_path

from interlock import api


@pytest.mark.parametrize("path", ["/api/runs", "/api/runs/demo/reviews", "/api/uploads/ours/run"])
@pytest.mark.parametrize("body", [[], None, "text", 42])
def test_body_must_be_object(client, path, body):
    response = client.post(path, content=json.dumps(body), headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert response.json()["error"] == "request must be an object"


@pytest.mark.parametrize("file,content", [("summary.json", "{"), ("summary.json", "[]"),
                                           ("reviews.jsonl", "{\n"), ("reviews.jsonl", "[]\n")])
@pytest.mark.parametrize("endpoint", ["", "/open"])
def test_corrupt_saved_run_returns_json(client, tmp_path, file, content, endpoint):
    (tmp_path / "runs/demo" / file).write_text(content, encoding="utf-8")
    with TestClient(api.create_app(), base_url="http://localhost:8770", raise_server_exceptions=False) as http:
        response = http.get("/api/runs/demo" + endpoint)
    assert response.status_code == 500
    assert response.json() == {"error": "request could not finish; check the server log"}


def test_worker_exception_releases_job(client, tmp_path, monkeypatch, caplog):
    def broken(*args):
        raise RuntimeError("ours-private-worker-detail")
    class InlineThread:
        def __init__(self, target, daemon):
            self.target = target
        def start(self):
            self.target()
    monkeypatch.setattr(api.service, "run_project", broken)
    monkeypatch.setattr(api.threading, "Thread", InlineThread)
    for name in ["ours-one", "ours-two"]:
        response = api._launch(name, tmp_path / name, tmp_path / "ours_manifest.json")
        assert response.status_code == 202
        assert api._jobs[name]["state"] == "failed"
        assert "ours-private" not in api._jobs[name]["error"]
    assert any(record.exc_info for record in caplog.records)


@pytest.mark.parametrize("page", ["0", "99999", "text"])
def test_bad_page_is_400(client, page):
    response = client.get("/api/page", params={"doc": str(DEMO / "ours_spec.pdf"), "page": page})
    assert response.status_code == 400


def test_missing_page_file_is_404(client):
    response = client.get("/api/page", params={"doc": str(DEMO / "ours_missing.pdf"), "page": "1"})
    assert response.status_code == 404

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
    assert client.post("/api/runs/demo/reviews", content='{"key":"x","decision":"accept","reviewer":"ours"}',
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


@pytest.mark.parametrize("value,expected", [("1", True), ("0", False)])
def test_config_reports_private_mode(client, monkeypatch, value, expected):
    monkeypatch.setenv("INTERLOCK_PRIVATE", value)
    assert client.get("/api/config").json()["private"] is expected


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
    expected = 404 if doc else 400
    doc = doc or str(DEMO / "ours_spec.pdf")
    assert client.get("/api/page", params={"doc": doc, "page": page}).status_code == expected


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


# --- Uploads: a judge's own documents through the UI -------------------------------------------------------------

PDF = (DEMO / "ours_spec.pdf").read_bytes()
SUBMITTAL = (DEMO / "ours_t1_submittal_rev0.pdf").read_bytes()


def put_pdf(client, project, name, body=PDF, **headers):
    return client.put(f"/api/uploads/{project}/{name}", content=body,
                      headers={"Content-Type": "application/pdf", **headers})


def no_thread(monkeypatch, started):
    monkeypatch.setattr(api.threading, "Thread",
                        lambda target, daemon: type("T", (), {"start": lambda self: started.append(target)})())


def own_manifest(spec="spec.pdf", t1="t1.pdf", **extra):
    return {"project": "Ours", "spec": {"doc": spec, "first_page": 1, "last_page": 6},
            "packages": [{"name": "t1", "type": "transformer", "spec_section": "transformer", "submittal": t1}],
            **extra}


def uploaded(client, project="site-a"):
    """Upload the spec and one submittal; return the names the server stored them under."""
    return (put_pdf(client, project, "spec.pdf").json()["file"],
            put_pdf(client, project, "t1.pdf", SUBMITTAL).json()["file"])


def test_upload_stores_the_pdf_under_its_own_name_and_reports_its_pages(client, tmp_path):
    got = put_pdf(client, "site-a", "Spec rev 2 (final).pdf")
    assert got.status_code == 201
    body = got.json()
    assert body["name"] == "Spec rev 2 (final).pdf" and body["pages"] > 0
    assert body["file"].endswith("_Spec rev 2 (final).pdf") and body["file"] != body["name"]
    assert (tmp_path / "data/uploads/site-a" / body["file"]).read_bytes() == PDF
    assert not list((tmp_path / "data/uploads/site-a").glob(".*.part"))


def test_two_uploads_with_one_name_stay_two_files(client, tmp_path):
    first = put_pdf(client, "site-a", "datasheet.pdf", PDF).json()["file"]
    second = put_pdf(client, "site-a", "datasheet.pdf", SUBMITTAL).json()["file"]
    assert first != second
    folder = tmp_path / "data/uploads/site-a"
    assert (folder / first).read_bytes() == PDF and (folder / second).read_bytes() == SUBMITTAL


def test_removing_an_unused_upload_moves_it_to_the_trash(client, tmp_path):
    """CF9: "Remove file" really removes it, recoverably, outside the uploads root."""
    stored = put_pdf(client, "site-a", "datasheet.pdf").json()["file"]
    got = client.delete(f"/api/uploads/site-a/{stored}")
    assert got.status_code == 200 and got.json() == {"removed": stored}
    assert not (tmp_path / "data/uploads/site-a" / stored).exists()
    [kept] = (tmp_path / "data/trash/site-a").iterdir()
    assert kept.name.endswith("_" + stored) and kept.read_bytes() == PDF
    assert client.delete(f"/api/uploads/site-a/{stored}").status_code == 404


def test_an_upload_a_run_uses_is_not_removed(client, tmp_path):
    """A finished run still shows its evidence pages from these files, so its manifest pins them."""
    stored = put_pdf(client, "site-a", "spec.pdf").json()["file"]
    (tmp_path / "data/uploads/site-a/project_r1.json").write_text(
        json.dumps({"spec": {"doc": stored}, "packages": []}), encoding="utf-8")
    assert client.delete(f"/api/uploads/site-a/{stored}").status_code == 409
    assert (tmp_path / "data/uploads/site-a" / stored).is_file()


@pytest.mark.parametrize("project,name", [
    ("..", "x.pdf"), ("a b", "x.pdf"), (".trash", "x.pdf"), ("site-a", "..%2Fx.pdf"), ("site-a", "%2E%2E%5Cx.pdf"),
    ("site-a", "project_r1.json"), ("site-a", "..%2F..%2Fruns%2Fdemo%2Fsummary.json"),
])
def test_removal_names_cannot_escape_or_touch_other_files(client, tmp_path, project, name):
    (tmp_path / "data/uploads/site-a").mkdir(parents=True)
    (tmp_path / "data/uploads/site-a/project_r1.json").write_text("{}", encoding="utf-8")
    before = sorted(p for p in tmp_path.rglob("*") if p.is_file())
    assert client.delete(f"/api/uploads/{project}/{name}").status_code in (400, 404)
    assert sorted(p for p in tmp_path.rglob("*") if p.is_file()) == before


def test_cross_site_removal_is_refused(client, tmp_path):
    stored = put_pdf(client, "site-a", "x.pdf").json()["file"]
    got = client.delete(f"/api/uploads/site-a/{stored}", headers={"Origin": "https://evil.example"})
    assert got.status_code == 403 and (tmp_path / "data/uploads/site-a" / stored).is_file()


def test_startup_sweep_moves_only_old_folders_no_run_uses(client, tmp_path):
    import os
    root = tmp_path / "data/uploads"
    for name in ("old-unused", "old-used", "new-unused"):
        (root / name).mkdir(parents=True)
        (root / name / "a_x.pdf").write_bytes(PDF)
    (root / "old-used/project_r1.json").write_text("{}", encoding="utf-8")
    week = api.STALE_UPLOAD_DAYS * 86400
    now = 2_000_000_000.0
    for name in ("old-unused", "old-used"):
        for path in [root / name, *(root / name).iterdir()]:
            os.utime(path, (now - week - 60, now - week - 60))
    for path in [root / "new-unused", *(root / "new-unused").iterdir()]:
        os.utime(path, (now - 60, now - 60))
    assert api.sweep_uploads(now) == 1
    assert sorted(p.name for p in root.iterdir()) == ["new-unused", "old-used"]
    assert [p.name.split("_", 1)[1] for p in (tmp_path / "data/trash").iterdir()] == ["old-unused"]


@pytest.mark.parametrize("project,name", [
    ("..", "x.pdf"), ("a b", "x.pdf"), ("site-a", "..%2Fx.pdf"), ("site-a", "%2E%2E%5Cx.pdf"), ("site-a", "x.exe"),
    ("site-a", "x.pdf.exe"), ("site-a", ".hidden.pdf"), ("site-a", "a%00b.pdf"), ("site-a", "project.json"),
    ("site-a", "a" * 101 + ".pdf"),
])
def test_upload_names_cannot_escape_or_change_type(client, tmp_path, project, name):
    assert put_pdf(client, project, name).status_code in (400, 404)
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".json" and "runs" not in p.parts]


@pytest.mark.parametrize("body", [b"MZ\x90\x00not a pdf", b"", b"<html>%PDF-</html>"])
def test_upload_refuses_bytes_that_are_not_a_pdf(client, tmp_path, body):
    assert put_pdf(client, "site-a", "x.pdf", body).status_code == 400
    assert not (tmp_path / "data/uploads/site-a").exists()


def test_upload_refuses_a_pdf_header_on_broken_content(client, tmp_path):
    assert put_pdf(client, "site-a", "x.pdf", b"%PDF-1.7 truncated").json()["error"] == "the PDF could not be read"
    assert not (tmp_path / "data/uploads/site-a").exists()


def test_upload_size_page_and_text_limits(client, monkeypatch, tmp_path):
    monkeypatch.setattr(api, "MAX_UPLOAD", 1000)
    assert put_pdf(client, "site-a", "x.pdf", PDF).status_code == 413
    monkeypatch.setattr(api, "MAX_UPLOAD", 100 * 1024 * 1024)
    monkeypatch.setattr(api, "MAX_PAGES", 2)
    assert "the limit is 2" in put_pdf(client, "site-a", "x.pdf", PDF).json()["error"]
    monkeypatch.setattr(api, "MAX_PAGES", 2000)
    monkeypatch.setattr(api, "MAX_TEXT", 10)
    assert "text layer is too large" in put_pdf(client, "site-a", "x.pdf", PDF).json()["error"]
    assert not (tmp_path / "data/uploads/site-a").exists()


@pytest.mark.parametrize("content_type", [None, "application/json", "text/plain", "application/pdf-x"])
def test_upload_needs_the_pdf_content_type(client, content_type):
    headers = {"Content-Type": content_type} if content_type else {}
    assert client.put("/api/uploads/site-a/x.pdf", content=PDF, headers=headers).status_code == 415


def test_cross_site_upload_is_refused(client, tmp_path):
    assert put_pdf(client, "site-a", "x.pdf", Origin="https://evil.example").status_code == 403
    assert not (tmp_path / "data/uploads").exists()


def test_uploaded_project_run_starts_with_a_manifest_per_run(client, monkeypatch, tmp_path):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    manifest = own_manifest(spec, t1)
    got = client.post("/api/uploads/site-a/run", json={"name": "site-a-1", "manifest": manifest})
    assert got.status_code == 202 and len(started) == 1
    saved = tmp_path / "data/uploads/site-a/project_site-a-1.json"
    assert json.loads(saved.read_text(encoding="utf-8")) == manifest
    # A refused second request (same name) must not rewrite the first run's manifest.
    other = own_manifest(spec, t1, project="Replaced")
    assert client.post("/api/uploads/site-a/run", json={"name": "site-a-1", "manifest": other}).status_code == 409
    assert json.loads(saved.read_text(encoding="utf-8")) == manifest


def test_only_one_project_run_at_a_time(client, monkeypatch, tmp_path):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    assert client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": own_manifest(spec, t1)}).status_code == 202
    got = client.post("/api/uploads/site-a/run", json={"name": "r2", "manifest": own_manifest(spec, t1)})
    assert got.status_code == 409 and "in progress" in got.json()["error"]
    assert not (tmp_path / "data/uploads/site-a/project_r2.json").exists() and len(started) == 1


@pytest.mark.parametrize("doc", ["../spec.pdf", str(DEMO / "ours_spec.pdf"), "missing.pdf", "spec", 7, None,
                                 "examples/demo/ours_spec.pdf", "spec.pdf"])
def test_uploaded_project_documents_must_be_its_own_uploads(client, monkeypatch, doc):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)  # stored names differ from "spec.pdf": the bare name is not an upload
    for manifest in (own_manifest(spec, t1) | {"spec": {"doc": doc}},
                     own_manifest(spec, t1, changes=[{"old": t1, "new": doc, "package": "t1"}]),
                     own_manifest(spec, t1, bids={"package": "t1", "bids": [{"bidder": "A", "doc": doc}]}),
                     own_manifest(spec, t1, dates=[{"item": "t1", "lead_time_doc": doc}])):
        got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": manifest})
        assert got.status_code == 400 and "uploaded PDF" in got.json()["error"]
    assert started == []


def _outside_open(text: str) -> bool:
    """A path the upload check must not open: another project, a parent step, UNC, or a drive-relative name."""
    if "sentinel" in text.lower() or text.startswith(("\\\\", "//")):
        return True
    try:
        path = PureWindowsPath(text)
    except ValueError:
        return False
    return ".." in path.parts or bool(path.drive and not path.root)


def _guard_opens(monkeypatch):
    """Record opens of a path the upload must refuse, the way the integration probe does."""
    import builtins
    import io
    seen: list[str] = []
    original = builtins.open

    def probe(file, *args, **kwargs):
        raw = file
        if isinstance(raw, (str, bytes, os.PathLike)):
            text = os.fsdecode(raw)
            if _outside_open(text):
                seen.append(text)
        return original(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", probe)
    monkeypatch.setattr(io, "open", probe)
    return seen


def test_upload_refuses_gold_before_any_document_check(client, monkeypatch, tmp_path):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    seen = _guard_opens(monkeypatch)
    bad = own_manifest(spec, t1) | {
        "gold": "../../eval/gold/ours_demo",
        "dates": [{"item": "t1", "cite": {"doc": "../sentinel.pdf", "page": 1, "quote": "x"}}],
    }
    with pytest.raises(api.service.InputError, match="^labelled scoring needs a local manifest$"):
        api.service.validate_manifest(bad)
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": bad})
    assert got.status_code == 400 and got.json()["error"] == "labelled scoring needs a local manifest"
    assert started == [] and seen == []
    assert not (tmp_path / "data/uploads/site-a/project_r1.json").exists()


@pytest.mark.parametrize("field", ["cite", "review_cite"])
@pytest.mark.parametrize("kind", ["other_project", "absolute", "dotdot", "unc", "drive"])
def test_upload_refuses_a_date_cite_outside_this_project(client, monkeypatch, tmp_path, field, kind):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    other = tmp_path / "data/uploads/p2"
    other.mkdir(parents=True)
    sentinel = other / "sentinel_other_project.pdf"
    sentinel.write_bytes(PDF)
    outside = tmp_path / "sentinel_outside.pdf"
    outside.write_bytes(PDF)
    doc = {"other_project": str(sentinel), "absolute": str(outside), "dotdot": "../sentinel.pdf",
           "unc": r"\\sentinel-host\share\x.pdf", "drive": "C:x"}[kind]
    seen = _guard_opens(monkeypatch)
    manifest = own_manifest(spec, t1, dates=[{"item": "t1", field: {"doc": doc, "page": 1, "quote": "x"}}])
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": manifest})
    assert got.status_code == 400 and "not an uploaded PDF in this project" in got.json()["error"]
    assert repr(str(doc)[:120]) in got.json()["error"]
    assert started == [] and seen == []
    assert not (tmp_path / "data/uploads/site-a/project_r1.json").exists()


def test_upload_accepts_a_date_cite_of_its_own_pdf(client, monkeypatch, tmp_path):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    manifest = own_manifest(spec, t1, dates=[{
        "item": "t1", "package": "t1", "required_on_site": "2027-09-20",
        "lead_time_weeks_min": 30, "lead_time_weeks_max": 38,
        "cite": {"doc": spec, "page": 1, "quote": "30 to 38 weeks"},
        "review_cite": {"doc": t1, "page": 1, "quote": "21 days"},
    }])
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": manifest})
    assert got.status_code == 202 and len(started) == 1
    assert json.loads((tmp_path / "data/uploads/site-a/project_r1.json").read_text(encoding="utf-8")) == manifest


@pytest.mark.parametrize("key", ["lead_time_cite", "premium_cite", "valid_cite"])
def test_upload_refuses_an_offer_cite_outside_this_project(client, monkeypatch, tmp_path, key):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    seen = _guard_opens(monkeypatch)
    manifest = own_manifest(spec, t1) | {"offers": [{key: {"doc": "../sentinel.pdf", "page": 1, "quote": "x"}}]}
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": manifest})
    assert got.status_code == 400 and "not an uploaded PDF in this project" in got.json()["error"]
    assert started == [] and seen == []
    assert not (tmp_path / "data/uploads/site-a/project_r1.json").exists()


@pytest.mark.parametrize("package", [{"type": "spaceship", "name": "t1"}, {"type": "transformer", "name": "x/../../out"},
                                     {"type": "transformer", "name": ".."}])
def test_uploaded_project_manifest_shape_is_checked_before_work(client, monkeypatch, tmp_path, package):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    bad = own_manifest(spec, t1) | {"packages": [{"spec_section": "x", "submittal": t1, **package}]}
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": bad})
    assert got.status_code == 400 and ("unknown type" in got.json()["error"] or "name must be" in got.json()["error"])
    assert client.post("/api/uploads/site-a/run", json=[1]).status_code == 400
    assert client.post("/api/uploads/site-a/run", json={"name": "../x", "manifest": own_manifest(spec, t1)}).status_code == 400
    assert started == [] and not (tmp_path / "out.json").exists()


# --- Schedule CSV uploads (K1 §3.4) ----------------------------------------------------------------------------

SCHEDULE = b"\xef\xbb\xbfactivity,need_by,item\r\n\"=HYPERLINK(\"\"http://evil.example\"\")\",2027-09-20,t1\r\n" \
           b"@SUM(A1),2027-09-21,t1\r\n"


def put_csv(client, project, name, body=SCHEDULE, content_type="text/csv", **headers):
    return client.put(f"/api/uploads/{project}/{name}", content=body,
                      headers={"Content-Type": content_type, **headers})


def test_schedule_upload_is_stored_raw_and_never_loaded_as_a_document(client, tmp_path, monkeypatch):
    def no_load(*args, **kwargs):
        pytest.fail("a schedule CSV is not a document")
    monkeypatch.setattr(api.docs, "load", no_load)
    got = put_csv(client, "site-a", "Site plan (rev 2).csv", content_type="text/csv; charset=utf-8")
    assert got.status_code == 201
    body = got.json()
    assert body["name"] == "Site plan (rev 2).csv" and body["rows"] == 2 and set(body) == {"file", "name", "rows"}
    assert api.STORED_CSV.fullmatch(body["file"]) and body["file"].endswith("_Site plan (rev 2).csv")
    assert (tmp_path / "data/uploads/site-a" / body["file"]).read_bytes() == SCHEDULE  # formulas kept as typed
    assert put_csv(client, "site-a", "Site plan (rev 2).csv").json()["file"] != body["file"]  # never overwrites


def test_schedule_is_parsed_off_the_event_loop(client, monkeypatch):
    import asyncio
    on_loop: list[bool] = []
    parse = api.parse_schedule

    def spy(text):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:  # a worker thread has no running loop
            on_loop.append(False)
        return parse(text)

    monkeypatch.setattr(api, "parse_schedule", spy)
    assert put_csv(client, "site-a", "plan.csv").status_code == 201
    assert put_csv(client, "site-a", "plan.csv", b"activity,need_by,item\nA,soon,t1\n").status_code == 400
    assert on_loop == [False, False]


@pytest.mark.parametrize("name,content_type", [
    ("plan.csv", "application/pdf"), ("plan.csv", "text/plain"), ("plan.csv", "application/vnd.ms-excel"),
    ("plan.CSV", "application/pdf"), ("x.pdf", "text/csv"), ("plan.csv", None),
])
def test_content_type_must_match_the_file_kind(client, tmp_path, name, content_type):
    headers = {"Content-Type": content_type} if content_type else {}
    body = PDF if name.endswith(".pdf") else SCHEDULE
    got = client.put(f"/api/uploads/site-a/{name}", content=body, headers=headers)
    assert got.status_code == 415
    assert not (tmp_path / "data/uploads").exists()


@pytest.mark.parametrize("project,name", [
    ("..", "x.csv"), ("site-a", "..%2Fx.csv"), ("site-a", "%2E%2E%5Cx.csv"), ("site-a", ".hidden.csv"),
    ("site-a", "a%00b.csv"), ("site-a", "C:%5Cx.csv"), ("site-a", "%5C%5Cserver%5Cshare%5Cx.csv"),
    ("site-a", "a" * 97 + ".csv"), ("site-a", "x.csv.exe"),
])
def test_schedule_names_cannot_escape_or_change_type(client, tmp_path, project, name):
    content_type = "text/csv" if name.lower().endswith(".csv") else "application/pdf"
    assert put_csv(client, project, name, content_type=content_type).status_code in (400, 404)
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and "runs" not in p.parts]


@pytest.mark.parametrize("body,status,error", [
    (b"", 400, "schedule is empty; its first line must be activity,need_by,item"),
    (b"activity,need_by,item\n", 400, "schedule has no rows under its header"),
    (b"activity,need_by,item\nA,2027-02-30,t1\nB,2027-01-01\n", 400,
     ("schedule row 2: need_by must be a date written YYYY-MM-DD; schedule row 3: needs exactly 3 cells: "
      "activity, need_by, item")),
    ("activity,need_by,item\nÉnergie,2027-01-01,t1\n".encode("cp1252"), 400, "schedule must be UTF-8 text"),
    (b"%PDF-1.7 not a schedule", 400, "schedule's first line must be exactly activity,need_by,item"),
])
def test_bad_schedules_are_refused_with_row_errors(client, tmp_path, body, status, error):
    got = put_csv(client, "site-a", "plan.csv", body)
    assert got.status_code == status
    if error:
        assert got.json()["error"] == error
    if "row 2" in (error or ""):
        assert got.json()["errors"] == ["schedule row 2: need_by must be a date written YYYY-MM-DD",
                                        "schedule row 3: needs exactly 3 cells: activity, need_by, item"]
    assert not (tmp_path / "data/uploads/site-a").exists()


def test_huge_schedule_is_refused(client, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "MAX_SIDE_FILE", 50)
    got = put_csv(client, "site-a", "plan.csv", SCHEDULE)
    assert got.status_code == 413 and got.json()["error"] == "file is larger than 50 bytes"
    monkeypatch.setattr(api, "MAX_SIDE_FILE", 1_000_000)
    huge = b"activity,need_by,item\n" + b"A,2027-01-01,t1\n" * 70_000
    assert put_csv(client, "site-a", "plan.csv", huge).status_code == 413
    rows = b"activity,need_by,item\n" + b"A,2027-01-01,t1\n" * 501
    assert "more than 500 rows" in put_csv(client, "site-a", "plan.csv", rows).json()["error"]
    assert not (tmp_path / "data/uploads/site-a").exists()


def test_cross_site_schedule_upload_is_refused(client, tmp_path):
    assert put_csv(client, "site-a", "plan.csv", Origin="https://evil.example").status_code == 403
    assert not (tmp_path / "data/uploads").exists()


def test_uploaded_project_run_names_its_uploaded_schedule(client, monkeypatch, tmp_path):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    schedule = put_csv(client, "site-a", "plan.csv").json()["file"]
    manifest = own_manifest(spec, t1, schedule=schedule,
                            dates=[{"item": "t1", "lead_time_weeks_min": 30, "lead_time_weeks_max": 38}])
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": manifest})
    assert got.status_code == 202 and len(started) == 1


@pytest.mark.parametrize("schedule", ["plan.csv", "../plan.csv", "missing", 7, None, "{stored}x", "{spec}",
                                      "C:/plan.csv", "sub/{stored}", "00000000_plan.csv"])
def test_uploaded_project_schedule_must_be_its_own_uploaded_csv(client, monkeypatch, tmp_path, schedule):
    started: list = []
    no_thread(monkeypatch, started)
    spec, t1 = uploaded(client)
    stored = put_csv(client, "site-a", "plan.csv").json()["file"]
    if isinstance(schedule, str):
        schedule = schedule.format(stored=stored, spec=spec)
    got = client.post("/api/uploads/site-a/run",
                      json={"name": "r1", "manifest": own_manifest(spec, t1, schedule=schedule)})
    assert got.status_code == 400 and "uploaded CSV" in got.json()["error"]
    assert started == []


def test_a_schedule_cannot_pose_as_a_document(client, monkeypatch, tmp_path):
    started: list = []
    no_thread(monkeypatch, started)
    _spec, t1 = uploaded(client)
    stored = put_csv(client, "site-a", "plan.csv").json()["file"]
    got = client.post("/api/uploads/site-a/run", json={"name": "r1", "manifest": own_manifest(stored, t1)})
    assert got.status_code == 400 and "uploaded PDF" in got.json()["error"] and started == []


def test_a_schedule_a_run_uses_is_not_removed(client, tmp_path):
    folder = tmp_path / "data/uploads/site-a"
    used = put_csv(client, "site-a", "plan.csv").json()["file"]
    unused = put_csv(client, "site-a", "plan.csv").json()["file"]
    (folder / "project_r1.json").write_text(json.dumps({"spec": {"doc": "x.pdf"}, "schedule": used}),
                                            encoding="utf-8")
    got = client.delete(f"/api/uploads/site-a/{used}")
    assert got.status_code == 409 and (folder / used).read_bytes() == SCHEDULE
    assert client.delete(f"/api/uploads/site-a/{unused}").status_code == 200
    assert not (folder / unused).exists()
    [kept] = (tmp_path / "data/trash/site-a").iterdir()
    assert kept.name.endswith("_" + unused)


@pytest.mark.parametrize("variant", [str.upper, str.title, str.swapcase])
def test_a_case_variant_name_cannot_remove_a_file_a_run_uses(client, tmp_path, variant):
    """NTFS and default macOS open PLAN.CSV as plan.csv: retention must compare names without case."""
    folder = tmp_path / "data/uploads/site-a"
    used = put_csv(client, "site-a", "plan.csv").json()["file"]
    pdf = put_pdf(client, "site-a", "datasheet.pdf").json()["file"]
    (folder / "project_r1.json").write_text(json.dumps({"spec": {"doc": pdf}, "schedule": used}), encoding="utf-8")
    for name in (used, pdf):
        assert api._used_by_a_run(folder, variant(name))  # independent of the file system's case rule
        got = client.delete(f"/api/uploads/site-a/{variant(name)}")
        # 409 where the file system ignores case (Windows, macOS); 404 where the variant is another name.
        assert got.status_code == (409 if (folder / variant(name)).is_file() else 404)
        assert (folder / name).is_file()
    assert not (tmp_path / "data/trash").exists()


def test_only_stored_schedule_names_can_be_removed(client, tmp_path):
    folder = tmp_path / "data/uploads/site-a"
    folder.mkdir(parents=True)
    (folder / "plan.csv").write_text("x", encoding="utf-8")  # not a name upload would have stored
    assert client.delete("/api/uploads/site-a/plan.csv").status_code == 404
    assert (folder / "plan.csv").is_file()


# --- Trace and MCP connection info -----------------------------------------------------------------------------

def test_run_trace_returns_records_in_time_order_and_skips_bad_lines(client, tmp_path):
    lines = [json.dumps({"kind": "model", "time": "2026-11-25T00:00:02", "call_id": "a"}), "not json",
             json.dumps({"kind": "tool", "time": "2026-11-25T00:00:03", "run_id": "a", "tool": "extract_requirements"}),
             json.dumps({"kind": "other", "time": "2026-11-25T00:00:01"}), json.dumps([1])]
    (tmp_path / "runs/demo/trace.jsonl").write_text("\n".join(lines), encoding="utf-8")
    got = client.get("/api/runs/demo/trace").json()
    assert got["available"] is True and [r["kind"] for r in got["records"]] == ["model", "tool"]


def test_run_trace_for_an_older_run_says_unavailable(client):
    assert client.get("/api/runs/demo/trace").json() == {"records": [], "available": False}


def test_recent_trace_shows_a_direct_tool_call_with_its_model_calls(client, tmp_path, monkeypatch):
    """CF8: calls made over MCP, outside any project run, are visible. The tool line is written by the
    real service._audit; model lines use llm.jsonl's shape. Bad lines and unrelated model calls are dropped."""
    from interlock import service
    monkeypatch.chdir(tmp_path)
    service._audit("extract_requirements", {"doc": "x"}, {"ok": 1}, "call-a", 0.01, 2.0, None)
    (tmp_path / "logs/llm.jsonl").write_text("\n".join([
        json.dumps({"time": "2099-01-01T00:00:01+00:00", "call_id": "call-a", "input_tokens": 10, "cached": False}),
        "{not json", json.dumps(["list"]),
        json.dumps({"time": "2099-01-01T00:00:02+00:00", "call_id": "someone-else"}),
    ]), encoding="utf-8")
    got = client.get("/api/trace/recent").json()
    assert got["available"] is True
    assert [(r["kind"], r.get("run_id") or r.get("call_id")) for r in got["records"]] == [
        ("tool", "call-a"), ("model", "call-a")]


def test_recent_trace_honours_the_limit_and_says_when_nothing_is_logged(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert client.get("/api/trace/recent").json() == {"records": [], "available": False}
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs/calls.jsonl").write_text("\n".join(
        json.dumps({"time": f"2026-11-27T00:00:{i:02d}", "run_id": f"r{i}", "tool": "level_bids"}) for i in range(5)),
        encoding="utf-8")
    got = client.get("/api/trace/recent?limit=2").json()["records"]
    assert [r["run_id"] for r in got] == ["r3", "r4"]
    assert client.get("/api/trace/recent?limit=x").status_code == 400
    assert len(client.get("/api/trace/recent?limit=9999").json()["records"]) == 5


@pytest.mark.parametrize("run", ["..", "missing", "a b"])
def test_run_trace_refuses_unknown_or_escaping_runs(client, run):
    assert client.get(f"/api/runs/{run}/trace").status_code in (400, 404)


def test_mcp_info_lists_the_live_tools_and_a_config_for_this_checkout(client):
    got = client.get("/api/mcp").json()
    entry = got["stdio"]["mcpServers"]["interlock"]
    assert entry["command"] == "uv" and entry["args"][-2:] == ["interlock", "serve"]
    assert Path(entry["args"][1]) == Path(api.ROOT) and got["http"]["url"].endswith(":8765/mcp")
    tools = {tool["name"]: tool for tool in got["tools"]}
    assert set(tools) == {"extract_requirements", "check_submittal", "build_package", "check_interfaces",
                          "check_changes", "level_bids", "date_consequence", "run_project", "list_documents",
                          "check_documents", "estimate_lead_time",
                          "find_equivalents"}
    assert all(tool["structured_output"] and tool["summary"] for tool in tools.values())
    assert {"name": "doc", "required": True, "type": "string"} in tools["extract_requirements"]["inputs"]


@pytest.mark.parametrize("reviewer", [None, "", "   ", "\t", "Local reviewer", "local REVIEWER"])
def test_a_decision_without_a_reviewer_name_is_refused(client, tmp_path, reviewer):
    # CF3: a decision record that cannot say who decided proves nothing.
    body = {"key": "finding:submittal:R011", "decision": "accept"} | ({} if reviewer is None else {"reviewer": reviewer})
    got = client.post("/api/runs/demo/reviews", json=body)
    assert got.status_code == 400 and got.json()["error"] == "reviewer name is required"
    assert not (tmp_path / "runs/demo/reviews.jsonl").exists()


def test_the_reviewer_name_is_trimmed_and_kept(client):
    got = client.post("/api/runs/demo/reviews", json={"key": "k", "decision": "accept", "reviewer": "  Riddhi K  "})
    assert got.status_code == 201 and got.json()["reviewer"] == "Riddhi K"


def test_long_review_key_closes_item(client, tmp_path):
    from urllib.parse import quote

    enc_safe = "-_.!~*'()"
    note = "Confirm specification language on page 97."
    while len(f"extract:{quote(note, safe=enc_safe)}") <= 200:
        note += " Review the long-form note text."
    folder = tmp_path / "runs" / "longkey"
    folder.mkdir(parents=True)
    (folder / "summary.json").write_text(json.dumps({"paths": []}), encoding="utf-8")
    (folder / "extract.json").write_text(
        json.dumps({"doc": "spec.pdf", "needs_human": [note], "coverage": {"units": 1, "accounted": 0}}),
        encoding="utf-8",
    )
    key = f"extract:{quote(note, safe=enc_safe)}"
    assert len(key) > 200
    before = client.get("/api/runs/longkey/open").json()["open"]
    saved = client.post("/api/runs/longkey/reviews",
                        json={"key": key, "decision": "resolve", "reviewer": "Riddhi K", "note": "Checked."})
    assert saved.status_code == 201 and saved.json()["key"] == key
    assert client.get("/api/runs/longkey/open").json() == {"open": before - 1}
    line = (folder / "reviews.jsonl").read_text(encoding="utf-8").splitlines()[0]
    assert json.loads(line)["key"] == key


def test_review_key_over_limit_rejected(client, tmp_path):
    key = "x" * 5000
    got = client.post("/api/runs/demo/reviews", json={"key": key, "decision": "resolve", "reviewer": "Riddhi K"})
    assert got.status_code == 400 and got.json()["error"] == "review key too long"
    assert not (tmp_path / "runs/demo/reviews.jsonl").exists()


# --- CF2: the Excel report as of now, opening on what still needs a person --------------------------------------

REFERENCE = Path(__file__).resolve().parents[1] / "ui" / "fixtures" / "demo_run"


@pytest.fixture
def reference_run(tmp_path):
    folder = tmp_path / "runs" / "ref"
    folder.mkdir(parents=True)
    for path in REFERENCE.glob("*.json"):
        if path.name not in {"open_items.json", "owners.json"}:
            (folder / path.name).write_bytes(path.read_bytes())
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    summary["paths"] = []  # the copy keeps every file; an empty list means "show all"
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return folder


def workbook(response):
    import io

    from openpyxl import load_workbook
    assert response.status_code == 200, response.text[:200]
    return load_workbook(io.BytesIO(response.content))


def test_download_opens_on_open_decisions_and_follows_recorded_decisions(client, reference_run):
    expected = json.loads((REFERENCE / "open_items.json").read_text(encoding="utf-8"))
    assert client.get("/api/runs/ref/open").json() == {"open": len(expected)}
    book = workbook(client.get("/api/runs/ref/report.xlsx"))
    assert book.sheetnames[0] == "Open decisions"
    assert book["Open decisions"].max_row - 1 == len(expected)
    summary = [tuple(row) for row in book["Summary"].iter_rows(values_only=True)]
    assert any(row[1] and row[1].startswith("Open decisions as of") and row[2] == len(expected) for row in summary)
    screen = next(key for key in expected if key.startswith("interface:fault_duty"))
    recovery = next(key for key in expected if key.startswith("recovery:"))
    hold = "before paying for the expedite"
    saved = client.post("/api/runs/ref/reviews", json={"key": screen, "decision": "resolve", "reviewer": "Riddhi K",
                                                       "note": "Study updated by the engineer of record."})
    assert saved.status_code == 201
    # The recovery hold still needs R014 and its own sign-off. Closing the fault-duty screen leaves it open.
    assert client.get("/api/runs/ref/open").json() == {"open": len(expected) - 1}
    sheet = workbook(client.get("/api/runs/ref/report.xlsx"))["Open decisions"]
    assert sheet.max_row - 1 == len(expected) - 1
    items = [row[1] for row in sheet.iter_rows(min_row=2, values_only=True)]
    assert not any(str(item).startswith("fault duty") for item in items)
    assert any(hold in str(item) for item in items)
    closed = client.post("/api/runs/ref/reviews", json={"key": recovery, "decision": "resolve", "reviewer": "Riddhi K",
                                                        "note": "R014 cleared and the expedite signed off."})
    assert closed.status_code == 201 and closed.json()["key"] == recovery
    assert client.get("/api/runs/ref/open").json() == {"open": len(expected) - 2}
    after = workbook(client.get("/api/runs/ref/report.xlsx"))["Open decisions"]
    assert after.max_row - 1 == len(expected) - 2
    assert not any(hold in str(row[1]) for row in after.iter_rows(min_row=2, values_only=True))


def test_an_old_run_that_no_longer_validates_keeps_its_as_run_file(client, tmp_path):
    folder = tmp_path / "runs" / "demo"
    (folder / "interfaces.json").write_text(json.dumps({"results": "not a list"}), encoding="utf-8")
    (folder / "interlock_report.xlsx").write_bytes(b"as-run workbook")
    got = client.get("/api/runs/demo/report.xlsx")
    assert got.status_code == 200 and got.content == b"as-run workbook"


def test_mcp_card_inside_docker_offers_http_first_and_no_container_path(client, monkeypatch):
    # CF4: inside the container ROOT is /app, which no one can paste on their own machine.
    monkeypatch.setenv("INTERLOCK_IN_CONTAINER", "1")
    got = client.get("/api/mcp").json()
    assert got["mode"] == "container"
    assert got["http"]["command"] == "docker compose up interlock" and got["http"]["url"].endswith(":8765/mcp")
    assert got["stdio"]["mcpServers"]["interlock"]["args"][1] == "/path/to/interlock"
    assert str(api.ROOT) not in json.dumps(got)


def test_mcp_card_on_a_local_checkout_uses_its_own_path(client, monkeypatch):
    monkeypatch.delenv("INTERLOCK_IN_CONTAINER", raising=False)
    got = client.get("/api/mcp").json()
    assert got["mode"] == "local" and Path(got["stdio"]["mcpServers"]["interlock"]["args"][1]) == Path(api.ROOT)


def test_a_run_in_progress_says_so_instead_of_not_found(client, tmp_path, monkeypatch):
    # Found on a live run: opening a running project gave "HTTP 404" until its summary was written.
    (tmp_path / "runs" / "busy").mkdir()
    monkeypatch.setattr(api, "_jobs", {"busy": {"state": "running", "manifest": "m.json", "error": None}})
    got = client.get("/api/runs/busy")
    assert got.status_code == 409 and got.json()["error"] == "this run is still running"
    assert client.get("/api/runs/nothing-here").status_code == 404


def test_page_preview_pixels_are_capped(tmp_path, monkeypatch):
    """A tiny PDF can declare a 14,400-point page; the preview scale shrinks so pixels stay bounded."""
    import pymupdf

    path = tmp_path / "huge.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page(width=14400, height=14400)
        pdf.save(path)
    scales: list[float] = []

    def fake_pixmap(self, matrix):
        scales.append(matrix.a)
        return SimpleNamespace(tobytes=lambda kind: b"png")

    monkeypatch.setattr(pymupdf.Page, "get_pixmap", fake_pixmap)
    api._render(str(path), path.stat().st_mtime, 1, "")
    assert len(scales) == 1 and (14400 * scales[0]) ** 2 <= 25e6
