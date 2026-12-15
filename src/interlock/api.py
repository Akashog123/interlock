"""Local HTTP transport and job coordination over shared run storage.

HTTP API for the review UI. Same service layer as MCP; serves the built UI from ui/dist.

    interlock ui            # http://127.0.0.1:8770

Endpoints (JSON unless stated):
    GET  /api/config                       provider, model, whether a key is set (never the key), private mode
    GET  /api/runs                         saved project runs (folders under INTERLOCK_RUNS with summary.json)
    GET  /api/runs/{run}                   {"summary", "steps": {file stem: tool output}, "reviews": [...]}
    POST /api/runs                         {"manifest": path, "name": run name} -> starts run_project in the background
    GET  /api/runs/{run}/status            {"state": "running" | "done" | "failed", "error"}
    POST /api/runs/{run}/reviews           {"key", "decision", "note", "reviewer"} -> appended to reviews.jsonl
    DELETE /api/uploads/{project}/{file}   moves an upload no run uses to data/trash/ (409 if a manifest names it)
    PUT  /api/uploads/{project}/{file}     raw PDF body (Content-Type application/pdf) -> {"file": stored name,
                                           "name": as uploaded, "pages", "empty_pages"}; never overwrites.
                                           A .csv name takes a schedule CSV (Content-Type text/csv) ->
                                           {"file", "name", "rows"}, or 400 {"error", "errors": [one per row]}
    POST /api/uploads/{project}/run        {"name": run name, "manifest": {...}} -> writes project.json beside the
                                           uploads as project_<run>.json, then starts run_project
    GET  /api/runs/{run}/report.xlsx       the Excel report as of now: run outputs plus recorded decisions, opening
                                           on "Open decisions" (falls back to the as-run file for old runs)
    GET  /api/runs/{run}/open              {"open": n} items that still need a person
    GET  /api/runs/{run}/trace             {"records": [...]} the run's trace.jsonl: tool calls and the model calls
                                           each made (metadata only), oldest first
    GET  /api/trace/recent?limit=50        {"records", "available"} the latest tool calls on this machine (MCP, UI,
                                           CLI) and their model calls, same shape as a run trace (max 200)
    GET  /api/mcp                          how to connect an MCP client to this checkout, and the live tool list
    GET  /api/page?doc=&page=&quote=       PNG of one page with the quote highlighted (headers X-Highlight: found|none, X-Text-Source: ocr|pdf)

Documents are resolved by service.resolve_doc, so only allowed folders are readable. The server binds
127.0.0.1 by default and has no login: it is a local tool, not a hosted service.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import ASGIApp

from interlock import config as settings_config
from interlock import docs, paths, review, server, service
from interlock.llm import LLM
from interlock.manifest import ScheduleError, parse_schedule
from interlock.manifest import manifest_docs as _manifest_docs
from interlock.manifest import write_manifest as write_manifest  # noqa: PLC0414
from interlock.paths import FILE_NAME as _FILE_NAME
from interlock.paths import MAX_SIDE_FILE, child_dir
from interlock.paths import RUN_NAME as _RUN_NAME  # noqa: F401
from interlock.review import DECISIONS as DECISIONS  # noqa: PLC0414
from interlock.runs import STALE_UPLOAD_DAYS as STALE_UPLOAD_DAYS  # noqa: PLC0414
from interlock.runs import append_review as append_review  # noqa: PLC0414
from interlock.runs import current_report as _current_report
from interlock.runs import load_run as _load_run
from interlock.runs import sweep_uploads as sweep_uploads  # noqa: PLC0414
from interlock.runs import trash as _trash
from interlock.runs import used_by_a_run as _used_by_a_run

ROOT = settings_config.repo_root()
DIST = settings_config.ui_dist()
HIGHLIGHT = (0.114, 0.373, 0.749)  # #1d5fbf, the sheet's one chart hue
MAX_UPLOAD = paths.MAX_UPLOAD  # bound here so tests can lower the upload limit alone
MAX_PAGES = 2000  # a whole project manual is rarely over 1,500 pages
MAX_TEXT = 20_000_000  # characters of text layer; bounds memory for a small PDF with huge text streams
MAX_PREVIEW_PIXELS = 16_000_000  # Limit: about 64 MB of RGB per page preview
MAX_REVIEW_KEY = 4096  # Limit: longest measured open-item key is 319; bounds reviews.jsonl growth
CSV_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,95}\.csv", re.IGNORECASE)  # a schedule as uploaded
STORED_CSV = re.compile(r"[0-9a-f]{8}_" + CSV_NAME.pattern, re.IGNORECASE)  # as stored by upload
_jobs: dict[str, dict] = {}
log = logging.getLogger(__name__)
_lock = threading.Lock()


def _runs_root() -> Path:
    return settings_config.runs_dir()


def _run_dir(run: str) -> Path:
    return child_dir(_runs_root(), run)


def _uploads_root() -> Path:
    """Inside the data folder, which resolve_doc already allows; never configurable to elsewhere."""
    return settings_config.data_dir().resolve() / "uploads"


def _upload_dir(project: str) -> Path:
    return child_dir(_uploads_root(), project, "project")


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
        if request.method in ("POST", "PUT", "DELETE"):
            origins = request.headers.getlist("origin")
            if origins and (len(origins) != 1 or not self.origin.fullmatch(origins[0])):
                return _error("Origin is not allowed", 403)
        if request.method in ("POST", "PUT"):
            # Neither type can be sent cross-site without a CORS preflight, which this server never grants.
            want = "application/json" if request.method == "POST" else \
                "text/csv" if request.url.path.lower().endswith(".csv") else "application/pdf"
            types = request.headers.getlist("content-type")
            if len(types) != 1 or types[0].split(";", 1)[0].strip().lower() != want:
                return _error(f"Content-Type must be {want}", 415)
        return await call_next(request)


async def config(_: Request) -> JSONResponse:
    model = LLM()
    return JSONResponse({"provider": model.provider, "model": model.model, "key_set": bool(model.api_key),
                         "offline": model.settings.get("INTERLOCK_OFFLINE") == "1",
                         "private": settings_config.private()})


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
                project = docs.doc_stem(json.loads(extract.read_text(encoding="utf-8")).get("doc", ""))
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
        with _lock:
            running = _jobs.get(folder.name, {}).get("state") == "running"
        # The summary is written when the run ends; until then the run exists but cannot be shown yet.
        return _error("this run is still running", 409) if running else _error("run not found", 404)
    summary, steps, reviews = _load_run(folder)
    return JSONResponse({"id": folder.name, "summary": summary, "steps": steps, "reviews": reviews,
                         "revisions": summary.get("revisions", [])})


def _launch(name: str, folder: Path, manifest_path: Path, manifest: dict | None = None) -> JSONResponse:
    """Claim the run name, then (if given) write its manifest, then start the run, all under one lock:
    a refused request never touches another run's files. One project run at a time, because each run
    already uses parallel model calls and spends on the configured key."""
    with _lock:
        if _jobs.get(name, {}).get("state") == "running":
            return _error("this run is already running", 409)
        if any(job["state"] == "running" for job in _jobs.values()):
            return _error("another project run is in progress; wait for it to finish", 409)
        if folder.exists():  # checked under the lock: two clients cannot claim one name
            return _error("a run with this name already exists", 409)
        if manifest is not None:
            if manifest_path.exists():
                return _error("a manifest for this run name already exists", 409)
            write_manifest(manifest_path, manifest)
        folder.mkdir(parents=True)
        _jobs[name] = {"state": "running", "manifest": manifest_path.name, "error": None}

    def work() -> None:
        error: str | None = "project could not finish; check the server log"
        try:
            summary = service.run_project(manifest_path, folder)
            error = service._plain(summary.get("error") or "") or None
        except Exception:
            log.exception("Project worker could not finish")
        finally:
            with _lock:
                _jobs[name] = {"state": "failed" if error else "done",
                               "manifest": manifest_path.name, "error": error}

    threading.Thread(target=work, daemon=True).start()
    return JSONResponse({"id": name, "state": "running"}, status_code=202)


async def start_run(request: Request) -> JSONResponse:
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise service.InputError("request must be an object")
        name, manifest = str(body.get("name", "")), str(body.get("manifest", ""))
        folder = _run_dir(name)
        if paths.refused(manifest):  # before the repository join below can rewrite "F:x.json" or resolve() runs
            raise service.InputError("document outside allowed folders")
        if manifest.endswith(".json") and not Path(manifest).is_absolute():
            manifest = str(ROOT / manifest)  # "examples/demo/project.json" means the repository's copy
        manifest_path = Path(service.resolve_doc(manifest)) if manifest.endswith(".json") else None
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request")
    if manifest_path is None or not manifest_path.is_file():
        return _error("manifest not found")
    return _launch(name, folder, manifest_path)


def _pdf_problem(body: bytes) -> str | None:
    """Why this PDF cannot be used, or None. Parsed in memory, so nothing on disk needs cleaning up."""
    import pymupdf

    try:
        with pymupdf.open(stream=body, filetype="pdf") as pdf:
            if pdf.page_count < 1:
                return "the PDF has no pages"
            if pdf.page_count > MAX_PAGES:
                return f"the PDF has {pdf.page_count} pages; the limit is {MAX_PAGES}: upload the equipment sections"
            text = 0
            for page in pdf:
                text += len(page.get_text())
                if text > MAX_TEXT:
                    return "the PDF's text layer is too large to check"
    except Exception:  # noqa: BLE001 - any parser failure means the upload is unusable
        return "the PDF could not be read"
    return None


def _store(folder: Path, name: str, body: bytes | bytearray) -> str:
    """Write an upload under a stored name of its own: two files both called datasheet.pdf stay two files,
    and an upload can never replace a file that a manifest (or a running project) already points at."""
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid4().hex[:8]}_{name}"
    partial = folder / f".{uuid4().hex}.part"
    partial.write_bytes(body)
    partial.rename(folder / stored)  # rename, not replace: refuses to overwrite an existing file
    return stored


async def _upload_schedule(request: Request, folder: Path, name: str) -> JSONResponse:
    """Store one schedule CSV: UTF-8, at most MAX_SIDE_FILE bytes, and every row valid. Never read as a
    document: its activity text is stored as typed and never evaluated."""
    if not CSV_NAME.fullmatch(name):
        return _error("file name must be up to 100 letters, digits, spaces or _ . ( ) - and end in .csv")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_SIDE_FILE:
        return _error(f"file is larger than {MAX_SIDE_FILE} bytes", 413)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_SIDE_FILE:
            return _error(f"file is larger than {MAX_SIDE_FILE} bytes", 413)
    try:
        rows = await run_in_threadpool(parse_schedule, body.decode("utf-8"))  # up to 500 rows: off the event loop
    except UnicodeDecodeError:
        return _error("schedule must be UTF-8 text")
    except ScheduleError as exc:
        return JSONResponse({"error": str(exc), "errors": exc.errors}, status_code=400)
    stored = _store(folder, name, body)
    return JSONResponse({"file": stored, "name": name, "rows": len(rows)}, status_code=201)


async def upload(request: Request) -> JSONResponse:
    """Store one PDF for a project: a plain .pdf file name, PDF bytes only, at most MAX_UPLOAD. A .csv name
    is a schedule CSV instead (_upload_schedule)."""
    name = request.path_params["file"]
    try:
        folder = _upload_dir(request.path_params["project"])
    except service.InputError as exc:
        return _error(str(exc))
    if name.lower().endswith(".csv"):  # the middleware has already required Content-Type text/csv
        return await _upload_schedule(request, folder, name)
    if not _FILE_NAME.fullmatch(name) or len(name) > 100:
        return _error("file name must be up to 100 letters, digits, spaces or _ . ( ) - and end in .pdf")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_UPLOAD:
        return _error("file is larger than 100 MB", 413)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_UPLOAD:
            return _error("file is larger than 100 MB", 413)
    if not body.startswith(b"%PDF-"):
        return _error("file is not a PDF")
    problem = await run_in_threadpool(_pdf_problem, bytes(body))
    if problem:
        return _error(problem)
    stored = _store(folder, name, body)
    # No OCR here: a long scan would hold the upload request; the first tool run reads it.
    pages = await run_in_threadpool(docs.load, folder / stored, ocr=False)
    return JSONResponse({"file": stored, "name": name, "pages": len(pages), "empty_pages": docs.empty_pages(pages)},
                        status_code=201)


async def remove_upload(request: Request) -> JSONResponse:
    """Remove one uploaded PDF or schedule CSV that no project run uses (the New project page's "Remove file")."""
    name = request.path_params["file"]
    try:
        folder = _upload_dir(request.path_params["project"])
    except service.InputError as exc:
        return _error(str(exc))
    if not (_FILE_NAME.fullmatch(name) or STORED_CSV.fullmatch(name)) or not (folder / name).is_file():
        return _error("upload not found", 404)
    with _lock:  # no run can be launched (its manifest written) between the check and the move
        if _used_by_a_run(folder, name):
            return _error("a project run uses this file; it is kept so the run can still show its pages", 409)
        target = _trash(folder / name)
    log.info("upload %s/%s moved to %s", folder.name, name, target)
    return JSONResponse({"removed": name})


async def start_upload_run(request: Request) -> JSONResponse:
    """Run a manifest built in the UI. Its documents must be files already uploaded to this project."""
    try:
        folder = _upload_dir(request.path_params["project"])
        body = await request.json()
        if not isinstance(body, dict):
            raise service.InputError("request must be an object")
        name, manifest = str(body.get("name", "")), body.get("manifest")
        run_folder = _run_dir(name)
        if not isinstance(manifest, dict):
            raise service.InputError("manifest must be an object")
        if "equivalents" in manifest:  # K1 §3.8: discovery reads a library folder, which uploads cannot hold
            raise service.InputError(service.LOCAL_DISCOVERY)
        if "gold" in manifest:  # labelled scoring can name the repository's eval/gold; an upload must not
            raise service.InputError(service.LOCAL_GOLD)
        for doc in _manifest_docs(manifest):
            if not isinstance(doc, str) or not _FILE_NAME.fullmatch(doc) or not (folder / doc).is_file():
                raise service.InputError(f"document {str(doc)[:120]!r} is not an uploaded PDF in this project")
        if "schedule" in manifest:  # checked on its own: a CSV, never a document; run_project parses it
            schedule = manifest["schedule"]
            if not isinstance(schedule, str) or not STORED_CSV.fullmatch(schedule) or not (folder / schedule).is_file():
                raise service.InputError(f"schedule {str(schedule)[:120]!r} is not an uploaded CSV in this project")
        service.validate_manifest(manifest)
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request")
    return _launch(name, run_folder, folder / f"project_{name}.json", manifest)


MAX_TRACE_LINES = 20000  # Limit: a whole-demo trace is ~70 lines; cap a runaway file instead of paging


async def run_trace(request: Request) -> JSONResponse:
    """The run's trace, skipping unreadable lines. An older run without a trace returns no records."""
    try:
        path = _run_dir(request.path_params["run"]) / "trace.jsonl"
    except service.InputError as exc:
        return _error(str(exc))
    if not path.parent.is_dir():
        return _error("run not found", 404)
    records = []
    if path.is_file():
        with path.open(encoding="utf-8") as stream:
            for index, line in enumerate(stream):
                if index >= MAX_TRACE_LINES:
                    break
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("kind") in ("tool", "model"):
                    records.append(record)
    records.sort(key=lambda r: str(r.get("time", "")))
    return JSONResponse({"records": records, "available": path.is_file()})


TAIL_BYTES = 4 * 1024 * 1024  # Limit: reads only the end of each log; page by offset if older calls matter


def _tail_records(path: Path) -> list[dict]:
    """JSON objects on the last whole lines of a log, skipping bad lines. Missing file: none."""
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - TAIL_BYTES))
            lines = stream.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if size > TAIL_BYTES:
        lines = lines[1:]  # the first line was cut by the seek
    records = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


async def recent_trace(request: Request) -> JSONResponse:
    """The latest tool calls on this machine (MCP, UI or CLI) with the model calls each made, in the run
    trace's shape. Read from logs/calls.jsonl and logs/llm.jsonl, which service and llm write; metadata only."""
    try:
        limit = min(max(int(request.query_params.get("limit", "50")), 1), 200)
    except ValueError:
        return _error("limit must be a whole number")
    calls = (settings_config.logs_dir() / "calls.jsonl")
    tools = [{**r, "kind": "tool"} for r in await run_in_threadpool(_tail_records, calls)
             if isinstance(r.get("run_id"), str) and isinstance(r.get("time"), str)][-limit:]
    ids = {r["run_id"] for r in tools}
    models = [{**r, "kind": "model"} for r in await run_in_threadpool(_tail_records, (settings_config.logs_dir() / "llm.jsonl"))
              if r.get("call_id") in ids and isinstance(r.get("time"), str)]
    records = sorted(tools + models, key=lambda r: r["time"])
    return JSONResponse({"records": records, "available": calls.is_file()})


def _inputs(schema: dict) -> list[dict]:
    """Input names, whether each is required, and a short type, from a tool's JSON schema."""
    required = set(schema.get("required", []))

    def kind(spec: dict) -> str:
        if "anyOf" in spec:
            return " or ".join(kind(option) for option in spec["anyOf"] if option.get("type") != "null")
        if spec.get("type") == "array":
            return f"list of {kind(spec.get('items', {}))}"
        if "$ref" in spec:
            return str(spec["$ref"]).rsplit("/", 1)[-1]
        return str(spec.get("type", "object"))

    return [{"name": name, "required": name in required, "type": kind(spec)}
            for name, spec in schema.get("properties", {}).items()]


async def mcp_info(_: Request) -> JSONResponse:
    """What a person pastes into Claude Desktop, Amber or another MCP client to reach this checkout.
    Inside the Docker image (INTERLOCK_IN_CONTAINER=1, set by the Dockerfile) this checkout's path is the
    container's, so HTTP through compose comes first and stdio shows a placeholder for a local clone."""
    tools = await server.mcp.list_tools()
    container = settings_config.in_container()
    path = "/path/to/interlock" if container else str(ROOT)
    return JSONResponse({
        "mode": "container" if container else "local",
        "stdio": {"mcpServers": {"interlock": {"command": "uv", "args": ["--directory", path, "run", "interlock", "serve"]}}},
        "http": {"command": "docker compose up interlock" if container else "uv run interlock serve --http",
                 "url": "http://127.0.0.1:8765/mcp"},
        "tools": [{"name": tool.name, "summary": (tool.description or "").strip().split("\n", 1)[0],
                   "inputs": _inputs(tool.input_schema or {}), "structured_output": bool(tool.output_schema)}
                  for tool in tools],
    })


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


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def report(request: Request) -> Response:
    try:
        folder = _run_dir(request.path_params["run"])
    except service.InputError as exc:
        return _error(str(exc))
    if not (folder / "summary.json").exists():
        return _error("run not found", 404)
    filename = f"interlock_{request.path_params['run']}.xlsx"
    try:
        data = await run_in_threadpool(_current_report, folder)
    except Exception:
        log.exception("Current report could not be generated")
        path = folder / "interlock_report.xlsx"
        if not path.is_file():
            return _error("no report for this run", 404)
        return FileResponse(path, filename=filename, media_type=XLSX)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


async def open_count(request: Request) -> JSONResponse:
    """How many items still need a person, as the download counts them."""
    try:
        folder = _run_dir(request.path_params["run"])
    except service.InputError as exc:
        return _error(str(exc))
    if not (folder / "summary.json").exists():
        return _error("run not found", 404)
    _, steps, reviews = _load_run(folder)
    return JSONResponse({"open": len(review.open_decisions(steps, reviews))})


async def add_review(request: Request) -> JSONResponse:
    try:
        folder = _run_dir(request.path_params["run"])
        body = await request.json()
        if not isinstance(body, dict):
            raise service.InputError("request must be an object")
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request")
    if not (folder / "summary.json").exists():
        return _error("run not found", 404)
    key = str(body.get("key", ""))
    if len(key) > MAX_REVIEW_KEY:
        return _error("review key too long")
    decision = str(body.get("decision", ""))
    note, reviewer = str(body.get("note", ""))[:2000].strip(), str(body.get("reviewer", ""))[:80].strip()
    if not key or decision not in DECISIONS:
        return _error("key and a decision (accept, override, resolve, reopen) are required")
    if decision == "override" and not note:
        return _error("an override needs a reason")
    if not reviewer or reviewer.lower() == "local reviewer":
        # A decision record has to say who decided; "Local reviewer" from older UIs is not a name.
        return _error("reviewer name is required")
    record = {"time": datetime.now(UTC).isoformat(), "key": key, "decision": decision,
              "note": note, "reviewer": reviewer}
    with _lock:
        append_review(folder, record)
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


def _find_ocr(words: list, quote: str) -> list:
    """Boxes of OCR words that spell the quote in order: whole quote, else its first words."""
    def token(text: str) -> str:
        return docs.norm(text).strip(".,;:()")

    tokens = [token(t) for t in quote.split() if token(t)]
    read = [token(str(w[4])) for w in words]
    for size in (len(tokens), min(len(tokens), 8), min(len(tokens), 4)):
        wanted = tokens[:size]
        if not wanted or len(" ".join(wanted)) < 4:
            continue
        for start in range(len(read) - size + 1):
            if read[start:start + size] == wanted:
                return [tuple(w[:4]) for w in words[start:start + size]]
    return []


@lru_cache(maxsize=64)
def _render(path: str, mtime: float, page_no: int, quote: str, ocr: bool = False) -> tuple[bytes, bool]:
    import pymupdf

    with pymupdf.open(stream=_pdf_bytes(path, mtime), filetype="pdf") as pdf:
        page = pdf[page_no - 1]
        hits = _find(page, quote) if quote else []
        if not hits and quote and ocr:
            hits = [pymupdf.Rect(*box) for box in _find_ocr(docs.ocr_pages(path).get(page_no, []), quote)]
        for rect in hits:
            page.draw_rect(rect + (-2, -2, 2, 2), color=HIGHLIGHT, fill=HIGHLIGHT, fill_opacity=0.18, width=1.2)
        # 2x for a sharp page, less for a huge sheet: a tiny PDF can declare a 14,400-point page.
        scale = min(2.0, math.sqrt(MAX_PREVIEW_PIXELS / max(page.rect.width * page.rect.height, 1.0)))
        return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png"), bool(hits)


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
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "document not found", 404)
    try:
        page_no = int(q.get("page", "1"))
        count = len(docs.load(path, ocr=False))
        if not 1 <= page_no <= count:
            raise service.InputError("page out of range")
        ocr = page_no in docs.ocr_pages(path)
        png, found = _render(str(path), path.stat().st_mtime, page_no, q.get("quote", "")[:300], ocr)
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request", 400)
    return Response(png, media_type="image/png",
                    headers={"X-Highlight": "found" if found else "none", "X-Text-Source": "ocr" if ocr else "pdf",
                             "Cache-Control": "private, max-age=600"})


async def api_not_found(_: Request) -> JSONResponse:
    return _error("no such endpoint", 404)


async def spa(request: Request) -> Response:
    """The built UI; any non-API path returns index.html so client routes reload."""
    rel = request.path_params.get("path", "")
    # R9: the path comes from the URL, so a page the user visits can ask for /%5C%5Chost%5Cshare. Refuse it on
    # its spelling and require a lexical child of DIST before resolve() or is_file() can open an SMB connection.
    joined = DIST / rel
    if rel and not paths.refused(rel) and joined.is_relative_to(DIST):
        target = joined.resolve()
        if target.is_relative_to(DIST.resolve()) and target.is_file():
            return FileResponse(target)
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return Response("UI not built. Run: cd ui && npm install && npm run build", media_type="text/plain", status_code=503)


async def unexpected_error(_: Request, exc: Exception) -> JSONResponse:
    """Keep unexpected HTTP errors structured and implementation details in stderr."""
    log.error("HTTP request could not finish", exc_info=(type(exc), exc, exc.__traceback__))
    return _error("request could not finish; check the server log", 500)


def create_app(host: str = "127.0.0.1") -> Starlette:
    return Starlette(exception_handlers={Exception: unexpected_error}, routes=[
        Route("/api/config", config),
        Route("/api/runs", runs, methods=["GET"]),
        Route("/api/runs", start_run, methods=["POST"]),
        Route("/api/runs/{run}", run_detail),
        Route("/api/runs/{run}/status", run_status),
        Route("/api/runs/{run}/reviews", add_review, methods=["POST"]),
        Route("/api/runs/{run}/report.xlsx", report),
        Route("/api/runs/{run}/open", open_count),
        Route("/api/runs/{run}/trace", run_trace),
        Route("/api/mcp", mcp_info),
        Route("/api/trace/recent", recent_trace),
        Route("/api/page", page_image),
        Route("/api/uploads/{project}/run", start_upload_run, methods=["POST"]),
        Route("/api/uploads/{project}/{file}", upload, methods=["PUT"]),
        Route("/api/uploads/{project}/{file}", remove_upload, methods=["DELETE"]),
        Route("/api", api_not_found, methods=["GET", "POST", "PUT", "DELETE"]),
        Route("/api/{path:path}", api_not_found, methods=["GET", "POST", "PUT", "DELETE"]),
        Mount("/", routes=[Route("/{path:path}", spa)]),
    ], middleware=[Middleware(LocalRequests, host=host)])


app = create_app()
