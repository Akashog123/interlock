"""Official MCP clients over memory, stdio and socket-free streamable HTTP."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client._memory import InMemoryTransport
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from test_service import FakeLLM, demo, fake_export, package, page_file, tiny_project
from test_service import tmp_path as scratch_path

from interlock import server, service, trace


def test_cli_unexpected_error_logs_traceback(monkeypatch, caplog, capsys):
    def broken():
        raise RuntimeError("ours-private-cli-detail")
    monkeypatch.setattr(service, "LLM", broken)
    assert server.cli(["models"]) == 2
    assert capsys.readouterr().out == "command error (RuntimeError)\n"
    assert any(record.exc_info for record in caplog.records)


def test_compact_findings_missing_fields_are_validation_errors():
    from typing import get_type_hints

    from pydantic import TypeAdapter, ValidationError
    with pytest.raises(ValidationError, match="page and quote"):
        TypeAdapter(get_type_hints(server.check_changes, include_extras=True)["findings"]).validate_python([{"id": "ours"}])
from interlock.schema import (
    ChangeResult,
    DateRun,
    EquivalentsResult,
    ExtractResult,
    InterfaceRun,
    LeadTimeRun,
    LevelResult,
    SubmittalResult,
)

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
OUTPUTS = {"extract_requirements": ExtractResult, "check_submittal": SubmittalResult,
           "build_package": SubmittalResult, "check_interfaces": InterfaceRun, "find_equivalents": EquivalentsResult,
           "check_changes": ChangeResult, "level_bids": LevelResult, "date_consequence": DateRun,
           "estimate_lead_time": LeadTimeRun, "run_project": dict, "list_documents": dict, "check_documents": dict}
tmp_path = scratch_path


def run_async(coroutine):
    """Exercise the SDK's supported Windows subprocess fallback without named pipes."""
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop_factory) as runner:
        return runner.run(coroutine)


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    fake_export(monkeypatch)


@asynccontextmanager
async def session_for(transport: str, tmp_path: Path):
    """Use installed client transports, without opening a network socket."""
    if transport == "memory":
        async with InMemoryTransport(server.mcp) as streams, ClientSession(*streams) as session:
            await session.initialize()
            yield session
    elif transport == "stdio":
        params = StdioServerParameters(command=PYTHON, args=["-m", "interlock.server", "serve"],
                                       cwd=tmp_path, env=dict(os.environ))
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            yield session
    else:
        # Stateless JSON responses let ASGITransport cover HTTP without network access.
        app = server.mcp.streamable_http_app(stateless_http=True, json_response=True)
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as client,
            streamable_http_client("http://127.0.0.1:8765/mcp", http_client=client) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            yield session


@pytest.mark.parametrize("transport", ["memory", "stdio", "http"])
def test_all_tools_have_schema_and_structured_outputs(tmp_path, transport):
    async def check():
        async with session_for(transport, tmp_path) as session:
            tools = (await session.list_tools()).tools
            assert {tool.name for tool in tools} == set(OUTPUTS)
            assert all(tool.output_schema for tool in tools)
            inputs = {
                "extract_requirements": {"doc": "../x.pdf"},
                "check_submittal": {"requirements": [], "doc": "../x.pdf", "package": "ours", "package_type": "transformer"},
                "build_package": {"doc": "../x.pdf", "package": "ours", "package_type": "transformer"},
                "check_interfaces": {"packages": [], "links": []},
                "find_equivalents": {"requirements": [], "library": "../lib", "package": "ours",
                                     "package_type": "transformer"},
                "check_changes": {"old_doc": "../x.pdf", "new_doc": "../y.pdf"},
                "level_bids": {"requirements": [], "bids": [], "findings_by_bidder": {}},
                "date_consequence": {"items": []},
                "estimate_lead_time": {"package": {"package": "unit", "type": "switchgear", "doc": "../x.pdf"}},
                "run_project": {"manifest_path": "ours_missing_manifest.json", "out_dir": str(tmp_path / "out")},
                "list_documents": {"folder": "../.."},
                "check_documents": {"spec": "../x.pdf", "packages": []},
            }
            for name, arguments in inputs.items():
                reply = await session.call_tool(name, arguments)
                assert not reply.is_error, (name, reply)
                assert isinstance(reply.structured_content, dict), (name, reply)
                output = reply.structured_content
                if name == "run_project":
                    assert output["error"] and output["paths"]
                elif name in {"list_documents", "check_documents"}:
                    assert output["error"] == ("folder outside allowed folders" if name == "list_documents"
                                               else "document outside allowed folders")
                else:
                    model = OUTPUTS[name].model_validate(output)
                    assert model.run.log_id
                    if name in {"extract_requirements", "check_submittal", "build_package", "check_changes"}:
                        assert model.error == "document outside allowed folders"
                    if name == "find_equivalents":
                        assert model.error == "no requirements supplied" and model.candidates == []
    run_async(check())


@pytest.mark.parametrize("route", ["direct", "parent", "symlink"])
def test_mcp_rejects_manifest_outside_roots_before_reading(tmp_path, monkeypatch, route):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    manifest = tiny_project(outside)
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(allowed))
    monkeypatch.setenv("INTERLOCK_RUNS", str(tmp_path / "runs"))
    if route == "parent":
        path = allowed / ".." / outside.name / manifest.name
    elif route == "symlink":
        link = allowed / "linked"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            # A Windows junction has the same directory escape without requiring symlink privileges.
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)], check=True,
                           capture_output=True)
        path = link / manifest.name
    else:
        path = manifest

    read_text = Path.read_text
    reads = []

    def track_manifest_read(self, *args, **kwargs):
        if self.resolve() == manifest.resolve():
            reads.append(self)
        return read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", track_manifest_read)
    token = service._folder.set(outside)
    try:
        result = server.run_project(str(path), str(tmp_path / "runs" / "blocked"))
    finally:
        service._folder.reset(token)
    assert reads == []
    assert result["error"] == "manifest outside allowed folders"


@pytest.mark.parametrize("root", ["data", "allowed"])
def test_mcp_accepts_manifest_in_a_configured_root(tmp_path, monkeypatch, root):
    folder = tmp_path / root
    folder.mkdir()
    manifest = tiny_project(folder)
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path / "allowed"))
    monkeypatch.setenv("INTERLOCK_RUNS", str(tmp_path / "runs"))
    monkeypatch.setattr(service.extraction, "LLM", FakeLLM)
    monkeypatch.setattr(service.submittal, "LLM", FakeLLM)
    monkeypatch.setattr(service, "LLM", FakeLLM)
    result = server.run_project(str(manifest), str(tmp_path / "runs" / "accepted"))
    assert result["error"] is None
    assert result["results"]["award"] is not None


def test_cli_accepts_a_local_manifest_outside_mcp_roots(tmp_path, monkeypatch, capsys):
    manifest = tiny_project(tmp_path)
    monkeypatch.delenv("INTERLOCK_ALLOWED_DIRS")
    monkeypatch.setenv("INTERLOCK_RUNS", str(tmp_path / "runs"))
    monkeypatch.setattr(service.extraction, "LLM", FakeLLM)
    monkeypatch.setattr(service.submittal, "LLM", FakeLLM)
    monkeypatch.setattr(service, "LLM", FakeLLM)
    assert server.cli(["run", str(manifest), "--out", str(tmp_path / "runs" / "local")]) == 0
    assert json.loads(capsys.readouterr().out)["error"] is None


def test_spec_demo_structured_content_validates(tmp_path):
    packages, links = demo(tmp_path)
    async def check():
        async with session_for("memory", tmp_path) as session:
            reply = await session.call_tool("check_interfaces", {
                "packages": [p.model_dump(mode="json") for p in packages],
                "links": [p.model_dump(mode="json") for p in links]})
            assert not reply.is_error
            result = InterfaceRun.model_validate(reply.structured_content)
            assert result.error is None
            assert (result.results[0].result, result.results[0].state) == (69.7, "INVESTIGATE")
            assert result.study_update_request
            assert all(i.cite.verified for r in result.results for i in r.inputs)
    run_async(check())


def test_list_documents_audits_success_and_rejected_folders(tmp_path):
    trace_file = tmp_path / "trace.jsonl"
    token = trace.sink.set(trace_file)
    try:
        listed = server.list_documents(str(tmp_path))
        rejected = server.list_documents(str(tmp_path / "missing"))
    finally:
        trace.sink.reset(token)
    assert listed["error"] is None and listed["documents"] == []
    assert rejected["error"] == "folder not found" and rejected["documents"] == []
    records = [json.loads(line) for line in trace_file.read_text(encoding="utf-8").splitlines()]
    assert [(row["kind"], row["tool"], row["error"]) for row in records] == [
        ("tool", "list_documents", None), ("tool", "list_documents", "folder not found"),
    ]
    assert len({row["run_id"] for row in records if row["run_id"]}) == 2


@pytest.mark.parametrize("transport", ["memory", "stdio", "http"])
def test_changes_draft_survives_mcp_transport(tmp_path, transport):
    before, links = demo(tmp_path)
    replacement = package(tmp_path, "replacement", "transformer", kva=3000, secondary_v=480,
                          impedance_pct=5.5, phases=3, hz=60)
    replacement.package = "source"

    async def check():
        async with session_for(transport, tmp_path) as session:
            tools = await session.list_tools()
            description = next(tool.description for tool in tools.tools if tool.name == "check_changes")
            assert "study_update_request" in description and "draft" in description
            reply = await session.call_tool("check_changes", {
                "old_doc": before[0].doc, "new_doc": replacement.doc,
                "old_packages": [p.model_dump(mode="json") for p in before],
                "new_packages": [p.model_dump(mode="json") for p in [replacement, before[1]]],
                "links": [link.model_dump(mode="json") for link in links], "project": "OURS project"})
            result = ChangeResult.model_validate(reply.structured_content)
            assert not reply.is_error and result.error is None
            assert any(row.state == "INVESTIGATE" for row in result.rerun)
            assert result.study_update_request
            if transport == "stdio":  # subprocess uses the actual shared exporter
                assert "OURS project" in result.study_update_request
                assert "This screen is not a fault study." in result.study_update_request
    run_async(check())


def test_mock_amber_narrates_server_draft_once():
    import mock_amber

    result = ChangeResult(same_document=True, study_update_request="OURS server draft\nOURS final draft line",
                          run=service.RunInfo(tool="check_changes"))
    text = "\n".join(mock_amber.narrate("check_changes", result.model_dump(mode="json")))
    assert text.count("OURS server draft") == 1 and "OURS final draft line" in text
    result.study_update_request = None
    assert "study request:" not in "\n".join(mock_amber.narrate("check_changes", result.model_dump(mode="json")))


def test_exception_does_not_end_session(tmp_path, monkeypatch):
    def broken(*args):
        raise RuntimeError("a provider detail that must not leave the tool")
    monkeypatch.setattr(service.interfaces, "check_interfaces", broken)
    async def check():
        async with session_for("memory", tmp_path) as session:
            reply = await session.call_tool("check_interfaces", {"packages": [], "links": []})
            assert InterfaceRun.model_validate(reply.structured_content).error == "tool error (RuntimeError)"
            next_reply = await session.call_tool("date_consequence", {"items": []})
            assert DateRun.model_validate(next_reply.structured_content).error is None
    run_async(check())


def test_cli_models_does_not_print_key_and_missing_extract_exits_two(tmp_path):
    env = {**os.environ, "INTERLOCK_MODEL": "ours_fake", "INTERLOCK_PROVIDER": "openai",
           "INTERLOCK_API_KEY": "ours_secret_do_not_print"}
    result = subprocess.run([PYTHON, "-m", "interlock.server", "models"], cwd=tmp_path, env=env,
                            text=True, capture_output=True, timeout=40, check=False)
    assert result.returncode == 0
    assert "provider=openai model=ours_fake key_set=yes" in result.stdout
    assert env["INTERLOCK_API_KEY"] not in result.stdout + result.stderr
    result = subprocess.run([PYTHON, "-m", "interlock.server", "extract", "ours_missing"], cwd=tmp_path, env=env,
                            text=True, capture_output=True, timeout=40, check=False)
    assert result.returncode == 2
    assert ExtractResult.model_validate_json(result.stdout).error == "document not found"


def test_cli_serve_options_extract_out_run_and_reverify(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    assert server.cli(["serve"]) == 0
    assert server.cli(["serve", "--http"]) == 0
    assert server.cli(["serve", "--http", "--host", "0.0.0.0", "--port", "9000"]) == 0
    security = calls[2]["transport_security"]
    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == ["localhost:9000", "127.0.0.1:9000", "[::1]:9000"]
    assert security.allowed_origins == ["http://localhost:9000", "http://127.0.0.1:9000", "http://[::1]:9000"]
    assert calls == [{"transport": "stdio"}, {"transport": "streamable-http", "host": "127.0.0.1", "port": 8765,
                                             "transport_security": None},
                     {"transport": "streamable-http", "host": "0.0.0.0", "port": 9000, "transport_security": security}]
    monkeypatch.setattr(service.extraction, "LLM", FakeLLM)
    monkeypatch.setattr(service.submittal, "LLM", FakeLLM)
    monkeypatch.setattr(service, "LLM", FakeLLM)
    doc = page_file(tmp_path, "spec", "Capacity Rating: 500 kVA")
    assert server.cli(["extract", doc, "--pages", "1-1", "--out", str(tmp_path / "extract.json")]) == 0
    assert ExtractResult.model_validate_json((tmp_path / "extract.json").read_text(encoding="utf-8")).requirements
    manifest = tiny_project(tmp_path)
    assert server.cli(["run", str(manifest), "--out", str(tmp_path / "out")]) == 0
    assert server.cli(["reverify", str(tmp_path / "out")]) == 0


@pytest.mark.parametrize("host", ["0.0.0.0", "192.0.2.1", "::"])
def test_http_non_loopback_binds_keep_sdk_protection(host, monkeypatch):
    calls = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    assert server.cli(["serve", "--http", "--host", host]) == 0
    security = calls[0]["transport_security"]
    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == ["localhost:8765", "127.0.0.1:8765", "[::1]:8765"]
    assert security.allowed_origins == ["http://localhost:8765", "http://127.0.0.1:8765", "http://[::1]:8765"]


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1"])
def test_http_loopback_binds_keep_sdk_defaults(host, monkeypatch):
    calls = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: calls.append(kwargs))
    assert server.cli(["serve", "--http", "--host", host]) == 0
    assert calls[0]["transport_security"] is None


def test_ui_cli_passes_bind_host_to_app(tmp_path, monkeypatch):
    import uvicorn
    from starlette.testclient import TestClient

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))
    assert server.cli(["ui", "--host", "ours-host.example", "--port", "9000"]) == 0
    app, options = calls[0]
    assert options == {"host": "ours-host.example", "port": 9000, "log_level": "warning"}
    with TestClient(app, base_url="http://ours-host.example:9000") as client:
        assert client.get("/api/runs").status_code == 200
        assert client.get("/api/runs", headers={"Host": "attacker.example:9000"}).status_code == 403


def test_mock_amber_offline_warm_cache(tmp_path, monkeypatch, capsys):
    """Warm real LLM cache files with fake proposals, then replay in a new MCP process."""
    import mock_amber
    from interlock import llm
    from interlock.providers import ProviderReply

    manifest = tiny_project(tmp_path)
    monkeypatch.setenv("INTERLOCK_PROVIDER", "openai")
    monkeypatch.setenv("INTERLOCK_MODEL", "ours_fake")
    monkeypatch.setenv("INTERLOCK_CACHE", str(tmp_path / "cache"))
    fake = FakeLLM()

    def complete(client, model, system, user, schema, effort):
        result, error = fake.json(system, user, schema)
        assert error is None
        return ProviderReply(json.dumps(result), 0, 0)

    monkeypatch.setattr(llm.openai_provider, "complete_json", complete)
    def warm_model():
        model = llm.LLM(client=object())
        model.settings["INTERLOCK_OFFLINE"] = "0"
        return model
    monkeypatch.setattr(service.extraction, "LLM", warm_model)
    monkeypatch.setattr(service.submittal, "LLM", warm_model)
    monkeypatch.setattr(service, "LLM", warm_model)
    assert service.run_project(manifest, tmp_path / "warm")["error"] is None
    assert list((tmp_path / "cache").glob("*.json"))
    assert run_async(mock_amber.run(manifest)) == 0
    text = capsys.readouterr().out
    for name in ("extract_requirements", "build_package", "check_submittal", "check_interfaces", "check_changes", "date_consequence"):
        assert f"{name}:" in text
    # Offline replay: every step narrated from recorded answers, none missing.
    assert "complies=1" in text and "level_bids: award" in text and "no model configured" not in text


@pytest.mark.parametrize("transport", ["memory", "stdio", "http"])
@pytest.mark.parametrize("compact", [False, True])
def test_change_finding_dict_is_parsed_by_mcp(tmp_path, transport, compact):
    """Both typed Finding JSON and the original quote-reference JSON keep their ids."""
    quote = "The transformer shall have Capacity Rating: 500 kVA."
    old = page_file(tmp_path, "revision_old", quote)
    new = page_file(tmp_path, "revision_new", quote.replace("500", "750"))
    finding = ({"id": "R001", "page": 1, "quote": quote} if compact else {
        "requirement_id": "R001", "doc": old, "verdict": "complies", "confidence": 0.95,
        "reason": "quoted rating", "decided_by": "code",
        "evidence": {"doc": old, "page": 1, "quote": quote, "value": "500", "unit": "kVA"},
    })

    async def check():
        async with session_for(transport, tmp_path) as session:
            reply = await session.call_tool("check_changes", {
                "old_doc": old, "new_doc": new, "findings": [finding]})
            assert not reply.is_error
            result = ChangeResult.model_validate(reply.structured_content)
            assert result.error is None
            assert [(r.id, r.status) for r in result.repointed] == [("R001", "stale")]
            assert result.changes[0].affected_findings == ["R001"]
    run_async(check())


def test_readme_mcp_config_matches_the_ui_and_starts_a_working_server(tmp_path):
    """The exact Claude Desktop / Amber config a judge pastes: same as the UI's card, and it runs."""
    import re
    import shutil

    from interlock import api

    text = (ROOT / "README.md").read_text(encoding="utf-8")
    readme = json.loads(re.search(r'^\{"mcpServers".*\}$', text, re.MULTILINE)[0])
    entry = readme["mcpServers"]["interlock"]
    ui_entry = json.loads(asyncio.run(api.mcp_info(None)).body)["stdio"]["mcpServers"]["interlock"]
    assert entry["command"] == ui_entry["command"]
    assert [str(ROOT) if a == "/path/to/interlock" else a for a in entry["args"]] == ui_entry["args"]
    if shutil.which(entry["command"]) is None:
        pytest.skip("uv is not on PATH")

    async def check():
        args = [str(ROOT) if a == "/path/to/interlock" else a for a in entry["args"]]
        params = StdioServerParameters(command=shutil.which(entry["command"]), args=args, cwd=tmp_path,
                                       env={**os.environ, "INTERLOCK_OFFLINE": "1"})
        async with asyncio.timeout(180), stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            assert {tool.name for tool in (await session.list_tools()).tools} == set(OUTPUTS)
            reply = await session.call_tool("extract_requirements", {"doc": "../outside.pdf"})
            assert not reply.is_error and reply.structured_content["error"] == "document outside allowed folders"
    run_async(check())


def test_level_bids_round_trip_with_adjustments(tmp_path):
    quote = "Installation excluded."
    bids = []
    for name, price in (("a", 100), ("b", 150)):
        doc = page_file(tmp_path, f"bid_{name}", f"Total price: {price} USD. {quote} Installation adder: USD 20.")
        bids.append({"bidder": name, "doc": doc, "price": {"value": price, "unit": "USD", "cite": {
            "doc": doc, "page": 1, "quote": f"Total price: {price} USD."}}})
    bids[0]["adjustments"] = [{"kind": "add_back", "item": "installation", "basis": "firm", "amount": 20,
                               "scope": {"doc": bids[0]["doc"], "page": 1, "quote": quote},
                               "amount_cite": {"doc": bids[0]["doc"], "page": 1, "quote": "Installation adder: USD 20."}}]

    async def check():
        async with session_for("memory", tmp_path) as session:
            reply = await session.call_tool("level_bids", {"requirements": [], "bids": bids, "findings_by_bidder": {}})
            assert not reply.is_error
            award = LevelResult.model_validate(reply.structured_content).award
            assert award is not None
            assert (award.ledger[0].firm, award.ledger[0].known_total, award.ledger[0].unknown_items) == (20, 120, [])
    run_async(check())


def test_find_equivalents_over_mcp_returns_the_sample_states(tmp_path, monkeypatch):
    import test_discovery as sample

    from interlock import docs, submittal
    monkeypatch.setattr(docs, "DATA", tmp_path / "data")
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", os.pathsep.join([str(tmp_path), str(sample.DEMO)]))
    monkeypatch.setattr(submittal, "LLM", sample.PrintedReader)
    arguments = {"requirements": [r.model_dump(mode="json") for r in sample.t1_requirements()],
                 "library": str(sample.LIBRARY), "package": "t1", "package_type": "transformer",
                 "connected": [sample.board(tmp_path).model_dump(mode="json")],
                 "links": [sample.LINK.model_dump(mode="json")], "series_forbidden": True,
                 "exclude_docs": sample.INCUMBENT}

    async def check():
        async with session_for("memory", tmp_path) as session:
            reply = await session.call_tool("find_equivalents", arguments)
            assert not reply.is_error
            return EquivalentsResult.model_validate(reply.structured_content)

    result = run_async(check())
    assert result.error is None and result.verdict == "equivalent_found"
    assert [(c.id, c.state, c.rank) for c in result.candidates] == [
        ("sample_t1_alt_a", "supported", 1), ("sample_t1_alt_b", "falls_short", 2)]
