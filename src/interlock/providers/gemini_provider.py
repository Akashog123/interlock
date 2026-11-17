"""One native google-genai request with JSON schema configuration."""
from __future__ import annotations

from typing import Any

import httpx2
from google.genai import errors
from pydantic import BaseModel

from interlock.providers import ProviderReply, ReplyError, RetryableError


def complete_json(
    client: Any, model: str, system: str, user: str, schema: type[BaseModel], effort: str | None
) -> ProviderReply:
    """Translate native response usage and transport errors without validating proposals."""
    try:
        response = client.models.generate_content(
            model=model, contents=user,
            config={"system_instruction": system, "response_mime_type": "application/json", "response_schema": schema},
        )
    except (TimeoutError, ConnectionError, httpx2.TransportError) as exc:
        raise RetryableError(timed_out=isinstance(exc, (TimeoutError, httpx2.TimeoutException))) from None
    except errors.APIError as exc:
        if exc.code in (408, 429) or exc.code >= 500:
            raise RetryableError(exc.code, timed_out=exc.code == 408) from None
        raise
    usage = getattr(response, "usage_metadata", None)
    reply = ProviderReply("", getattr(usage, "prompt_token_count", 0) or 0, getattr(usage, "candidates_token_count", 0) or 0)
    for candidate in getattr(response, "candidates", None) or []:
        reason = getattr(candidate, "finish_reason", None)
        if reason == "MAX_TOKENS":
            raise ReplyError("truncated", reply)
        if reason not in (None, "STOP"):
            raise ReplyError("incomplete", reply)
    if not isinstance(response.text, str):
        raise ReplyError("incomplete", reply)
    reply.text = response.text
    return reply
