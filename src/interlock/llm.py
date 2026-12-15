"""Model requests, validated cache replay and nonfatal metadata logging.

One configurable model client; cache replay and errors work without a model."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import math
import os  # noqa: F401 - compatibility: callers inspect llm.os.environ
import socket
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from openai import OpenAI, Timeout
from pydantic import BaseModel, ValidationError

from interlock import config as settings_config
from interlock import trace
from interlock.config import settings as _settings
from interlock.plain import redact
from interlock.providers import (
    ReplyError,
    RetryableError,
    UnsupportedSchemaError,
    anthropic_provider,
    gemini_provider,
    openai_provider,
)
from interlock.schema import RunInfo

CLIENT_TIMEOUT_SECONDS = 600
OFFLINE_MISS = "offline cache miss: no recorded answer for this request"
NO_MODEL = (
    "no model configured: set INTERLOCK_MODEL, INTERLOCK_API_KEY "
    "(INTERLOCK_BASE_URL is optional; see .env.example)"
)


def private_endpoint_error(provider: str, base_url: str | None) -> str | None:
    """Refuse cloud or unknown endpoints when private mode is on; None means allowed."""
    if provider == "gemini":
        return "private mode: the gemini client cannot use a local endpoint"
    host = urlsplit(base_url or "").hostname
    if not host:
        return "private mode: set INTERLOCK_BASE_URL to a model server on this machine or private network"
    try:
        addrs = {
            ipaddress.ip_address(str(a[4][0]).split("%")[0]) for a in socket.getaddrinfo(host, None)
        }
    except (OSError, ValueError):
        return f"private mode: cannot resolve {host}"
    if not addrs or any(not (a.is_loopback or a.is_private or a.is_link_local) for a in addrs):
        return f"private mode: {host} is not a local or private-network address"
    return None


def _price(value: str | None) -> float | None:
    """Unknown or invalid prices cannot produce a credible cost estimate."""
    if value is None:
        return None
    try:
        price = float(value)
        return price if math.isfinite(price) and price >= 0 else None
    except (TypeError, ValueError):
        return None


def _error(exc: Exception) -> str:
    """Describe errors without echoing provider bodies, prompts or credentials."""
    if isinstance(exc, ValidationError):
        details = "; ".join(
            f"{'.'.join(map(str, item['loc'])) or 'response'}: {item['type']}"
            for item in exc.errors(include_input=False, include_url=False)
        )
        return f"invalid model JSON or schema: {details}"
    if isinstance(exc, ReplyError):
        if exc.reason == "declined":
            # SDK refusal categories are bounded; never echo free-form explanations.
            category = exc.reply.text if exc.reply.text in (
                "cyber", "bio", "frontier_llm", "reasoning_extraction", "general_harms"
            ) else "unknown"
            return f"model declined: {category}"
        if exc.reason == "truncated":
            return "output truncated"
        return "model returned no complete JSON text"
    if isinstance(exc, TimeoutError) or getattr(exc, "timed_out", False):
        return "model request timed out"
    if isinstance(exc, ValueError):
        return "model returned no complete JSON text"
    status = getattr(exc, "status_code", getattr(exc, "code", None))
    if isinstance(status, int):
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
            self.settings = settings_config.environment()
            self._config_error = _error(exc)
        self.provider = self.settings.get("INTERLOCK_PROVIDER") or "openai"
        self.model = model if model is not None else self.settings.get("INTERLOCK_MODEL")
        if not self.model and self.provider == "anthropic":
            self.model = "claude-opus-5-5"
        if self.settings.get("INTERLOCK_PRIVATE") == "1":
            self.api_key = self.settings.get("INTERLOCK_API_KEY")
        else:
            self.api_key = self.settings.get("INTERLOCK_API_KEY") or self.settings.get(
                {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}.get(
                    self.provider, ""
                )
            )
        self.effort = self.settings.get("INTERLOCK_EFFORT") or "medium"
        # OpenAI-compatible only, sent as `reasoning_effort` when set; "none" turns off thinking on local models.
        self.reasoning = self.settings.get("INTERLOCK_REASONING_EFFORT") or None
        if self.provider not in ("openai", "anthropic", "gemini"):
            self._config_error = "set INTERLOCK_PROVIDER to openai, anthropic or gemini"
        elif self.provider == "anthropic" and self.effort not in ("low", "medium", "high", "xhigh", "max"):
            self._config_error = "set INTERLOCK_EFFORT to low, medium, high, xhigh or max"
        self.cache_dir = Path(
            cache_dir if cache_dir is not None else self.settings.get("INTERLOCK_CACHE", ".cache/llm")
        )
        self.input_tokens = 0
        self.output_tokens = 0
        self.seconds = 0.0
        self.cache_hits = 0
        self._live_called = False
        self.cost_usd = 0.0
        default_prices = self.provider == "anthropic" and self.model == "claude-opus-5-5"
        self.price_in = _price(self.settings.get("INTERLOCK_PRICE_IN") or ("4.00" if default_prices else None))
        self.price_out = _price(self.settings.get("INTERLOCK_PRICE_OUT") or ("20.00" if default_prices else None))
        self.cost_known = self.price_in is not None and self.price_out is not None
        self.log_id = uuid.uuid4().hex
        self._lock = threading.Lock()  # tools call json() from worker threads
        try:
            self.concurrency = max(1, int(self.settings.get("INTERLOCK_CONCURRENCY") or 4))
        except ValueError:
            self.concurrency = 4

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
            json.dumps([self.provider, self.model, self.effort, system, user, schema_json]
                       + ([self.reasoning] if self.reasoning else []), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        path = self.cache_dir / f"{key}.json"
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            cached_model = schema.model_validate_json(cached["text"])
        except (OSError, ValueError, TypeError, KeyError):
            pass
        else:
            with self._lock:
                self.cache_hits += 1
            self._trace(system, user, cached=True)
            return cached_model, None
        offline = self.settings.get("INTERLOCK_OFFLINE") == "1"
        if offline or not self.model:
            error = OFFLINE_MISS if offline else NO_MODEL
            self._trace(system, user, error=error)
            return None, error
        if self.settings.get("INTERLOCK_PRIVATE") == "1":
            endpoint_error = private_endpoint_error(
                self.provider, self.settings.get("INTERLOCK_BASE_URL") or None
            )
            if endpoint_error:
                self._trace(system, user, error=endpoint_error)
                return None, endpoint_error
        if self.client is None:
            if not self.api_key:
                return None, NO_MODEL
            base_url = self.settings.get("INTERLOCK_BASE_URL") or None
            # Private mode checks only the configured endpoint, so a redirect must not take the prompt elsewhere.
            private = self.settings.get("INTERLOCK_PRIVATE") == "1"
            no_redirects: dict[str, Any] = {}
            if self.provider == "openai":
                from openai import DefaultHttpxClient

                if private:
                    no_redirects["http_client"] = DefaultHttpxClient(follow_redirects=False)
                self.client = OpenAI(api_key=self.api_key, base_url=base_url, max_retries=0,
                                     timeout=Timeout(CLIENT_TIMEOUT_SECONDS, connect=5.0), **no_redirects)
            elif self.provider == "anthropic":
                from anthropic import Anthropic
                from anthropic import DefaultHttpxClient as AnthropicHttpxClient

                if private:
                    no_redirects["http_client"] = AnthropicHttpxClient(follow_redirects=False)
                self.client = Anthropic(api_key=self.api_key, base_url=base_url, max_retries=0,
                                        timeout=Timeout(CLIENT_TIMEOUT_SECONDS, connect=5.0), **no_redirects)
            else:
                from google import genai

                self.client = genai.Client(api_key=self.api_key, http_options={
                    "retry_options": {"attempts": 1}, "timeout": CLIENT_TIMEOUT_SECONDS * 1000,
                })
        complete = {
            "openai": openai_provider.complete_json,
            "anthropic": anthropic_provider.complete_json,
            "gemini": gemini_provider.complete_json,
        }[self.provider]
        invalid = 0
        transient = 0
        while True:
            parsed, entry, exc = self._call(complete, system, user, schema)
            if exc is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
                return parsed, None
            if isinstance(exc, UnsupportedSchemaError):
                complete = openai_provider.complete_json_object
                transient = 0
                continue
            if isinstance(exc, RetryableError):
                transient += 1
                if transient < 3:
                    time.sleep(2 ** (transient - 1))
                    continue
            elif isinstance(exc, (ValidationError, ValueError)) and invalid < max(0, retries):
                invalid += 1
                transient = 0
                user += "\n" + _error(exc) + ". Return corrected JSON."
                continue
            return None, _error(exc)

    def _call(
        self, complete: Any, system: str, user: str, schema: type[BaseModel]
    ) -> tuple[BaseModel | None, dict[str, Any] | None, Exception | None]:
        """Make and log exactly one request, including unsuccessful attempts."""
        started = time.perf_counter()
        tokens_in = tokens_out = 0
        parsed = entry = exc = None
        with self._lock:
            self._live_called = True
        try:
            effort = self.reasoning if self.provider == "openai" else self.effort
            reply = complete(self.client, self.model, system, user, schema, effort)
            tokens_in, tokens_out = reply.input_tokens, reply.output_tokens
            if reply.refused:
                raise ReplyError("declined", reply)
            parsed = schema.model_validate_json(reply.text)
            entry = {"text": reply.text, "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out}}
        except Exception as error:  # noqa: BLE001 - logged and classified by the caller
            exc = error
            if isinstance(error, ReplyError):
                tokens_in, tokens_out = error.reply.input_tokens, error.reply.output_tokens
        elapsed = time.perf_counter() - started
        cost = (
            (tokens_in * self.price_in + tokens_out * self.price_out) / 1_000_000
            if self.cost_known and self.price_in is not None and self.price_out is not None else 0.0
        )
        record = self._record(system, user, tokens_in, tokens_out, elapsed, _error(exc) if exc else None, cost)
        log = (settings_config.logs_dir() / "llm.jsonl")
        line = json.dumps(record, ensure_ascii=False)
        line = redact(line, self.settings, encoded=True)
        with self._lock:
            self.input_tokens += tokens_in
            self.output_tokens += tokens_out
            self.seconds += elapsed
            self.cost_usd += cost
            try:
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open("a", encoding="utf-8") as stream:
                    stream.write(line + "\n")
            except OSError:
                logging.getLogger(__name__).warning("Model audit could not be written", exc_info=True)
        trace.write('{"kind": "model", ' + line[1:])
        return parsed, entry, exc

    def _trace(self, system: str, user: str, cached: bool = False, error: str | None = None) -> None:
        """Trace an answer that made no request: replayed from the cache, or no model configured."""
        trace.record({"kind": "model", **self._record(system, user, 0, 0, 0.0, error, 0.0, cached)})

    def _record(self, system: str, user: str, tokens_in: int, tokens_out: int, elapsed: float,
                error: str | None, cost: float, cached: bool = False) -> dict[str, Any]:
        """Build identical metadata for live, replayed and unavailable model requests."""
        return {
            "time": datetime.now(UTC).isoformat(), "model": self.model, "provider": self.provider,
            "prompt_hash": hashlib.sha256(json.dumps([system, user]).encode("utf-8")).hexdigest(),
            "input_tokens": tokens_in, "output_tokens": tokens_out, "seconds": elapsed,
            "error": error, "cost_usd": cost, "cost_known": self.cost_known,
            "log_id": self.log_id, "call_id": trace.call.get(), "cached": cached,
        }

    def run_info(self, tool: str) -> RunInfo:
        """Snapshot accumulated paid usage; cache replay adds no tokens or cost."""
        return RunInfo(
            tool=tool, model=self.model, input_tokens=self.input_tokens,
            output_tokens=self.output_tokens, cost_usd=self.cost_usd,
            cost_known=self.cost_known or not self._live_called,
            seconds=self.seconds, cache_hits=self.cache_hits, log_id=self.log_id,
        )
