"""Native structured messages with the SDK's server-side refusal fallback."""
from __future__ import annotations

from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from interlock import config as settings_config
from interlock.providers import ProviderReply, ReplyError, RetryableError


def complete_json(
    client: Any, model: str, system: str, user: str, schema: type[BaseModel], effort: str | None
) -> ProviderReply:
    """Parse a native message; report refusal and truncation before using its JSON."""
    messages = client.beta.messages
    raw_messages = getattr(messages, "with_raw_response", None)
    parse = raw_messages.parse if raw_messages is not None else messages.parse
    request: dict[str, Any] = {
        "model": model,
        "max_tokens": 16000,
        "system": system,
        "messages": [{"role": "user", "content": user}],
        "output_format": schema,
        "output_config": {"effort": effort or "medium"},
    }
    if not settings_config.private():
        request["betas"] = ["server-side-fallback-2026-07-01"]
        request["fallbacks"] = "default"
    try:
        response = parse(**request)
    except (anthropic.APIConnectionError, TimeoutError, ConnectionError) as exc:
        raise RetryableError(timed_out=isinstance(exc, (anthropic.APITimeoutError, TimeoutError))) from None
    except anthropic.APIStatusError as exc:
        if exc.status_code == 429 or exc.status_code >= 500:
            raise RetryableError(exc.status_code) from None
        raise
    if raw_messages is not None:
        # SDK parse validates even refusal/truncated text; inspect stop metadata first.
        body = response.json()
        raw_usage = body.get("usage", {})
        raw_reply = ProviderReply(
            "".join(block["text"] for block in body.get("content", []) if block["type"] == "text"),
            raw_usage.get("input_tokens", 0) or 0, raw_usage.get("output_tokens", 0) or 0,
        )
        if body.get("stop_reason") == "refusal":
            raw_reply.text = (body.get("stop_details") or {}).get("category") or "unknown"
            raw_reply.refused = True
            return raw_reply
        if body.get("stop_reason") == "max_tokens":
            raise ReplyError("truncated", raw_reply)
        try:
            response = response.parse()
        except ValidationError:
            return raw_reply
    usage = getattr(response, "usage", None)
    reply = ProviderReply("", getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0)
    if response.stop_reason == "refusal":
        reply.text = getattr(getattr(response, "stop_details", None), "category", None) or "unknown"
        reply.refused = True
        return reply
    if response.stop_reason == "max_tokens":
        raise ReplyError("truncated", reply)
    if response.stop_reason not in ("end_turn", "stop_sequence"):
        raise ReplyError("incomplete", reply)
    parsed = response.parsed_output
    if parsed is not None:
        reply.text = parsed.model_dump_json()
    else:
        # Preserve malformed text so the shared validator can request corrected JSON.
        reply.text = "".join(block.text for block in response.content if block.type == "text")
    return reply
