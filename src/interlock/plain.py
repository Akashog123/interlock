"""Screening vocabulary and credential redaction for explanations and logs."""
from __future__ import annotations

import json
import re

from interlock.config import environment, settings

BANNED = re.compile(r"\b(?:unsafe|fails|violation|non-compliant)\b", re.IGNORECASE)

def redact(text: str, values: dict[str, str] | None = None, *, encoded: bool = False) -> str:
    """Remove environment and dotenv credentials, including client snapshot settings."""
    try:
        current = settings()
    except (OSError, UnicodeError):
        current = environment()
    secrets = {value for name, value in (current | (values or {})).items()
               if value and name.endswith(("KEY", "TOKEN", "SECRET"))}
    for value in sorted(secrets, key=len, reverse=True):
        secret = json.dumps(value, ensure_ascii=False)[1:-1] if encoded else value
        text = text.replace(secret, "[redacted]")
    return text

def plain(text: str) -> str:
    """Redact credentials and keep explanations within the screening vocabulary."""
    return BANNED.sub("requires review", redact(text))
