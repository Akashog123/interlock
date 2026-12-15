"""Saved run reading, workbook refresh, upload retention and review persistence."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from interlock import config, docs, review
from interlock.manifest import manifest_files

log = logging.getLogger(__name__)

def load_run(folder: Path) -> tuple[dict, dict, list[dict]]:
    """A saved run as the review UI sees it: summary, step outputs and recorded decisions."""
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    if not isinstance(summary, dict):
        raise TypeError("saved summary must be an object")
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
    if any(not isinstance(record, dict) for record in reviews):
        raise ValueError("saved review must be an object")
    return summary, steps, reviews


def trash(path: Path) -> Path:
    """Move an upload file or folder to data/trash/ (outside the uploads root, so no project name reaches
    it) instead of deleting it: a removal can be undone by moving it back."""
    trash = (config.data_dir().resolve() / "uploads").parent / "trash"
    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%S}_{path.name}"
    target = trash / stamp if path.parent == (config.data_dir().resolve() / "uploads") else trash / path.parent.name / stamp
    target.parent.mkdir(parents=True, exist_ok=True)
    path.rename(target)
    return target


def used_by_a_run(folder: Path, name: str) -> bool:
    """Is this upload named by any project manifest in its folder (a document or its schedule CSV)?
    A finished run still shows its pages and its schedule. Names compare without case: NTFS and default macOS
    open PLAN.CSV as plan.csv, so an exact compare would let a case variant remove a file a run uses (on a
    case-sensitive file system this keeps more files than needed, the safe direction)."""
    wanted = name.casefold()
    for manifest in folder.glob("project_*.json"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True  # unreadable manifest: keep everything it might name
        if isinstance(data, dict) and any(isinstance(f, str) and f.casefold() == wanted for f in manifest_files(data)):
            return True
    return False


STALE_UPLOAD_DAYS = 7


def sweep_uploads(now: float | None = None) -> int:
    """At UI start: move upload folders that no run uses (no project_*.json) and nobody touched for a
    week to the trash, so abandoned New project visits do not pile up. Returns how many were moved."""
    import time

    root, moved = (config.data_dir().resolve() / "uploads"), 0
    cutoff = (time.time() if now is None else now) - STALE_UPLOAD_DAYS * 86400
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        try:
            if not folder.is_dir() or any(folder.glob("project_*.json")):
                continue
            newest = max([folder.stat().st_mtime, *(p.stat().st_mtime for p in folder.iterdir())])
            if newest < cutoff:
                log.info("unused upload folder %s moved to %s", folder.name, trash(folder))
                moved += 1
        except OSError:
            continue  # in use or vanished: try again at the next start
    return moved


def current_report(folder: Path) -> bytes:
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

    _, steps, reviews = load_run(folder)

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


def append_review(folder: Path, record: dict) -> None:
    """Append one review while the API caller holds its job lock."""
    with (folder / "reviews.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
