"""Call-time configuration and dotenv loading shared by all entry points."""
from __future__ import annotations

import os
from pathlib import Path


def environment() -> dict[str, str]:
    """Snapshot the real environment for fallback when dotenv cannot be read."""
    return dict(os.environ)


def private() -> bool:
    """True when only local or private-network model endpoints are permitted."""
    try:
        return settings().get("INTERLOCK_PRIVATE") == "1"
    except (OSError, UnicodeError):
        return environment().get("INTERLOCK_PRIVATE") == "1"


def settings() -> dict[str, str]:
    """Read simple dotenv assignments without overriding the real environment."""
    settings: dict[str, str] = {}
    path = Path(".env")
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            name = name.strip()
            if sep and (name.startswith("INTERLOCK_") or name in (
                "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"
            )):
                value = value.strip()
                if value[:1] in ("'", '"') and value.endswith(value[0]):
                    value = value[1:-1]
                else:
                    value = value.split(" #", 1)[0].strip()
                settings[name] = value
    return {**settings, **environment()}


def data_dir() -> Path:
    """Configured data path; docs.DATA remains the document cache test seam."""
    return Path(os.environ.get("INTERLOCK_DATA", "data"))

def runs_dir() -> Path:
    """Root for saved runs, resolved when requested."""
    return Path(os.environ.get("INTERLOCK_RUNS", "runs")).resolve()

def allowed_dirs() -> list[Path]:
    """Additional document and output roots."""
    return [Path(p).resolve() for p in os.environ.get("INTERLOCK_ALLOWED_DIRS", "").split(os.pathsep) if p]

def logs_dir() -> Path:
    """Keep audit logs relative to the caller's working directory."""
    return Path("logs")

def repo_root() -> Path:
    """Checkout root used by CLI and HTTP entry points."""
    return Path(__file__).resolve().parents[2]

def ui_dist() -> Path:
    """Built UI location, with the existing environment override."""
    return Path(os.environ.get("INTERLOCK_UI_DIST", repo_root() / "ui" / "dist"))

def project_concurrency() -> int:
    """Bound project workers, retaining the default for malformed settings."""
    try:
        return max(1, int(os.environ.get("INTERLOCK_PROJECT_CONCURRENCY", "3")))
    except ValueError:
        return 3

def in_container() -> bool:
    """Whether connection instructions describe a container."""
    return os.environ.get("INTERLOCK_IN_CONTAINER") == "1"

def allow(directories: list[str]) -> None:
    """Extend the CLI's allowed roots without changing existing entries."""
    existing = os.environ.get("INTERLOCK_ALLOWED_DIRS", "")
    os.environ["INTERLOCK_ALLOWED_DIRS"] = os.pathsep.join([*filter(None, existing.split(os.pathsep)), *directories])
