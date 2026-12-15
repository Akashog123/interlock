"""Exercise the model-client edge cases without a socket or a real credential."""
from __future__ import annotations

import copy
import json
import os
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from openai import (
    APITimeoutError,
    BadRequestError,
    InternalServerError,
    RateLimitError,
    Timeout,
    UnprocessableEntityError,
)
from pydantic import BaseModel, Field

from interlock import llm
from interlock.schema import RunInfo


class Proposal(BaseModel):
    value: int


def test_log_write_error_keeps_paid_answer_and_cache(monkeypatch, caplog):
    fake = FakeClient(response())
    model = llm.LLM(client=fake)
    Path("logs").write_text("ours file blocks log directory", encoding="utf-8")
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert list(model.cache_dir.glob("*.json"))
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert len(fake.calls) == 1
    assert "Model audit could not be written" in caplog.text


class PositiveProposal(BaseModel):
    value: int = Field(gt=0)


class FakeClient:
    """Match the SDK's chat.completions.create interface and record each call."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(copy.deepcopy(kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def response(text: str | None = '{"value": 7}', *, finish: str = "stop") -> Any:
    """Return the same response attributes the installed SDK exposes."""
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish)],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
    )


def api_error(status: int, message: str = "request error") -> Exception:
    """Use real SDK exceptions with inert request/response objects."""
    kind = {400: BadRequestError, 422: UnprocessableEntityError, 429: RateLimitError, 503: InternalServerError}[status]
    return kind(
        message,
        response=SimpleNamespace(status_code=status, headers={}, request=SimpleNamespace()),
        body=None,
    )


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate settings and artifacts; unexpected SDK construction cannot use a network."""
    # Inherit workspace permissions; private Windows temp directories exclude the sandbox token.
    scratch = Path.cwd() / ".cache" / "llm-tests" / uuid.uuid4().hex
    scratch.mkdir(parents=True)
    monkeypatch.chdir(scratch)
    for name in os.environ:
        if name.startswith(("INTERLOCK_", "OPENAI_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("INTERLOCK_MODEL", "test-model")
    monkeypatch.setenv("INTERLOCK_API_KEY", "test-secret")

    def unexpected_client(**kwargs: Any) -> None:
        raise AssertionError("use an injected client in offline tests")

    monkeypatch.setattr(llm, "OpenAI", unexpected_client)


def logs() -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path("logs/llm.jsonl").read_text(encoding="utf-8").splitlines()]


def test_cache_miss_then_hit() -> None:
    fake = FakeClient(response())
    model = llm.LLM(client=fake)
    assert model.cache_dir == Path(".cache/llm")
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert len(fake.calls) == 1
    assert model.cache_hits == 1
    assert len(logs()) == 1
    cached = json.loads(next(model.cache_dir.glob("*.json")).read_text(encoding="utf-8"))
    assert cached == {"text": '{"value": 7}', "usage": {"prompt_tokens": 100, "completion_tokens": 20}}
    assert len(next(model.cache_dir.glob("*.json")).stem) == 64


def test_no_key_replays_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    model = llm.LLM(client=FakeClient(response()))
    model.json("system", "user", Proposal)
    monkeypatch.delenv("INTERLOCK_API_KEY")
    replay = llm.LLM()
    assert replay.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert replay.run_info("screen").cache_hits == 1
    assert replay.run_info("screen").input_tokens == 0
    assert replay.run_info("screen").cost_usd == 0
    assert replay.run_info("screen").cost_known is True
    assert replay.client is None
    assert len(logs()) == 1


@pytest.mark.parametrize("change", ["model", "system", "user", "schema"])
def test_cache_key_includes_all_inputs(change: str) -> None:
    fake = FakeClient(response(), response())
    first = llm.LLM(client=fake)
    first.json("system", "user", Proposal)
    second = llm.LLM(client=fake, model="other-model" if change == "model" else None)
    parsed, error = second.json(
        "other-system" if change == "system" else "system",
        "other-user" if change == "user" else "user",
        PositiveProposal if change == "schema" else Proposal,
    )
    assert parsed.value == 7 and error is None
    assert len(fake.calls) == 2
    assert len(list(second.cache_dir.glob("*.json"))) == 2


@pytest.mark.parametrize("bad", ["not JSON", '{"value": "word"}', "{}"])
def test_invalid_json_or_schema_then_valid(bad: str) -> None:
    fake = FakeClient(response(bad), response())
    model = llm.LLM(client=fake)
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert len(fake.calls) == 2
    assert len(fake.calls[0]["messages"]) == 2
    assert "invalid model JSON or schema" in fake.calls[1]["messages"][-1]["content"]
    assert logs()[0]["error"].startswith("invalid model JSON or schema")
    assert logs()[1]["error"] is None
    assert logs()[0]["prompt_hash"] != logs()[1]["prompt_hash"]
    assert model.run_info("screen").input_tokens == 200


def test_invalid_twice_returns_error_and_next_unit_continues() -> None:
    fake = FakeClient(response("bad"), response("{}"), response())
    model = llm.LLM(client=fake)
    parsed, error = model.json("system", "page 1", Proposal)
    assert parsed is None
    assert "value: missing" in error
    assert len(fake.calls) == 2
    assert not list(model.cache_dir.glob("*.json"))
    assert model.json("system", "page 2", Proposal) == (Proposal(value=7), None)


@pytest.mark.parametrize("retries, calls", [(0, 1), (-1, 1), (2, 3)])
def test_validation_retry_argument(retries: int, calls: int) -> None:
    fake = FakeClient(*(response("bad") for _ in range(calls)))
    parsed, error = llm.LLM(client=fake).json("system", "user", Proposal, retries=retries)
    assert parsed is None and error
    assert len(fake.calls) == calls


@pytest.mark.parametrize("kind", ["rate", "timeout", "server"])
@pytest.mark.parametrize("exhausted", [False, True])
def test_transient_backoff(kind: str, exhausted: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    error = APITimeoutError(SimpleNamespace()) if kind == "timeout" else api_error(429 if kind == "rate" else 503)
    fake = FakeClient(*([error] * 3 if exhausted else [error, response()]))
    sleeps: list[int] = []
    monkeypatch.setattr(llm.time, "sleep", sleeps.append)
    model = llm.LLM(client=fake)
    parsed, message = model.json("system", "user", Proposal)
    assert sleeps == ([1, 2] if exhausted else [1])
    assert len(fake.calls) == (3 if exhausted else 2)
    assert len(logs()) == len(fake.calls)
    if exhausted:
        assert parsed is None and message
        assert all(row["error"] for row in logs())
    else:
        assert parsed == Proposal(value=7) and message is None


@pytest.mark.parametrize("status, message", [
    (400, "response_format json_schema not supported"),
    (422, "JSON schema not supported"),
    (400, "structured output unsupported"),
])
def test_json_schema_rejected_falls_back_without_using_validation_retry(status: int, message: str) -> None:
    fake = FakeClient(api_error(status, message), response())
    model = llm.LLM(client=fake)
    assert model.json("system", "user", Proposal, retries=0) == (Proposal(value=7), None)
    fmt = fake.calls[0]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"]["additionalProperties"] is False
    assert fake.calls[1]["response_format"] == {"type": "json_object"}
    assert json.dumps(Proposal.model_json_schema(), sort_keys=True) in fake.calls[1]["messages"][0]["content"]
    assert len(logs()) == 2


def test_corrected_request_has_its_own_transport_retry_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    error = api_error(429)
    fake = FakeClient(error, response("bad"), error, error, response())
    sleeps: list[int] = []
    monkeypatch.setattr(llm.time, "sleep", sleeps.append)
    assert llm.LLM(client=fake).json("system", "user", Proposal) == (Proposal(value=7), None)
    assert sleeps == [1, 1, 2]
    assert len(fake.calls) == 5


def test_fallback_still_validates_and_retries() -> None:
    fake = FakeClient(api_error(400, "json_schema unsupported"), response("{}"), response())
    assert llm.LLM(client=fake).json("system", "user", Proposal) == (Proposal(value=7), None)
    assert [call["response_format"]["type"] for call in fake.calls] == ["json_schema", "json_object", "json_object"]


def test_other_bad_request_does_not_fall_back() -> None:
    fake = FakeClient(api_error(400, "unknown model"))
    parsed, error = llm.LLM(client=fake).json("system", "user", Proposal)
    assert parsed is None and error == "model request error (HTTP 400)"
    assert len(fake.calls) == 1


def test_strict_schema_handles_nested_defaults_and_field_named_default() -> None:
    class Child(BaseModel):
        default: int = 2

    class Parent(BaseModel):
        children: list[Child]
        note: str | None = None

    fake = FakeClient(response('{"children": [{"default": 2}], "note": null}'))
    parsed, error = llm.LLM(client=fake).json("system", "user", Parent)
    assert parsed is not None and error is None
    shape = fake.calls[0]["response_format"]["json_schema"]["schema"]
    assert shape["required"] == ["children", "note"]
    child = shape["$defs"]["Child"]
    assert child["properties"]["default"]["type"] == "integer"
    assert child["required"] == ["default"]
    assert child["additionalProperties"] is False
    assert "default" not in shape["properties"]["note"]


@pytest.mark.parametrize("missing", ["INTERLOCK_API_KEY", "INTERLOCK_MODEL"])
def test_missing_configuration_returns_exact_plain_error(missing: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(missing)
    assert llm.LLM().json("system", "user", Proposal) == (None, llm.NO_MODEL)
    assert not Path("logs").exists()


def test_offline_miss_prefix_for_replay_demo() -> None:
    assert llm.OFFLINE_MISS.startswith("offline cache miss")


def test_offline_miss_never_calls_configured_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    fake = FakeClient()
    assert llm.LLM(client=fake).json("system", "user", Proposal) == (None, llm.OFFLINE_MISS)
    assert not fake.calls
    assert not Path("logs").exists()


def test_offline_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    llm.LLM(client=FakeClient(response())).json("system", "user", Proposal)
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    monkeypatch.delenv("INTERLOCK_API_KEY")
    fake = FakeClient()
    replay = llm.LLM(client=fake)
    assert replay.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert replay.cache_hits == 1 and not fake.calls
    assert replay.run_info("screen").cost_known is True


def test_dotenv_environment_and_constructor_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTERLOCK_API_KEY")
    Path(".env").write_text(
        '# comment\nignored line\nINTERLOCK_MODEL = "file-model"\n'
        "INTERLOCK_API_KEY='file-secret'\nINTERLOCK_BASE_URL=http://localhost:9000/v1\n"
        "INTERLOCK_CACHE=file-cache # comment\nINTERLOCK_PRICE_IN=2.5\nINTERLOCK_PRICE_OUT=10\n",
        encoding="utf-8",
    )
    fake = FakeClient(response(), response())
    options: list[dict[str, Any]] = []

    def create_client(**kwargs: Any) -> FakeClient:
        options.append(kwargs)
        return fake

    monkeypatch.setattr(llm, "OpenAI", create_client)
    model = llm.LLM()
    assert model.model == "test-model"
    assert model.cache_dir == Path("file-cache")
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert options == [{"api_key": "file-secret", "base_url": "http://localhost:9000/v1",
                        "max_retries": 0, "timeout": Timeout(llm.CLIENT_TIMEOUT_SECONDS, connect=5.0)}]
    assert model.run_info("screen").cost_usd == pytest.approx(0.00045)
    explicit = llm.LLM(client=fake, model="explicit-model", cache_dir=Path("explicit-cache"))
    assert explicit.model == "explicit-model" and explicit.cache_dir == Path("explicit-cache")
    monkeypatch.setenv("INTERLOCK_API_KEY", "")
    assert llm.LLM().json("system", "other-user", Proposal) == (None, llm.NO_MODEL)
    monkeypatch.delenv("INTERLOCK_MODEL")
    assert llm.LLM().model == "file-model"


def test_accumulated_cost_seconds_and_run_info(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PRICE_IN", "2.5")
    monkeypatch.setenv("INTERLOCK_PRICE_OUT", "10")
    times = iter([1.0, 1.25, 2.0, 2.5])
    monkeypatch.setattr(llm.time, "perf_counter", lambda: next(times))
    model = llm.LLM(client=FakeClient(response("bad"), response()))
    model.json("system", "user", Proposal)
    model.json("system", "user", Proposal)
    info = model.run_info("screen")
    assert isinstance(info, RunInfo)
    assert info.tool == "screen" and info.model == "test-model"
    assert (info.input_tokens, info.output_tokens, info.cache_hits) == (200, 40, 1)
    assert info.cost_usd == pytest.approx(0.0009)
    assert info.cost_known is True
    assert info.seconds == pytest.approx(0.75)
    assert all(row["cost_known"] is True and row["log_id"] == info.log_id for row in logs())
    assert sum(row["cost_usd"] for row in logs()) == pytest.approx(info.cost_usd)
    assert model.run_info("other").tool == "other" and info.tool == "screen"


@pytest.mark.parametrize("price_in, price_out", [(None, None), ("1", None), ("bad", "1"), ("nan", "1"), ("1", "inf"), ("-1", "2")])
def test_unknown_price_is_zero_and_marked_unknown(
    price_in: str | None, price_out: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    if price_in is not None:
        monkeypatch.setenv("INTERLOCK_PRICE_IN", price_in)
    if price_out is not None:
        monkeypatch.setenv("INTERLOCK_PRICE_OUT", price_out)
    model = llm.LLM(client=FakeClient(response()))
    model.json("system", "user", Proposal)
    assert model.run_info("screen").cost_usd == 0
    assert model.run_info("screen").cost_known is False
    assert logs()[0]["cost_known"] is False and logs()[0]["cost_usd"] == 0


def test_zero_prices_are_known(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PRICE_IN", "0")
    monkeypatch.setenv("INTERLOCK_PRICE_OUT", "0")
    model = llm.LLM(client=FakeClient(response()))
    model.json("system", "user", Proposal)
    assert model.run_info("screen").cost_known is True
    assert logs()[0]["cost_known"] is True


def test_no_call_has_known_zero_cost() -> None:
    info = llm.LLM().run_info("screen")
    assert info.cost_known is True and info.cost_usd == 0


@pytest.mark.parametrize("outcome", ["no_usage", "error"])
def test_live_call_without_tokens_still_has_unknown_cost(outcome) -> None:
    reply = response()
    reply.usage = None
    fake = FakeClient(reply if outcome == "no_usage" else api_error(400))
    model = llm.LLM(client=fake)
    model.json("system", "user", Proposal)
    info = model.run_info("screen")
    assert info.input_tokens == info.output_tokens == 0
    assert info.cost_usd == 0 and info.cost_known is False


def test_cache_hit_does_not_erase_unknown_live_cost() -> None:
    model = llm.LLM(client=FakeClient(response()))
    model.json("system", "user", Proposal)
    model.json("system", "user", Proposal)
    info = model.run_info("screen")
    assert info.cache_hits == 1 and info.cost_known is False


def test_key_and_provider_body_never_written_to_log() -> None:
    fake = FakeClient(api_error(400, "credential test-secret was rejected"), response('{"value": "test-secret"}'))
    model = llm.LLM(client=fake)
    assert model.json("system test-secret", "user", Proposal)[0] is None
    parsed, error = model.json("system", "user test-secret", Proposal, retries=0)
    assert parsed is None and "test-secret" not in error
    text = Path("logs/llm.jsonl").read_text(encoding="utf-8")
    assert "test-secret" not in text
    assert "credential" not in text
    for row in logs():
        assert {"time", "model", "prompt_hash", "input_tokens", "output_tokens", "seconds", "error"} <= row.keys()
        assert len(row["prompt_hash"]) == 64


@pytest.mark.parametrize("kind", ["empty", "none", "length", "refusal"])
def test_incomplete_or_refused_response_returns_error(kind: str) -> None:
    result = response(None if kind == "none" else '{"value":7}', finish="length" if kind == "length" else "stop")
    if kind == "empty":
        result.choices = []
    if kind == "refusal":
        result.choices[0].message.refusal = "cannot answer"
    parsed, error = llm.LLM(client=FakeClient(result)).json("system", "user", Proposal, retries=0)
    assert parsed is None and error


def test_optional_usage_is_zero() -> None:
    result = response()
    result.usage = None
    model = llm.LLM(client=FakeClient(result))
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert model.run_info("screen").input_tokens == model.run_info("screen").output_tokens == 0


def test_corrupt_cache_is_a_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeClient(response(), response())
    model = llm.LLM(client=fake)
    model.json("system", "user", Proposal)
    path = next(model.cache_dir.glob("*.json"))
    path.write_text("corrupt", encoding="utf-8")
    assert model.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert len(fake.calls) == 2 and model.cache_hits == 0
    path.write_text('{"text":"{}"}', encoding="utf-8")
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    assert llm.LLM().json("system", "user", Proposal) == (None, llm.OFFLINE_MISS)


@pytest.mark.parametrize("blocked", ["cache", "dotenv"])
def test_storage_errors_are_plain_errors(blocked: str) -> None:
    if blocked == "dotenv":
        Path(".env").mkdir()
    else:
        Path("logs" if blocked == "logs" else "blocked-cache").write_text("file", encoding="utf-8")
    model = llm.LLM(client=FakeClient(response()), cache_dir="blocked-cache" if blocked == "cache" else None)
    parsed, error = model.json("system", "user", Proposal)
    assert parsed is None and error


def test_client_initialization_error_is_plain(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_client(**kwargs: Any) -> None:
        raise ValueError("test-secret must stay private")

    monkeypatch.setattr(llm, "OpenAI", broken_client)
    parsed, error = llm.LLM().json("system", "user", Proposal)
    assert parsed is None and error and "test-secret" not in error
