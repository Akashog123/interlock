"""One configurable model client; cache replay and errors work without a model."""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from openai import APITimeoutError, OpenAI
from pydantic import BaseModel, ValidationError

from interlock.schema import RunInfo

NO_MODEL = (
    "no model configured: set INTERLOCK_BASE_URL, INTERLOCK_MODEL, "
    "INTERLOCK_API_KEY (see .env.example)"
)


def _settings() -> dict[str, str]:
    """Read simple dotenv assignments without overriding the real environment."""
    settings: dict[str, str] = {}
    path = Path(".env")
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            name = name.strip()
            if sep and name.startswith("INTERLOCK_"):
                value = value.strip()
                if value[:1] in ("'", '"') and value.endswith(value[0]):
                    value = value[1:-1]
                else:
                    value = value.split(" #", 1)[0].strip()
                settings[name] = value
    return {**settings, **os.environ}


def _price(value: str | None) -> float | None:
    """Unknown or invalid prices cannot produce a credible cost estimate."""
    try:
        price = float(value)
        return price if math.isfinite(price) and price >= 0 else None
    except (TypeError, ValueError):
        return None


def _strict_schema(value: Any) -> Any:
    """Close model objects and require their fields for strict structured output."""
    if isinstance(value, list):
        return [_strict_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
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


def _error(exc: Exception) -> str:
    """Describe errors without echoing provider bodies, prompts or credentials."""
    if isinstance(exc, ValidationError):
        details = "; ".join(
            f"{'.'.join(map(str, item['loc'])) or 'response'}: {item['type']}"
            for item in exc.errors(include_input=False, include_url=False)
        )
        return f"invalid model JSON or schema: {details}"
    if isinstance(exc, (APITimeoutError, TimeoutError)):
        return "model request timed out"
    if isinstance(exc, ValueError):
        return "model returned no complete JSON text"
    status = getattr(exc, "status_code", None)
    if status is not None:
        return f"model request error (HTTP {status})"
    return f"model client error ({type(exc).__name__})"


class LLM:
    """Validate model proposals and track only the usage of actual requests."""

    def __init__(
        self, client: Any = None, model: str | None = None, cache_dir: str | Path | None = None
    ) -> None:
        self.client = client
        self._config_error: str | None = None
        try:
            self.settings = _settings()
        except (OSError, UnicodeError) as exc:
            self.settings = dict(os.environ)
            self._config_error = _error(exc)
        self.model = model if model is not None else self.settings.get("INTERLOCK_MODEL")
        self.cache_dir = Path(
            cache_dir if cache_dir is not None else self.settings.get("INTERLOCK_CACHE", ".cache/llm")
        )
        self.input_tokens = 0
        self.output_tokens = 0
        self.seconds = 0.0
        self.cache_hits = 0
        self.cost_usd = 0.0
        self.price_in = _price(self.settings.get("INTERLOCK_PRICE_IN"))
        self.price_out = _price(self.settings.get("INTERLOCK_PRICE_OUT"))
        self.cost_known = self.price_in is not None and self.price_out is not None
        self.log_id = uuid.uuid4().hex

    def json(
        self, system: str, user: str, schema: type[BaseModel], *, retries: int = 1
    ) -> tuple[BaseModel | None, str | None]:
        """Return a validated proposal or a plain error, including cache/storage errors."""
        try:
            return self._json(system, user, schema, retries)
        except Exception as exc:  # noqa: BLE001 - a tool never raises to its caller; the error is returned
            return None, _error(exc)

    def _json(
        self, system: str, user: str, schema: type[BaseModel], retries: int
    ) -> tuple[BaseModel | None, str | None]:
        """Replay before checking credentials; only valid responses enter the cache."""
        if self._config_error:
            return None, self._config_error
        shape = schema.model_json_schema()
        schema_json = json.dumps(shape, sort_keys=True, ensure_ascii=False)
        key = hashlib.sha256(
            json.dumps([self.model, system, user, schema_json], ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        path = self.cache_dir / f"{key}.json"
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            parsed = schema.model_validate_json(cached["text"])
        except (OSError, ValueError, TypeError, KeyError):
            pass
        else:
            self.cache_hits += 1
            return parsed, None
        if self.settings.get("INTERLOCK_OFFLINE") == "1" or not self.model:
            return None, NO_MODEL
        if self.client is None:
            if not self.settings.get("INTERLOCK_API_KEY"):
                return None, NO_MODEL
            self.client = OpenAI(
                api_key=self.settings["INTERLOCK_API_KEY"],
                base_url=self.settings.get("INTERLOCK_BASE_URL") or None,
                max_retries=0,
            )
        messages = [
            {"role": "system", "content": system + "\nReturn JSON matching this schema:\n" + schema_json},
            {"role": "user", "content": user},
        ]
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": "proposal", "schema": _strict_schema(shape), "strict": True},
        }
        invalid = 0
        transient = 0
        while True:
            parsed, entry, exc = self._call(messages, response_format, schema)
            if exc is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
                return parsed, None
            status = getattr(exc, "status_code", None)
            rejected_format = status in (400, 422) and any(
                name in str(exc).lower()
                for name in ("json_schema", "json schema", "response_format", "response format", "strict", "structured output")
            )
            if response_format["type"] == "json_schema" and rejected_format:
                response_format = {"type": "json_object"}
                transient = 0
                continue
            if isinstance(exc, (APITimeoutError, TimeoutError)) or status == 429 or (
                isinstance(status, int) and 500 <= status < 600
            ):
                transient += 1
                if transient < 3:
                    time.sleep(2 ** (transient - 1))
                    continue
            elif isinstance(exc, (ValidationError, ValueError)) and invalid < max(0, retries):
                invalid += 1
                transient = 0
                messages.append({"role": "system", "content": _error(exc) + ". Return corrected JSON."})
                continue
            return None, _error(exc)

    def _call(
        self, messages: list[dict[str, str]], response_format: dict[str, Any], schema: type[BaseModel]
    ) -> tuple[BaseModel | None, dict[str, Any] | None, Exception | None]:
        """Make and log exactly one request, including unsuccessful attempts."""
        started = time.perf_counter()
        tokens_in = tokens_out = 0
        parsed = entry = exc = None
        try:
            response = self.client.chat.completions.create(
                model=self.model, messages=messages, response_format=response_format
            )
            usage = getattr(response, "usage", None)
            tokens_in = getattr(usage, "prompt_tokens", 0) or 0
            tokens_out = getattr(usage, "completion_tokens", 0) or 0
            if not response.choices:
                raise ValueError("model returned no choices")
            choice = response.choices[0]
            text = choice.message.content
            if (
                getattr(choice, "finish_reason", "stop") != "stop"
                or getattr(choice.message, "refusal", None)
                or not isinstance(text, str)
            ):
                raise ValueError("model returned no complete text")
            parsed = schema.model_validate_json(text)
            entry = {"text": text, "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out}}
        except Exception as error:  # noqa: BLE001 - logged and classified by the caller
            exc = error
        elapsed = time.perf_counter() - started
        cost = (
            (tokens_in * self.price_in + tokens_out * self.price_out) / 1_000_000
            if self.cost_known else 0.0
        )
        self.input_tokens += tokens_in
        self.output_tokens += tokens_out
        self.seconds += elapsed
        self.cost_usd += cost
        record = {
            "time": datetime.now(UTC).isoformat(), "model": self.model,
            "prompt_hash": hashlib.sha256(json.dumps(messages).encode("utf-8")).hexdigest(),
            "input_tokens": tokens_in, "output_tokens": tokens_out, "seconds": elapsed,
            "error": _error(exc) if exc else None,
            "cost_usd": cost, "cost_known": self.cost_known, "log_id": self.log_id,
        }
        log = Path("logs/llm.jsonl")
        log.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False)
        secret = self.settings.get("INTERLOCK_API_KEY")
        if secret:
            line = line.replace(json.dumps(secret, ensure_ascii=False)[1:-1], "[redacted]")
        with log.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
        return parsed, entry, exc

    def run_info(self, tool: str) -> RunInfo:
        """Snapshot accumulated paid usage; cache replay adds no tokens or cost."""
        return RunInfo(
            tool=tool, model=self.model, input_tokens=self.input_tokens,
            output_tokens=self.output_tokens, cost_usd=self.cost_usd,
            seconds=self.seconds, cache_hits=self.cache_hits, log_id=self.log_id,
        )
