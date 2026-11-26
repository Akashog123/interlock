"""HTTP API for the review UI. Same service layer as MCP; serves the built UI from ui/dist.

    interlock ui            # http://127.0.0.1:8770

Endpoints (JSON unless stated):
    GET  /api/config                       provider, model, whether a key is set (never the key)
    GET  /api/runs                         saved project runs (folders under INTERLOCK_RUNS with summary.json)
    GET  /api/runs/{run}                   {"summary", "steps": {file stem: tool output}, "reviews": [...]}
    POST /api/runs                         {"manifest": path, "name": run name} -> starts run_project in the background
    GET  /api/runs/{run}/status            {"state": "running" | "done" | "failed", "error"}
    POST /api/runs/{run}/reviews           {"key", "decision", "note", "reviewer"} -> appended to reviews.jsonl
    DELETE /api/uploads/{project}/{file}   moves an upload no run uses to data/trash/ (409 if a manifest names it)
    PUT  /api/uploads/{project}/{file}     raw PDF body (Content-Type application/pdf) -> {"file": stored name,
                                           "name": as uploaded, "pages", "empty_pages"}; never overwrites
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
    GET  /api/page?doc=&page=&quote=       PNG of one page with the quote highlighted (header X-Highlight: found|none)
    GET  /api/doc?doc=                     {"name", "pages"}

Documents are resolved by service.resolve_doc, so only allowed folders are readable. The server binds
127.0.0.1 by default and has no login: it is a local tool, not a hosted service.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.types import ASGIApp

from interlock import docs, review, server, service
from interlock.llm import LLM

ROOT = Path(__file__).resolve().parents[2]
DIST = Path(os.environ.get("INTERLOCK_UI_DIST", ROOT / "ui" / "dist"))
DECISIONS = {"accept", "override", "resolve", "reopen"}
HIGHLIGHT = (0.114, 0.373, 0.749)  # #1d5fbf, the sheet's one chart hue
_RUN_NAME = re.compile(r"[A-Za-z0-9_.-]{1,80}")
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,115}\.pdf", re.IGNORECASE)
MAX_UPLOAD = 100 * 1024 * 1024  # a 500-page scanned spec is about 60 MB
MAX_PAGES = 2000  # a whole project manual is rarely over 1,500 pages
MAX_TEXT = 20_000_000  # characters of text layer; bounds memory for a small PDF with huge text streams
_jobs: dict[str, dict] = {}
log = logging.getLogger(__name__)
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


def _uploads_root() -> Path:
    """Inside the data folder, which resolve_doc already allows; never configurable to elsewhere."""
    return Path(os.environ.get("INTERLOCK_DATA", "data")).resolve() / "uploads"


def _upload_dir(project: str) -> Path:
    """A project is one folder name under the uploads root, like a run."""
    if not _RUN_NAME.fullmatch(project) or project in {".", ".."}:
        raise service.InputError("bad project name")
    path = (_uploads_root() / project).resolve()
    if path.parent != _uploads_root():
        raise service.InputError("bad project name")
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
        if request.method in ("POST", "PUT", "DELETE"):
            origins = request.headers.getlist("origin")
            if origins and (len(origins) != 1 or not self.origin.fullmatch(origins[0])):
                return _error("Origin is not allowed", 403)
        if request.method in ("POST", "PUT"):
            # Neither type can be sent cross-site without a CORS preflight, which this server never grants.
            want = "application/json" if request.method == "POST" else "application/pdf"
            types = request.headers.getlist("content-type")
            if len(types) != 1 or types[0].split(";", 1)[0].strip().lower() != want:
                return _error(f"Content-Type must be {want}", 415)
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


def _load_run(folder: Path) -> tuple[dict, dict, list[dict]]:
    """A saved run as the review UI sees it: summary, step outputs and recorded decisions."""
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    # A folder run more than once keeps earlier proof as reverify_2.json etc. and stale step files; show
    # only what this summary's run wrote, its proof under the plain name. Older summaries list no paths.
    written = {docs.doc_name(str(p)) for p in summary.get("paths") or []}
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
    return summary, steps, reviews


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
            manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        folder.mkdir(parents=True)
        _jobs[name] = {"state": "running", "manifest": manifest_path.name, "error": None}

    def work() -> None:
        summary = service.run_project(manifest_path, folder)
        with _lock:
            _jobs[name] = {"state": "failed" if summary.get("error") else "done",
                           "manifest": manifest_path.name, "error": summary.get("error")}

    threading.Thread(target=work, daemon=True).start()
    return JSONResponse({"id": name, "state": "running"}, status_code=202)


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


async def upload(request: Request) -> JSONResponse:
    """Store one PDF for a project: a plain .pdf file name, PDF bytes only, at most MAX_UPLOAD."""
    name = request.path_params["file"]
    try:
        folder = _upload_dir(request.path_params["project"])
    except service.InputError as exc:
        return _error(str(exc))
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
    folder.mkdir(parents=True, exist_ok=True)
    # A stored name of its own: two files both called datasheet.pdf stay two files, and an upload can
    # never replace a document that a manifest (or a running project) already points at.
    stored = f"{uuid4().hex[:8]}_{name}"
    partial = folder / f".{uuid4().hex}.part"
    partial.write_bytes(body)
    partial.rename(folder / stored)  # rename, not replace: refuses to overwrite an existing file
    pages = await run_in_threadpool(docs.load, folder / stored)
    return JSONResponse({"file": stored, "name": name, "pages": len(pages), "empty_pages": docs.empty_pages(pages)},
                        status_code=201)


def _trash(path: Path) -> Path:
    """Move an upload file or folder to data/trash/ (outside the uploads root, so no project name reaches
    it) instead of deleting it: a removal can be undone by moving it back."""
    trash = _uploads_root().parent / "trash"
    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%S}_{path.name}"
    target = trash / stamp if path.parent == _uploads_root() else trash / path.parent.name / stamp
    target.parent.mkdir(parents=True, exist_ok=True)
    path.rename(target)
    return target


def _used_by_a_run(folder: Path, name: str) -> bool:
    """Is this upload named by any project manifest in its folder? A finished run still shows its pages."""
    for manifest in folder.glob("project_*.json"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True  # unreadable manifest: keep everything it might name
        if isinstance(data, dict) and name in _manifest_docs(data):
            return True
    return False


async def remove_upload(request: Request) -> JSONResponse:
    """Remove one uploaded PDF that no project run uses (the New project page's "Remove file")."""
    name = request.path_params["file"]
    try:
        folder = _upload_dir(request.path_params["project"])
    except service.InputError as exc:
        return _error(str(exc))
    if not _FILE_NAME.fullmatch(name) or not (folder / name).is_file():
        return _error("upload not found", 404)
    with _lock:  # no run can be launched (its manifest written) between the check and the move
        if _used_by_a_run(folder, name):
            return _error("a project run uses this file; it is kept so the run can still show its pages", 409)
        target = _trash(folder / name)
    log.info("upload %s/%s moved to %s", folder.name, name, target)
    return JSONResponse({"removed": name})


STALE_UPLOAD_DAYS = 7


def sweep_uploads(now: float | None = None) -> int:
    """At UI start: move upload folders that no run uses (no project_*.json) and nobody touched for a
    week to the trash, so abandoned New project visits do not pile up. Returns how many were moved."""
    import time

    root, moved = _uploads_root(), 0
    cutoff = (time.time() if now is None else now) - STALE_UPLOAD_DAYS * 86400
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        try:
            if not folder.is_dir() or any(folder.glob("project_*.json")):
                continue
            newest = max([folder.stat().st_mtime, *(p.stat().st_mtime for p in folder.iterdir())])
            if newest < cutoff:
                log.info("unused upload folder %s moved to %s", folder.name, _trash(folder))
                moved += 1
        except OSError:
            continue  # in use or vanished: try again at the next start
    return moved


def _manifest_docs(manifest: dict) -> list[object]:
    """Every document field a manifest can name, so none can point outside the project's uploads."""
    spec = manifest.get("spec")
    found: list[object] = [spec.get("doc") if isinstance(spec, dict) else None]
    packages = manifest.get("packages")
    found += [p.get("submittal") for p in packages if isinstance(p, dict) and "submittal" in p] \
        if isinstance(packages, list) else []
    changes = manifest.get("changes")
    for change in changes if isinstance(changes, list) else []:
        if isinstance(change, dict):
            found += [change.get("old"), change.get("new")]
    bids = manifest.get("bids")
    if isinstance(bids, dict) and isinstance(bids.get("bids"), list):
        for bid in bids["bids"]:
            if isinstance(bid, dict):
                found += [bid.get("doc")] + [bid[key] for key in ("price_doc", "lead_time_doc") if key in bid]
    dates = manifest.get("dates")
    for entry in dates if isinstance(dates, list) else []:
        if isinstance(entry, dict):
            found += [entry[key] for key in ("lead_time_doc", "review_doc") if key in entry]
    return found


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
        for doc in _manifest_docs(manifest):
            if not isinstance(doc, str) or not _FILE_NAME.fullmatch(doc) or not (folder / doc).is_file():
                raise service.InputError(f"document {str(doc)[:120]!r} is not an uploaded PDF in this project")
        service.validate_manifest(manifest)
    except (ValueError, service.InputError) as exc:
        return _error(str(exc) or "bad request")
    return _launch(name, run_folder, folder / f"project_{name}.json", manifest)


MAX_TRACE_LINES = 20000  # ponytail: a whole-demo trace is ~70 lines; cap a runaway file instead of paging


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


TAIL_BYTES = 4 * 1024 * 1024  # ponytail: reads only the end of each log; page by offset if older calls matter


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
    calls = Path("logs/calls.jsonl")
    tools = [{**r, "kind": "tool"} for r in await run_in_threadpool(_tail_records, calls)
             if isinstance(r.get("run_id"), str) and isinstance(r.get("time"), str)][-limit:]
    ids = {r["run_id"] for r in tools}
    models = [{**r, "kind": "model"} for r in await run_in_threadpool(_tail_records, Path("logs/llm.jsonl"))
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
    container = os.environ.get("INTERLOCK_IN_CONTAINER") == "1"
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


def _current_report(folder: Path) -> bytes:
    """The workbook as of now: the run's outputs plus every decision recorded since, opening on the items
    that still need a person (interlock.review, the same definition as the Needs screen)."""
    from interlock.export import to_xlsx
    from interlock.schema import (
        ChangeResult,
        ExtractResult,
        InterfaceRun,
        LevelResult,
        SubmittalResult,
    )

    _, steps, reviews = _load_run(folder)

    def model(name: str, kind: type[BaseModel]) -> Any:
        return kind.model_validate(steps[name]) if isinstance(steps.get(name), dict) else None

    submittals = [SubmittalResult.model_validate(v) for k, v in steps.items() if k.startswith("submittal_")]
    handle, name = tempfile.mkstemp(suffix=".xlsx", dir=folder)
    os.close(handle)
    try:
        to_xlsx(name, extract=model("extract", ExtractResult), submittals=submittals,
                interfaces=model("interfaces", InterfaceRun), changes=model("changes", ChangeResult),
                level=model("level", LevelResult), open_items=review.open_decisions(steps, reviews),
                as_of=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"))
        return Path(name).read_bytes()
    finally:
        Path(name).unlink(missing_ok=True)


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
    except Exception:  # noqa: BLE001 - an older run whose outputs no longer validate keeps its as-run file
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
    if not reviewer or reviewer.lower() == "local reviewer":
        # A decision record has to say who decided; "Local reviewer" from older UIs is not a name.
        return _error("reviewer name is required")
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
        Route("/api/runs/{run}/open", open_count),
        Route("/api/runs/{run}/trace", run_trace),
        Route("/api/mcp", mcp_info),
        Route("/api/trace/recent", recent_trace),
        Route("/api/page", page_image),
        Route("/api/doc", doc_meta),
        Route("/api/uploads/{project}/run", start_upload_run, methods=["POST"]),
        Route("/api/uploads/{project}/{file}", upload, methods=["PUT"]),
        Route("/api/uploads/{project}/{file}", remove_upload, methods=["DELETE"]),
        Route("/api", api_not_found, methods=["GET", "POST", "PUT", "DELETE"]),
        Route("/api/{path:path}", api_not_found, methods=["GET", "POST", "PUT", "DELETE"]),
        Mount("/", routes=[Route("/{path:path}", spa)]),
    ], middleware=[Middleware(LocalRequests, host=host)])


app = create_app()
