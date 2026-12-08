"""Private mode refuses cloud model endpoints; egress canary proves local-only traffic."""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_llm import FakeClient, Proposal, response

from interlock import extract, llm


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    scratch = Path.cwd() / ".cache" / "private-tests" / uuid.uuid4().hex
    scratch.mkdir(parents=True)
    monkeypatch.chdir(scratch)
    for name in list(os.environ):
        if name.startswith(("INTERLOCK_", "OPENAI_", "ANTHROPIC_", "GEMINI_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("INTERLOCK_MODEL", "test-model")
    monkeypatch.setenv("INTERLOCK_API_KEY", "test-secret")
    monkeypatch.setenv("INTERLOCK_PRIVATE", "1")
    monkeypatch.setenv("INTERLOCK_OFFLINE", "0")

    def unexpected_client(**kwargs: Any) -> None:
        raise AssertionError("OpenAI must not be constructed without an explicit test stub")

    monkeypatch.setattr(llm, "OpenAI", unexpected_client)


def _public_addrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 0))]


def _private_addrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.18.0.2", 0))]


@pytest.mark.parametrize("base_url", ["", "https://api.openai.com/v1", "https://openrouter.ai/api/v1"])
def test_private_refuses_public_endpoint(base_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_BASE_URL", base_url)
    monkeypatch.setattr(socket, "getaddrinfo", _public_addrinfo)
    constructed: list[Any] = []

    def trap(**kwargs: Any) -> FakeClient:
        constructed.append(kwargs)
        return FakeClient(response())

    monkeypatch.setattr(llm, "OpenAI", trap)
    parsed, message = llm.LLM().json("system", "user", Proposal)
    assert parsed is None and message and message.startswith("private mode:")
    assert not constructed


def test_private_refuses_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_PROVIDER", "gemini")
    monkeypatch.setenv("INTERLOCK_BASE_URL", "http://127.0.0.1:11434/v1")
    constructed: list[Any] = []

    def trap(**kwargs: Any) -> None:
        constructed.append(kwargs)
        pytest.fail("genai.Client must not be constructed")

    import sys
    from types import ModuleType

    fake_genai = ModuleType("google.genai")
    fake_genai.Client = trap  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    monkeypatch.setitem(sys.modules, "google", SimpleNamespace(genai=fake_genai))
    parsed, message = llm.LLM().json("system", "user", Proposal)
    assert parsed is None and "gemini client cannot use a local endpoint" in (message or "")
    assert not constructed


@pytest.mark.parametrize(
    "base_url",
    [
        "http://127.0.0.1:11434/v1",
        "http://localhost:11434/v1",
        "http://[::1]:11434/v1",
        "http://ollama:11434/v1",
    ],
)
def test_private_allows_local(base_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_BASE_URL", base_url)
    monkeypatch.setattr(socket, "getaddrinfo", _private_addrinfo)
    built: list[dict[str, Any]] = []

    def capture(**kwargs: Any) -> FakeClient:
        built.append(kwargs)
        return FakeClient(response())

    monkeypatch.setattr(llm, "OpenAI", capture)
    assert llm.LLM().json("system", "user", Proposal) == (Proposal(value=7), None)
    assert built and built[0]["base_url"] == base_url


def test_private_mixed_resolution_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_BASE_URL", "http://split.example/v1")

    def mixed(host: str, port: Any, *args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", mixed)
    parsed, message = llm.LLM(client=FakeClient(response())).json("system", "user", Proposal)
    assert parsed is None and "not a local or private-network address" in (message or "")


def test_private_replays_cache_without_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERLOCK_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setattr(socket, "getaddrinfo", _private_addrinfo)
    seeded = llm.LLM(client=FakeClient(response()))
    assert seeded.json("system", "user", Proposal) == (Proposal(value=7), None)
    monkeypatch.delenv("INTERLOCK_BASE_URL", raising=False)
    monkeypatch.delenv("INTERLOCK_API_KEY")
    replay = llm.LLM()
    assert replay.json("system", "user", Proposal) == (Proposal(value=7), None)
    assert replay.cache_hits == 1
    assert replay.client is None


def test_private_ignores_cloud_key_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTERLOCK_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "cloud-secret")
    monkeypatch.delenv("INTERLOCK_BASE_URL", raising=False)
    constructed: list[Any] = []

    def trap(**kwargs: Any) -> FakeClient:
        constructed.append(kwargs)
        return FakeClient(response())

    monkeypatch.setattr(llm, "OpenAI", trap)
    parsed, message = llm.LLM().json("system", "user", Proposal)
    assert parsed is None and message
    assert message == llm.NO_MODEL or message.startswith("private mode:")
    assert not constructed


class _StubHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args: Any) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        units = json.loads(payload["messages"][1]["content"])["units"]
        reply = {
            "units": [
                {"id": item["id"], "requirements": [], "category": "informational"} for item in units
            ]
        }
        body = json.dumps(
            {
                "choices": [
                    {
                        "message": {"content": json.dumps(reply)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10},
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _document(page: str) -> str:
    path = Path("ours_spec_input.json")
    path.write_text(json.dumps([page]), encoding="utf-8")
    return str(path)


def test_private_project_run_makes_no_public_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    from openai import OpenAI

    monkeypatch.setattr(llm, "OpenAI", OpenAI)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1"
    monkeypatch.setenv("INTERLOCK_BASE_URL", base)
    monkeypatch.setenv("INTERLOCK_CONCURRENCY", "1")
    monkeypatch.setenv("INTERLOCK_CACHE", str(Path.cwd() / "cache"))
    connections: list[str] = []
    public_hosts: list[str] = []
    real_connect = socket.socket.connect
    real_create_connection = socket.create_connection

    def record_host(host: str) -> None:
        connections.append(host)
        ip = ipaddress.ip_address(host)
        if not (ip.is_loopback or ip.is_private or ip.is_link_local):
            public_hosts.append(host)
            raise OSError(f"egress blocked to {host}")

    def guarded_connect(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else address
        record_host(str(host))
        return real_connect(self, address)

    def guarded_create_connection(address: Any, *args: Any, **kwargs: Any) -> socket.socket:
        host = address[0] if isinstance(address, tuple) else address
        record_host(str(host))
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "create_connection", guarded_create_connection)
    real_getaddrinfo = socket.getaddrinfo

    def local_getaddrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> list[tuple[Any, ...]]:
        record_host(host if host.replace(".", "").isdigit() or ":" in host else "127.0.0.1")
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_getaddrinfo)
    text = "Provide copper windings suitable for the specified transformer service."
    result = extract.extract_requirements(_document(text))
    server.shutdown()
    assert connections
    assert all(
        ipaddress.ip_address(host).is_loopback for host in connections
    ), connections
    assert not public_hosts
    assert result.error is None

    monkeypatch.setenv("INTERLOCK_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setattr(socket, "getaddrinfo", _public_addrinfo)
    connections.clear()
    public_hosts.clear()
    blocked = extract.extract_requirements(
        _document(text + " Second document must miss the recorded cache.")
    )
    assert "private mode" in (blocked.error or "")
    assert not connections

@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_private_does_not_follow_redirects(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A local endpoint that answers 307 cannot forward the prompt: the redirect target gets nothing."""
    from openai import OpenAI

    monkeypatch.setattr(llm, "OpenAI", OpenAI)
    hits: list[str] = []

    class Target(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server API
            hits.append(self.path)
            self.send_response(500)
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    where = f"http://127.0.0.1:{target.server_address[1]}"

    class Redirect(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server API
            self.send_response(307)
            self.send_header("Location", where + self.path)
            self.end_headers()

        def log_message(self, *args: Any) -> None:
            pass

    redirect = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    for server in (target, redirect):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("INTERLOCK_PROVIDER", provider)
    monkeypatch.setenv("INTERLOCK_BASE_URL", f"http://127.0.0.1:{redirect.server_address[1]}/v1")
    monkeypatch.setenv("INTERLOCK_CACHE", str(Path.cwd() / "cache"))
    try:
        parsed, message = llm.LLM().json("system", "user", Proposal)
    finally:
        redirect.shutdown()
        target.shutdown()
    assert parsed is None and message
    assert hits == []
