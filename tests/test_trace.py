"""Every model call in a run's trace names the tool call that made it, across worker threads."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_service import tmp_path as scratch_path

from interlock import llm, service, trace
from interlock.schema import CONFIDENCE  # noqa: F401 - imported so a schema error fails here, not mid-run

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo"
tmp_path = scratch_path


@pytest.fixture
def replay(monkeypatch, tmp_path):
    """The real LLM class, answering only from the recorded demo cache, with parallel workers."""
    monkeypatch.setenv("INTERLOCK_RUNS", str(tmp_path))
    meta = json.loads((DEMO / "recorded_cache" / "RECORDING.json").read_text(encoding="utf-8"))
    for key, value in {"INTERLOCK_OFFLINE": "1", "INTERLOCK_OCR": "0", "INTERLOCK_CACHE": str(DEMO / "recorded_cache"),
                       "INTERLOCK_PROVIDER": meta["provider"], "INTERLOCK_MODEL": meta["model"],
                       "INTERLOCK_EFFORT": meta["effort"], "INTERLOCK_CONCURRENCY": "4",
                       "INTERLOCK_REASONING_EFFORT": ""}.items():
        monkeypatch.setenv(key, value)
    return meta


def lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_demo_run_trace_links_every_model_call_to_its_tool_call(tmp_path, replay):
    summary = service.run_project(DEMO / "project.json", tmp_path / "out")
    assert summary["error"] is None
    path = tmp_path / "out" / "trace.jsonl"
    assert str(path) in summary["paths"]
    records = lines(path)
    tools = {r["run_id"]: r for r in records if r["kind"] == "tool"}
    models = [r for r in records if r["kind"] == "model"]
    assert {r["tool"] for r in tools.values()} >= {"extract_requirements", "check_submittal", "check_interfaces",
                                                   "check_changes", "level_bids", "date_consequence"}
    # "calls" counts model invocations in an offline replay (record_demo.py); "answers" counts unique files,
    # and the substitute check re-reads a document the equivalents step already read (K1 3.8).
    assert len(models) == replay["calls"] and all(r["cached"] for r in models)
    assert all(r["call_id"] in tools for r in models), "a model call lost its tool call (worker thread?)"
    # Each saved output points at its tool record.
    extract = json.loads((tmp_path / "out" / "extract.json").read_text(encoding="utf-8"))
    assert tools[extract["run"]["log_id"]]["tool"] == "extract_requirements"
    assert sum(r["call_id"] == extract["run"]["log_id"] for r in models) >= 1
    # Metadata only: no prompts, no document text.
    text = path.read_text(encoding="utf-8")
    assert "shall" not in text.lower() and '"system"' not in text and '"user"' not in text


def test_rerun_into_the_same_folder_starts_a_fresh_trace(tmp_path, replay):
    service.run_project(DEMO / "project.json", tmp_path / "out")
    first = len(lines(tmp_path / "out" / "trace.jsonl"))
    service.run_project(DEMO / "project.json", tmp_path / "out")
    assert len(lines(tmp_path / "out" / "trace.jsonl")) == first


def test_tool_called_outside_a_run_writes_no_trace_but_still_audits(tmp_path, replay, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = service.extract(str(DEMO / "missing.pdf"))
    assert result.error and trace.sink.get() is None and trace.call.get() is None
    audit = lines(tmp_path / "logs" / "calls.jsonl")[-1]
    assert audit["run_id"] == result.run.log_id and audit["parent_id"] is None


def test_live_model_call_is_traced_with_its_tool_and_redacted(tmp_path, monkeypatch):
    from test_providers import Proposal, client_for, response

    monkeypatch.chdir(tmp_path)
    for key, value in {"INTERLOCK_PROVIDER": "openai", "INTERLOCK_MODEL": "m", "INTERLOCK_API_KEY": "sk-OURS-SECRET",
                       "INTERLOCK_OFFLINE": "0", "INTERLOCK_CACHE": str(tmp_path / "cache")}.items():
        monkeypatch.setenv(key, value)
    sink, call = trace.sink.set(tmp_path / "trace.jsonl"), trace.call.set("tool-1")
    try:
        model = llm.LLM(client=client_for("openai", response("openai")))
        assert model.json("system sk-OURS-SECRET", "user", Proposal) == (Proposal(value=7), None)
    finally:
        trace.sink.reset(sink)
        trace.call.reset(call)
    [row] = lines(tmp_path / "trace.jsonl")
    assert row["kind"] == "model" and row["call_id"] == "tool-1" and row["cached"] is False
    assert row["input_tokens"] == 100 and "sk-OURS-SECRET" not in (tmp_path / "trace.jsonl").read_text(encoding="utf-8")
    assert lines(tmp_path / "logs" / "llm.jsonl")[-1]["call_id"] == "tool-1"
