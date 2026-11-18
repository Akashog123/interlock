"""HTTP API for the review UI. Same service layer as MCP; serves the built UI from ui/dist.

    interlock ui            # http://127.0.0.1:8770

Endpoints (JSON unless stated):
    GET  /api/config                       provider, model, whether a key is set (never the key)
    GET  /api/runs                         saved project runs (folders under INTERLOCK_RUNS with summary.json)
    GET  /api/runs/{run}                   {"summary", "steps": {file stem: tool output}, "reviews": [...]}
    POST /api/runs                         {"manifest": path, "name": run name} -> starts run_project in the background
    GET  /api/runs/{run}/status            {"state": "running" | "done" | "failed", "error"}
    POST /api/runs/{run}/reviews           {"key", "decision", "note", "reviewer"} -> appended to reviews.jsonl
    GET  /api/runs/{run}/report.xlsx       the run's Excel report
    GET  /api/page?doc=&page=&quote=       PNG of one page with the quote highlighted (header X-Highlight: found|none)
    GET  /api/doc?doc=                     {"name", "pages"}

Documents are resolved by service.resolve_doc, so only allowed folders are readable. The server binds
127.0.0.1 by default and has no login: it is a local tool, not a hosted service.
"""
from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import ASGIApp

from interlock import docs, service
from interlock.llm import LLM

ROOT = Path(__file__).resolve().parents[2]
DIST = Path(os.environ.get("INTERLOCK_UI_DIST", ROOT / "ui" / "dist"))
DECISIONS = {"accept", "override", "resolve", "reopen"}
HIGHLIGHT = (0.114, 0.373, 0.749)  # #1d5fbf, the sheet's one chart hue
_RUN_NAME = re.compile(r"[A-Za-z0-9_.-]{1,80}")
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _runs_root() -> Path:
    return Path(os.environ.get("INTERLOCK_RUNS", "runs")).resolve()


def _run_dir(run: str) -> Path:
    """A run name is one folder name under the runs root, nothing else."""
    if not _RUN_NAME.fullmatch(run) or run in {".", ".."}:
        raise service.InputError("bad run name")
    path = (_runs_root() / run).resolve()
    if path.parent != _runs_root():
        raise service.InputError("bad run name")
    return path


def _error(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


class LocalRequests(BaseHTTPMiddleware):
    """Check local authorities before a request can read data or start work."""

    def __init__(self, app: ASGIApp, host: str) -> None:
        super().__init__(app)
        hosts = {"localhost", "127.0.0.1", "[::1]"}
        if host != "0.0.0.0":
            hosts.add(f"[{host}]" if ":" in host and not host.startswith("[") else host)
        authority = "(?:" + "|".join(re.escape(value) for value in sorted(hosts)) + r")(?::[0-9]+)?"
        self.host = re.compile(authority, re.IGNORECASE)
        self.origin = re.compile(r"https?://" + authority, re.IGNORECASE)

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if len(request.headers.getlist("host")) != 1 or not self.host.fullmatch(request.headers["host"]):
            return _error("Host is not allowed", 403)
        if request.method == "POST":
            origins = request.headers.getlist("origin")
            if origins and (len(origins) != 1 or not self.origin.fullmatch(origins[0])):
                return _error("Origin is not allowed", 403)
            types = request.headers.getlist("content-type")
            if len(types) != 1 or types[0].split(";", 1)[0].strip().lower() != "application/json":
                return _error("Content-Type must be application/json", 415)
        return await call_next(request)


async def config(_: Request) -> JSONResponse:
    model = LLM()
    return JSONResponse({"provider": model.provider, "model": model.model, "key_set": bool(model.api_key),
                         "offline": model.settings.get("INTERLOCK_OFFLINE") == "1"})


async def runs(_: Request) -> JSONResponse:
    out = []
    root = _runs_root()
    for summary in sorted(root.glob("*/summary.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(summary.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        project = ""
        extract = summary.parent / "extract.json"
        if extract.exists():
            try:
                project = Path(json.loads(extract.read_text(encoding="utf-8")).get("doc", "")).stem
            except (OSError, ValueError):
                pass
        out.append({"id": summary.parent.name, "project": data.get("project") or project,
                    "updated": datetime.fromtimestamp(summary.stat().st_mtime, UTC).isoformat(),
                    "cost_usd": data.get("cost_usd", 0), "seconds": data.get("seconds", 0),
                    "error": data.get("error"), "counts": data.get("counts", {}), "steps": data.get("steps", [])})
    with _lock:
        for name, job in _jobs.items():
            if job["state"] == "running":
                out.insert(0, {"id": name, "project": job["manifest"], "running": True})
    return JSONResponse(out)


async def run_detail(request: Request) -> JSONResponse:
    try:
        folder = _run_dir(request.path_params["run"])
    except service.InputError as exc:
        return _error(str(exc))
    if not (folder / "summary.json").exists():
        return _error("run not found", 404)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    # A folder run more than once keeps earlier proof as reverify_2.json etc. and stale step files; show
    # only what this summary's run wrote, its proof under the plain name. Older summaries list no paths.
    written = {re.split(r"[\\/]", str(p))[-1] for p in summary.get("paths") or []}
    steps = {}
    for path in sorted(folder.glob("*.json")):
        proof = re.fullmatch(r"(reverify|scorecard)_\d+", path.stem)
        if path.name == "summary.json" or (written and path.name not in written) or (proof and not written):
            continue
        key = proof[1] if proof else path.stem
        try:
            steps[key] = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            steps[key] = {"error": "unreadable output"}
    reviews_file = folder / "reviews.jsonl"
    reviews = [json.loads(line) for line in reviews_file.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if reviews_file.exists() else []
    return JSONResponse({"id": folder.name, "summary": summary, "steps": steps, "reviews": reviews,
                         "revisions": summary.get("revisions", [])})


async def start_run(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        name, manifest = str(body.get("name", "")), str(body.get("manifest", ""))
        folder = _run_dir(name)
        if manifest.endswith(".json") and not Path(manifest).is_absolute():
            manifest = str(ROOT / manifest)  # "examples/demo/project.json" means the repository's copy
        manifest_path = Path(service.resolve_doc(manifest)) if manifest.endswith(".json") else None
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request")
    if manifest_path is None or not manifest_path.is_file():
        return _error("manifest not found")
    with _lock:
        if _jobs.get(name, {}).get("state") == "running":
            return _error("this run is already running", 409)
        if folder.exists():  # checked under the lock: two clients cannot claim one name
            return _error("a run with this name already exists", 409)
        folder.mkdir(parents=True)
        _jobs[name] = {"state": "running", "manifest": manifest_path.name, "error": None}

    def work() -> None:
        summary = service.run_project(manifest_path, folder)
        with _lock:
            _jobs[name] = {"state": "failed" if summary.get("error") else "done",
                           "manifest": manifest_path.name, "error": summary.get("error")}

    threading.Thread(target=work, daemon=True).start()
    return JSONResponse({"id": name, "state": "running"}, status_code=202)


async def run_status(request: Request) -> JSONResponse:
    name = request.path_params["run"]
    with _lock:
        job = _jobs.get(name)
    if job:
        return JSONResponse(job)
    try:
        exists = (_run_dir(name) / "summary.json").exists()
    except service.InputError as exc:
        return _error(str(exc))
    return JSONResponse({"state": "done" if exists else "unknown", "error": None})


async def report(request: Request) -> Response:
    try:
        path = _run_dir(request.path_params["run"]) / "interlock_report.xlsx"
    except service.InputError as exc:
        return _error(str(exc))
    if not path.is_file():
        return _error("no report for this run", 404)
    return FileResponse(path, filename=f"interlock_{request.path_params['run']}.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


async def add_review(request: Request) -> JSONResponse:
    try:
        folder = _run_dir(request.path_params["run"])
        body = await request.json()
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request")
    if not (folder / "summary.json").exists():
        return _error("run not found", 404)
    key, decision = str(body.get("key", ""))[:200], str(body.get("decision", ""))
    note, reviewer = str(body.get("note", ""))[:2000].strip(), str(body.get("reviewer", ""))[:80].strip()
    if not key or decision not in DECISIONS:
        return _error("key and a decision (accept, override, resolve, reopen) are required")
    if decision == "override" and not note:
        return _error("an override needs a reason")
    record = {"time": datetime.now(UTC).isoformat(), "key": key, "decision": decision,
              "note": note, "reviewer": reviewer}
    with _lock, (folder / "reviews.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return JSONResponse(record, status_code=201)


@lru_cache(maxsize=16)
def _pdf_bytes(path: str, mtime: float) -> bytes:  # mtime in the key: a replaced file is re-read
    return Path(path).read_bytes()


def _find(page, quote: str) -> list:
    """Rectangles for the quote on the page: whole quote, else its first words, else nothing."""
    text = re.sub(r"\s+", " ", quote).strip()
    for candidate in (text, " ".join(text.split()[:8]), " ".join(text.split()[:4])):
        if len(candidate) >= 4:
            hits = page.search_for(candidate)
            if hits:
                return hits
    return []


@lru_cache(maxsize=64)
def _render(path: str, mtime: float, page_no: int, quote: str) -> tuple[bytes, bool]:
    import pymupdf

    with pymupdf.open(stream=_pdf_bytes(path, mtime), filetype="pdf") as pdf:
        page = pdf[page_no - 1]
        hits = _find(page, quote) if quote else []
        for rect in hits:
            page.draw_rect(rect + (-2, -2, 2, 2), color=HIGHLIGHT, fill=HIGHLIGHT, fill_opacity=0.18, width=1.2)
        return page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png"), bool(hits)


def _pdf_path(doc: str) -> Path:
    resolved = Path(service.resolve_doc(doc))
    if resolved.suffix.lower() != ".pdf":
        candidate = docs.DATA / "raw" / f"{resolved.name}.pdf"
        if not candidate.exists():
            raise service.InputError("no page image for this document (text only)")
        resolved = candidate
    if not resolved.is_file():
        raise service.InputError("document not found")
    return resolved


async def page_image(request: Request) -> Response:
    q = request.query_params
    try:
        path = _pdf_path(q.get("doc", ""))
        page_no = int(q.get("page", "1"))
        count = len(docs.load(path))
        if not 1 <= page_no <= count:
            raise service.InputError("page out of range")
        png, found = _render(str(path), path.stat().st_mtime, page_no, q.get("quote", "")[:300])
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request", 404)
    return Response(png, media_type="image/png",
                    headers={"X-Highlight": "found" if found else "none", "Cache-Control": "private, max-age=600"})


async def doc_meta(request: Request) -> JSONResponse:
    try:
        path = Path(service.resolve_doc(request.query_params.get("doc", "")))
        pages = docs.load(path)
    except (service.InputError, FileNotFoundError) as exc:
        return _error(str(exc) or "document not found", 404)
    return JSONResponse({"name": path.name, "pages": len(pages), "empty_pages": docs.empty_pages(pages)})


async def api_not_found(_: Request) -> JSONResponse:
    return _error("no such endpoint", 404)


async def spa(request: Request) -> Response:
    """The built UI; any non-API path returns index.html so client routes reload."""
    rel = request.path_params.get("path", "")
    target = (DIST / rel).resolve()
    if rel and target.is_file() and target.is_relative_to(DIST.resolve()):
        return FileResponse(target)
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return Response("UI not built. Run: cd ui && npm install && npm run build", media_type="text/plain", status_code=503)


def create_app(host: str = "127.0.0.1") -> Starlette:
    return Starlette(routes=[
        Route("/api/config", config),
        Route("/api/runs", runs, methods=["GET"]),
        Route("/api/runs", start_run, methods=["POST"]),
        Route("/api/runs/{run}", run_detail),
        Route("/api/runs/{run}/status", run_status),
        Route("/api/runs/{run}/reviews", add_review, methods=["POST"]),
        Route("/api/runs/{run}/report.xlsx", report),
        Route("/api/page", page_image),
        Route("/api/doc", doc_meta),
        Route("/api", api_not_found, methods=["GET", "POST"]),
        Route("/api/{path:path}", api_not_found, methods=["GET", "POST"]),
        Mount("/", routes=[Route("/{path:path}", spa)]),
    ], middleware=[Middleware(LocalRequests, host=host)])


app = create_app()
