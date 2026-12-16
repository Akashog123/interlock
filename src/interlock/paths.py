"""Document and output boundaries, shared context, and existing name rules."""
from __future__ import annotations

import re
import stat
from contextvars import ContextVar
from pathlib import Path, PureWindowsPath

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
# Offer indexes whose doc or substitute doc leaves the manifest folder. Set only for that project run.
manifest_escapes: ContextVar[frozenset[int]] = ContextVar("manifest_escapes", default=frozenset[int]())


PACKAGE_NAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")  # package names become parts of output file names


class InputError(ValueError):
    """An intentionally plain input error that can be returned to callers."""


def doc_roots() -> list[Path]:
    """The explicit document allowlist from INTERLOCK_ALLOWED_DIRS."""
    return config.allowed_dirs()


def input_roots() -> list[Path]:
    """Configured input roots, independent of the current project."""
    return [config.data_dir().resolve(), *doc_roots()]


# Two leading separators (\\host\share, //host/share, \\?\, \\.\) or the NT prefix \??\ name another machine or a device.
_REMOTE = re.compile(r"[\\/]{2}|[\\/]\?\?[\\/]")


def refused(path: str | Path) -> bool:
    """True for a path refused on its spelling alone, before anything resolves, stats or opens it (K1 R9):
    a UNC or device path, since on Windows touching one opens an SMB connection (and can send the account's
    NTLM hash) before any containment check; a drive-relative "C:name"; and on a non-Windows host, any drive."""
    text = str(path)
    windows = PureWindowsPath(text)
    return docs.foreign_absolute(text) or bool(_REMOTE.match(text)) or bool(windows.drive and not windows.root)


def resolve_doc(doc: str | Path) -> str:
    """Allow bare ids or resolved paths inside the configured and manifest roots."""
    if not isinstance(doc, (str, Path)) or not str(doc).strip():
        raise InputError("document is missing")
    if refused(doc):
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


def within_manifest(doc: object) -> bool:
    """A local manifest's offer or damages file must resolve strictly inside the manifest folder.

    Links are followed before the check, as for the equivalents library. Outside a project run there is
    no manifest folder, and this check does not apply. A bare document id, a path that leaves the folder,
    and a link that leaves it are outside. A lexically refused path is outside and is not resolved.
    """
    root = folder.get()
    if root is None:
        return True
    if not isinstance(doc, (str, Path)) or not str(doc).strip() or refused(doc):
        return False
    base = root.resolve()
    candidate = docs.doc_path(doc)
    # A bare id is read from the data library, not from a file under this folder.
    if (len(candidate.parts) == 1 and not candidate.suffix and str(candidate) not in {".", ".."}
            and not candidate.drive):
        return False
    joined = candidate if candidate.is_absolute() else base / candidate
    try:
        resolved = joined.resolve()
    except (OSError, ValueError):
        return False
    return resolved != base and resolved.is_relative_to(base)


MAX_SIDE_FILE = 1_000_000  # bytes, CSV and JSON side inputs (a 500-row schedule is about 40 kB)
MAX_UPLOAD = 100 * 1024 * 1024  # bytes, one PDF; a 500-page scanned spec is about 60 MB


def _side_path(path: str | Path, missing: str) -> Path:
    if not isinstance(path, (str, Path)) or not str(path).strip():
        raise InputError(missing)
    if refused(path):  # UNC, device or drive-relative: refused before anything touches it
        raise InputError("file outside allowed folders")
    candidate = docs.doc_path(path)
    if str(candidate) == "." or ".." in candidate.parts:
        raise InputError("file outside allowed folders")
    return candidate


def resolve_file(path: str | Path, suffixes: tuple[str, ...], max_bytes: int = MAX_SIDE_FILE,
                 within: Path | None = None) -> Path:
    """Resolve a side input file (schedule CSV, library JSON) inside the allowed folders, or within one
    folder only. Links are followed before the check, so a link out of the folder is refused; the file
    must be a regular file no larger than max_bytes. Containment is checked before existence."""
    candidate = _side_path(path, "file not found")
    current = folder.get()
    base = within if within is not None else (current or Path.cwd())
    joined = candidate if candidate.is_absolute() else base / candidate
    try:
        roots = [within.resolve()] if within is not None else input_roots() + ([current] if current else [])
    except (OSError, ValueError):
        raise InputError("file not found") from None
    # Within one folder, a path that is not even written under it is refused before resolve() opens it.
    if within is not None and not any(joined.is_relative_to(root) for root in (within, *roots)):
        raise InputError("file outside allowed folders")
    try:
        resolved = joined.resolve()
    except (OSError, ValueError):  # a null byte or an unusable name
        raise InputError("file not found") from None
    if not any(resolved != root and resolved.is_relative_to(root) for root in roots):
        raise InputError("file outside allowed folders")
    if candidate.suffix.lower() not in suffixes or resolved.suffix.lower() not in suffixes:
        raise InputError("file must be " + " or ".join(suffixes))
    try:
        info = resolved.stat()
    except (OSError, ValueError):
        raise InputError("file not found") from None
    if not stat.S_ISREG(info.st_mode):
        raise InputError("file not found")
    if info.st_size > max_bytes:
        raise InputError(f"file is larger than {max_bytes} bytes")
    return resolved


def resolve_dir(path: str | Path) -> Path:
    """Resolve a folder (for example a document library) inside the configured and manifest roots."""
    candidate = _side_path(path, "folder not found")
    current = folder.get()
    try:
        resolved = (candidate if candidate.is_absolute() else (current or Path.cwd()) / candidate).resolve()
    except (OSError, ValueError):
        raise InputError("folder not found") from None
    if not inside(resolved, input_roots() + ([current] if current else [])):
        raise InputError("file outside allowed folders")
    if not resolved.is_dir():
        raise InputError("folder not found")
    return resolved


def resolve_out_dir(out_dir: str | Path) -> Path:
    """Tools may write only under the runs folder or an allowed folder (MCP callers pick the path)."""
    outside = "output folder must be inside the runs folder (INTERLOCK_RUNS) or INTERLOCK_ALLOWED_DIRS"
    if refused(out_dir):
        raise InputError(outside)
    roots = [config.runs_dir()]
    roots.extend(config.allowed_dirs())
    try:
        resolved = Path(out_dir).resolve()
    except (OSError, ValueError):  # a null byte or an unusable name: the caller's input, not our error
        raise InputError("output folder is not a valid path") from None
    if not inside(resolved, roots):
        raise InputError(outside)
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
