"""Native SDK shapes and shared LLM behavior, with no network requests."""
from __future__ import annotations

import copy
import json
import os
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import openai
import pytest
from google import genai
from google.genai import errors
from openai import Timeout
from pydantic import BaseModel, ValidationError

from interlock import llm
from interlock.providers import (
    ProviderReply,
    RetryableError,
    anthropic_provider,
    gemini_provider,
    openai_provider,
)

PROVIDERS = ("openai", "anthropic", "gemini")
ANTHROPIC_CLIENT = anthropic.Anthropic


class Proposal(BaseModel):
    value: int


class Outcomes:
    """Record method arguments and return or raise the next inert outcome."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def take(self, **kwargs: Any) -> Any:
        self.calls.append(copy.deepcopy(kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeOpenAI(Outcomes):
    def __init__(self, *outcomes: Any) -> None:
        super().__init__(*outcomes)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, *, model: str, messages: list[dict[str, str]], response_format: dict[str, Any], **extra: Any) -> Any:
        return self.take(model=model, messages=messages, response_format=response_format, **extra)


class FakeAnthropic(Outcomes):
    def __init__(self, *outcomes: Any) -> None:
        super().__init__(*outcomes)
        self.messages = SimpleNamespace(parse=self.parse)
        self.beta = SimpleNamespace(messages=self.messages)

    def parse(
        self, *, model: str, max_tokens: int, system: str, messages: list[dict[str, str]],
        output_format: type[BaseModel], output_config: dict[str, str], betas: list[str], fallbacks: str,
    ) -> Any:
        return self.take(
            model=model, max_tokens=max_tokens, system=system, messages=messages,
            output_format=output_format, output_config=output_config, betas=betas, fallbacks=fallbacks,
        )


class FakeGemini(Outcomes):
    def __init__(self, *outcomes: Any) -> None:
        super().__init__(*outcomes)
        self.models = SimpleNamespace(generate_content=self.generate_content)

    def generate_content(self, *, model: str, contents: str, config: dict[str, Any]) -> Any:
        return self.take(model=model, contents=contents, config=config)


def client_for(provider: str, *outcomes: Any) -> Outcomes:
    return {"openai": FakeOpenAI, "anthropic": FakeAnthropic, "gemini": FakeGemini}[provider](*outcomes)


def response(provider: str, text: str = '{"value":7}') -> Any:
    if provider == "openai":
        return SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=text, refusal=None))],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
        )
    if provider == "anthropic":
        try:
            parsed = Proposal.model_validate_json(text)
        except ValidationError:
            parsed = None
        return SimpleNamespace(
            stop_reason="end_turn", stop_details=None, parsed_output=parsed,
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=100, output_tokens=20),
        )
    return SimpleNamespace(
        text=text, candidates=[SimpleNamespace(finish_reason="STOP")],
        usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=20),
    )


def api_error(provider: str, status: int) -> Exception:
    body = {"error": {"message": "secret-provider-body", "code": status}}
    if provider == "gemini":
        kind = errors.ServerError if status >= 500 else errors.ClientError
        return kind(status, body)
    sdk = openai if provider == "openai" else anthropic
    kind = {429: sdk.RateLimitError, 503: sdk.InternalServerError}.get(status, sdk.APIStatusError)
    return kind(
        "secret-provider-body", response=SimpleNamespace(status_code=status, headers={}, request=SimpleNamespace()),
        body=body,
    )


def transient_error(provider: str, kind: str) -> Exception:
    if kind in ("rate", "server", "status"):
        return api_error(provider, {"rate": 429, "server": 503, "status": 502}[kind])
    if provider == "gemini":
        return httpx2.ReadTimeout("secret-provider-body") if kind == "timeout" else httpx2.ConnectError("secret-provider-body")
    sdk = openai if provider == "openai" else anthropic
    return sdk.APITimeoutError(SimpleNamespace()) if kind == "timeout" else sdk.APIConnectionError(request=SimpleNamespace())


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate settings and guard all constructors against accidental network use."""
    scratch = Path.cwd() / ".cache" / "provider-tests" / uuid.uuid4().hex
    scratch.mkdir(parents=True)
    monkeypatch.chdir(scratch)
    for name in os.environ:
        if name.startswith(("INTERLOCK_", "OPENAI_", "ANTHROPIC_", "GEMINI_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("INTERLOCK_MODEL", "test-model")
    monkeypatch.setenv("INTERLOCK_API_KEY", "test-secret")

    def unexpected_client(**kwargs: Any) -> None:
        raise AssertionError("inject an inert client")

    monkeypatch.setattr(llm, "OpenAI", unexpected_client)
    monkeypatch.setattr(anthropic, "Anthropic", unexpected_client)
    monkeypatch.setattr(genai, "Client", unexpected_client)


def log_rows() -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path("logs/llm.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_success_tokens_and_native_request(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    fake = client_for(provider, response(provider))
    model = llm.LLM(client=fake)
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    info = model.run_info("screen")
    assert (info.input_tokens, info.output_tokens) == (100, 20)
    assert log_rows()[0]["provider"] == provider
    call = fake.calls[0]
    if provider == "openai":
        assert call["response_format"]["type"] == "json_schema"
    elif provider == "anthropic":
        assert call == {
            "model": "test-model", "max_tokens": 16000, "system": "system",
            "messages": [{"role": "user", "content": "user"}], "output_format": Proposal,
            "output_config": {"effort": "medium"}, "betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default",
        }
    else:
        assert call == {"model": "test-model", "contents": "user", "config": {
            "system_instruction": "system", "response_mime_type": "application/json", "response_schema": Proposal,
        }}


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("bad", ["not JSON", "{}", '{"value":"word"}'])
def test_invalid_json_then_retry(provider: str, bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    fake = client_for(provider, response(provider, bad), response(provider))
    model = llm.LLM(client=fake)
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert len(fake.calls) == 2
    assert "Return corrected JSON" in str(fake.calls[1])
    assert model.input_tokens == 200 and model.output_tokens == 40
    assert log_rows()[0]["error"].startswith("invalid model JSON or schema")


@pytest.mark.parametrize("provider", PROVIDERS)
def test_invalid_twice_does_not_cache_and_next_unit_continues(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    fake = client_for(provider, response(provider, "bad"), response(provider, "{}"), response(provider))
    model = llm.LLM(client=fake)
    parsed, error = model.json("system", "page 1", Proposal)
    assert parsed is None and "value: missing" in error
    assert not list(model.cache_dir.glob("*.json"))
    assert model.json("system", "page 2", Proposal) == (Proposal(value=7), None)


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("kind", ["rate", "server", "status", "timeout", "connection"])
@pytest.mark.parametrize("exhausted", [False, True])
def test_retryable_error_backoff(
    provider: str, kind: str, exhausted: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    error = transient_error(provider, kind)
    fake = client_for(provider, *([error] * 3 if exhausted else [error, response(provider)]))
    sleeps: list[int] = []
    monkeypatch.setattr(llm.time, "sleep", sleeps.append)
    parsed, message = llm.LLM(client=fake).json("system", "user", Proposal)
    assert sleeps == ([1, 2] if exhausted else [1])
    assert len(fake.calls) == len(log_rows()) == (3 if exhausted else 2)
    if exhausted:
        assert parsed is None and message
        assert "secret-provider-body" not in message
        if kind == "timeout":
            assert message == "model request timed out"
    else:
        assert (parsed, message) == (Proposal(value=7), None)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_nonretryable_api_error_is_private_plain_string(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    fake = client_for(provider, api_error(provider, 401))
    assert llm.LLM(client=fake).json("system test-secret", "user", Proposal) == (
        None, "model request error (HTTP 401)",
    )
    assert len(fake.calls) == 1
    text = Path("logs/llm.jsonl").read_text(encoding="utf-8")
    assert "test-secret" not in text and "secret-provider-body" not in text


@pytest.mark.parametrize("category", ["cyber", "bio", "frontier_llm", "reasoning_extraction", "general_harms", None, "test-secret"])
def test_anthropic_refusal(category: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", "anthropic")
    result = response("anthropic")
    result.stop_reason = "refusal"
    result.stop_details = SimpleNamespace(category=category, explanation="test-secret")
    fake = FakeAnthropic(result)
    model = llm.LLM(client=fake)
    expected = category if category and category != "test-secret" else "unknown"
    assert model.json("system", "user", Proposal) == (None, f"model declined: {expected}")
    assert len(fake.calls) == 1 and model.output_tokens == 20
    assert not list(model.cache_dir.glob("*.json"))


@pytest.mark.parametrize("provider", PROVIDERS)
def test_truncated_json_is_never_accepted(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    result = response(provider)
    if provider == "openai":
        result.choices[0].finish_reason = "length"
    elif provider == "anthropic":
        result.stop_reason = "max_tokens"
    else:
        result.candidates[0].finish_reason = "MAX_TOKENS"
    fake = client_for(provider, result)
    model = llm.LLM(client=fake)
    assert model.json("system", "user", Proposal) == (None, "output truncated")
    assert len(fake.calls) == 1 and model.input_tokens == 100 and model.output_tokens == 20


def test_provider_separates_cache_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    for provider in PROVIDERS:
        monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
        model = llm.LLM(client=client_for(provider, response(provider)))
        assert model.json("same", "same", Proposal) == (Proposal(value=7), None)
        assert model.cache_hits == 0
        monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
        monkeypatch.delenv("INTERLOCK_API_KEY", raising=False)
        assert llm.LLM().json("same", "same", Proposal) == (Proposal(value=7), None)
        monkeypatch.delenv("INTERLOCK_OFFLINE")
    assert len(list(model.cache_dir.glob("*.json"))) == 3


@pytest.mark.parametrize("provider", ["openai", "gemini"])
@pytest.mark.parametrize("empty", [None, ""])
def test_missing_model_names_setting(provider: str, empty: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    if empty is None:
        monkeypatch.delenv("INTERLOCK_MODEL")
    else:
        monkeypatch.setenv("INTERLOCK_MODEL", empty)
    fake = client_for(provider)
    parsed, error = llm.LLM(client=fake).json("system", "user", Proposal)
    assert parsed is None and "set INTERLOCK_MODEL" in error and not fake.calls


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("primary", [False, True])
def test_native_client_settings_and_key_precedence(
    provider: str, primary: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    monkeypatch.setenv("INTERLOCK_BASE_URL", "http://localhost:8000/v1")
    if not primary:
        monkeypatch.delenv("INTERLOCK_API_KEY")
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(name, name + "-secret")
    fake = client_for(provider, response(provider))
    options: list[dict[str, Any]] = []

    def construct(**kwargs: Any) -> Outcomes:
        options.append(kwargs)
        return fake

    target, name = {"openai": (llm, "OpenAI"), "anthropic": (anthropic, "Anthropic"), "gemini": (genai, "Client")}[provider]
    monkeypatch.setattr(target, name, construct)
    assert llm.LLM().json("system", "user", Proposal) == (Proposal(value=7), None)
    key = "test-secret" if primary else provider.upper() + "_API_KEY-secret"
    expected = {"api_key": key, "base_url": "http://localhost:8000/v1",
                "max_retries": 0, "timeout": Timeout(llm.CLIENT_TIMEOUT_SECONDS, connect=5.0)}
    if provider == "gemini":
        expected = {"api_key": key, "http_options": {
            "retry_options": {"attempts": 1}, "timeout": llm.CLIENT_TIMEOUT_SECONDS * 1000,
        }}
    assert options == [expected]
    assert key not in Path("logs/llm.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize("provider", PROVIDERS)
def test_only_chosen_provider_key_is_used(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    monkeypatch.delenv("INTERLOCK_API_KEY")
    other = "ANTHROPIC_API_KEY" if provider == "openai" else "OPENAI_API_KEY"
    monkeypatch.setenv(other, "other-secret")
    assert llm.LLM().json("system", "user", Proposal) == (None, llm.NO_MODEL)


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_anthropic_default_model_prices_and_effort(effort: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", "anthropic")
    monkeypatch.setenv("INTERLOCK_MODEL", "")
    monkeypatch.setenv("INTERLOCK_EFFORT", effort)
    monkeypatch.setenv("INTERLOCK_PRICE_IN", "")
    monkeypatch.setenv("INTERLOCK_PRICE_OUT", "")
    fake = FakeAnthropic(response("anthropic"))
    model = llm.LLM(client=fake)
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert fake.calls[0]["model"] == "claude-opus-5-5"
    assert fake.calls[0]["output_config"] == {"effort": effort}
    assert model.run_info("screen").cost_usd == pytest.approx(0.0008)
    assert log_rows()[0]["cost_known"] is True


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("prices", [(None, None), ("2.5", "10"), ("0", "0"), ("bad", "10")])
def test_prices_are_explicit_for_other_models(
    provider: str, prices: tuple[str | None, str | None], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    for name, value in zip(("INTERLOCK_PRICE_IN", "INTERLOCK_PRICE_OUT"), prices):
        if value is not None:
            monkeypatch.setenv(name, value)
    model = llm.LLM(client=client_for(provider, response(provider)))
    model.json("system", "user", Proposal)
    known = prices in (("2.5", "10"), ("0", "0"))
    assert model.cost_known is known
    assert model.cost_usd == pytest.approx(0.00045 if prices == ("2.5", "10") else 0)


@pytest.mark.parametrize("name,value", [("INTERLOCK_PROVIDER", "typo"), ("INTERLOCK_EFFORT", "typo")])
def test_invalid_settings_are_plain_errors(name: str, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", "anthropic")
    monkeypatch.setenv(name, value)
    parsed, error = llm.LLM(client=FakeAnthropic()).json("system", "user", Proposal)
    assert parsed is None and name in error and value not in error


def test_provider_key_from_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTERLOCK_API_KEY")
    Path(".env").write_text("INTERLOCK_PROVIDER=gemini\nGEMINI_API_KEY='file-secret'\n", encoding="utf-8")
    assert llm.LLM().api_key == "file-secret"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_fallback_key_is_redacted_from_log_metadata(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    monkeypatch.delenv("INTERLOCK_API_KEY")
    monkeypatch.setenv(provider.upper() + "_API_KEY", 'fallback-"secret"')
    model = llm.LLM(client=client_for(provider, response(provider)), model='fallback-"secret"')
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert log_rows()[0]["model"] == "[redacted]"


def test_anthropic_default_prices_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", "anthropic")
    monkeypatch.delenv("INTERLOCK_MODEL")
    monkeypatch.setenv("INTERLOCK_PRICE_IN", "2")
    monkeypatch.setenv("INTERLOCK_PRICE_OUT", "0")
    model = llm.LLM(client=FakeAnthropic(response("anthropic")))
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert model.cost_usd == pytest.approx(0.0002)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_adapter_returns_shared_reply_and_error_types(provider: str) -> None:
    complete = {"openai": openai_provider.complete_json, "anthropic": anthropic_provider.complete_json,
                "gemini": gemini_provider.complete_json}[provider]
    assert complete(client_for(provider, response(provider)), "model", "system", "user", Proposal, None) == ProviderReply(
        '{"value":7}', 100, 20,
    )
    with pytest.raises(RetryableError):
        complete(client_for(provider, api_error(provider, 429)), "model", "system", "user", Proposal, None)


@pytest.mark.parametrize("stop,text,error", [
    ("end_turn", '{"value":7}', None),
    ("end_turn", "not JSON", "invalid model JSON or schema"),
    ("refusal", "I cannot provide that.", "model declined: cyber"),
    ("max_tokens", '{"value":', "output truncated"),
])
def test_real_anthropic_sdk_preserves_stop_reason_before_parsing(
    stop: str, text: str, error: str | None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the installed parser and wire format with an in-memory HTTP transport."""
    monkeypatch.setenv("INTERLOCK_PROVIDER", "anthropic")
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, json={
            "id": "msg_ours", "type": "message", "role": "assistant", "model": "test-model",
            "content": [{"type": "text", "text": text}], "stop_reason": stop, "stop_sequence": None,
            "stop_details": {"type": "refusal", "category": "cyber"} if stop == "refusal" else None,
            "usage": {"input_tokens": 100, "output_tokens": 20},
        })

    with (
        httpx2.Client(transport=httpx2.MockTransport(handle)) as http,
        ANTHROPIC_CLIENT(api_key="test-secret", max_retries=0, http_client=http) as native,
    ):
        model = llm.LLM(client=native)
        parsed, message = model.json("system", "user", Proposal, retries=0)
    if error is None:
        assert (parsed, message) == (Proposal(value=7), None)
    else:
        assert parsed is None and message.startswith(error)
    assert len(requests) == 1
    assert model.input_tokens == 100 and model.output_tokens == 20
    body = json.loads(requests[0].content)
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["effort"] == "medium" and body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in requests[0].headers["anthropic-beta"]
    assert not {"thinking", "temperature", "top_p", "top_k"} & body.keys()


def test_openai_reasoning_effort_is_sent_only_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", "openai")
    monkeypatch.setenv("INTERLOCK_EFFORT", "medium")  # Anthropic's setting must not leak into OpenAI requests
    fake = client_for("openai", response("openai"), response("openai"))
    llm.LLM(client=fake).json("system", "user", Proposal)
    assert "reasoning_effort" not in fake.calls[0]
    monkeypatch.setenv("INTERLOCK_REASONING_EFFORT", "none")
    model = llm.LLM(client=fake)
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert fake.calls[1]["reasoning_effort"] == "none"  # also a cache miss: the setting is part of the key
