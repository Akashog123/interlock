"""Document and output boundaries, shared context, and existing name rules."""
from __future__ import annotations

import re
from contextvars import ContextVar
from pathlib import Path

from interlock import config, docs

RUN_NAME = re.compile(r"[A-Za-z0-9_.-]{1,80}")
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,115}\.pdf", re.IGNORECASE)

def inside(path: Path, roots: list[Path]) -> bool:
    """Check a resolved path against resolved allowed roots."""
    return any(path.is_relative_to(root) for root in roots)

def child_dir(root: Path, name: str, kind: str = "run") -> Path:
    """Resolve one named child without allowing traversal or escaping symlinks."""
    if not RUN_NAME.fullmatch(name) or name in {".", ".."}:
        raise InputError(f"bad {kind} name")
    path = (root / name).resolve()
    if path.parent != root:
        raise InputError(f"bad {kind} name")
    return path

def slug(name: str) -> str:
    """Existing forty-character project folder spelling."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-.")[:40] or "project"

folder: ContextVar[Path | None] = ContextVar("manifest_folder", default=None)


PACKAGE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")  # package names become parts of output file names


class InputError(ValueError):
    """An intentionally plain input error that can be returned to callers."""


def doc_roots() -> list[Path]:
    """The explicit document allowlist from INTERLOCK_ALLOWED_DIRS."""
    return config.allowed_dirs()


def input_roots() -> list[Path]:
    """Configured input roots, independent of the current project."""
    return [config.data_dir().resolve(), *doc_roots()]


def resolve_doc(doc: str | Path) -> str:
    """Allow bare ids or resolved paths inside the configured and manifest roots."""
    if not isinstance(doc, (str, Path)) or not str(doc).strip():
        raise InputError("document is missing")
    if docs.foreign_absolute(doc):
        raise InputError("document outside allowed folders")
    path = docs.doc_path(doc)
    if len(path.parts) == 1 and not path.suffix and str(path) not in (".", "..") and not path.drive:
        return str(path)
    # Resolve before checking containment, including symlinks and parent segments.
    current = folder.get()
    resolved = (path if path.is_absolute() else (current or Path.cwd()) / path).resolve()
    roots = input_roots()
    if current is not None:
        roots.append(current)
    if not inside(resolved, roots):
        raise InputError("document outside allowed folders")
    if path.suffix.lower() not in (".pdf", ".json"):
        raise InputError("document must be a PDF, page JSON, or bare id")
    return str(resolved)


def resolve_out_dir(out_dir: str | Path) -> Path:
    """Tools may write only under the runs folder or an allowed folder (MCP callers pick the path)."""
    roots = [config.runs_dir()]
    roots.extend(config.allowed_dirs())
    try:
        resolved = Path(out_dir).resolve()
    except (OSError, ValueError):  # a null byte or an unusable name: the caller's input, not our error
        raise InputError("output folder is not a valid path") from None
    if not inside(resolved, roots):
        raise InputError("output folder must be inside the runs folder (INTERLOCK_RUNS) or INTERLOCK_ALLOWED_DIRS")
    return resolved


def page_range(first: int | None, last: int | None, count: int, *, integer_reason: bool = False) -> tuple[int, int]:
    """Validate page bounds while retaining each caller's existing error wording."""
    first = 1 if first is None else first
    last = count if last is None else last
    if type(first) is not int or type(last) is not int:
        raise InputError("page range must use integer page numbers" if integer_reason else
                         "page range is outside the document or reversed")
    if not 1 <= first <= last <= count:
        raise InputError("page range is outside the document or reversed")
    return first, last
