"""One native chat-completions request, including local OpenAI-compatible proxies."""
from __future__ import annotations

import json
from typing import Any

from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import BaseModel

from interlock.providers import (
    ProviderReply,
    ReplyError,
    RetryableError,
    UnsupportedSchemaError,
)


def _strict_schema(value: Any) -> Any:
    """Close model objects and require their fields for strict structured output."""
    if isinstance(value, list):
        return [_strict_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    result: dict[str, Any] = {}
    for key, item in value.items():
        if key == "default":
            continue
        if key in ("properties", "$defs", "definitions", "patternProperties"):
            result[key] = {name: _strict_schema(child) for name, child in item.items()}
        else:
            result[key] = _strict_schema(item)
    if result.get("type") == "object" and "properties" in result:
        result["additionalProperties"] = False
        result["required"] = list(result["properties"])
    return result


def complete_json(
    client: Any, model: str, system: str, user: str, schema: type[BaseModel], effort: str | None
) -> ProviderReply:
    """Request strict JSON; let the LLM log and retry a rejected format."""
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "proposal", "schema": _strict_schema(schema.model_json_schema()), "strict": True},
    }
    return _complete(client, model, system, user, schema, response_format, effort)


def complete_json_object(
    client: Any, model: str, system: str, user: str, schema: type[BaseModel], effort: str | None
) -> ProviderReply:
    """Use the older format after a logged schema rejection, without hidden retries."""
    return _complete(client, model, system, user, schema, {"type": "json_object"}, effort)


def _complete(
    client: Any, model: str, system: str, user: str, schema: type[BaseModel], response_format: dict[str, Any],
    effort: str | None = None,
) -> ProviderReply:
    """Translate SDK errors and response fields for one request. `effort` is sent as reasoning_effort only when set."""
    messages = [
        {"role": "system", "content": system + "\nReturn JSON matching this schema:\n"
         + json.dumps(schema.model_json_schema(), sort_keys=True, ensure_ascii=False)},
        {"role": "user", "content": user},
    ]
    try:
        extra = {"reasoning_effort": effort} if effort else {}
        response = client.chat.completions.create(model=model, messages=messages, response_format=response_format, **extra)
    except (APIConnectionError, TimeoutError, ConnectionError) as exc:
        raise RetryableError(timed_out=isinstance(exc, (APITimeoutError, TimeoutError))) from None
    except APIStatusError as exc:
        status = exc.status_code
        if status == 429 or status >= 500:
            raise RetryableError(status) from None
        rejected = status in (400, 422) and any(
            name in str(exc).lower()
            for name in ("json_schema", "json schema", "response_format", "response format", "strict", "structured output")
        )
        if response_format["type"] == "json_schema" and rejected:
            raise UnsupportedSchemaError(status) from None
        raise
    usage = getattr(response, "usage", None)
    reply = ProviderReply("", getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0)
    if not response.choices:
        raise ReplyError("incomplete", reply)
    choice = response.choices[0]
    if getattr(choice.message, "refusal", None):
        reply.text, reply.refused = "unknown", True
        return reply
    if getattr(choice, "finish_reason", "stop") == "length":
        raise ReplyError("truncated", reply)
    if getattr(choice, "finish_reason", "stop") != "stop" or not isinstance(choice.message.content, str):
        raise ReplyError("incomplete", reply)
    reply.text = choice.message.content
    return reply
