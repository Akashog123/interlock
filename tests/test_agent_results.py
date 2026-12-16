"""An MCP caller with no file access can act on a run from run_project's reply alone."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client._memory import InMemoryTransport
from test_server import OUTPUTS, run_async
from test_service import tmp_path as scratch_path

from interlock import review, server, service
from interlock.runs import load_run

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo"
EVIDENCE = ROOT / "eval" / "evidence" / "ebmud_after_fixes"
tmp_path = scratch_path


@pytest.fixture
def replay(monkeypatch, tmp_path):
    """The real model class, answering only from the recorded demo cache."""
    monkeypatch.setenv("INTERLOCK_RUNS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(DEMO))
    meta = json.loads((DEMO / "recorded_cache" / "RECORDING.json").read_text(encoding="utf-8"))
    for key, value in {"INTERLOCK_OFFLINE": "1", "INTERLOCK_OCR": "0", "INTERLOCK_CACHE": str(DEMO / "recorded_cache"),
                       "INTERLOCK_PROVIDER": meta["provider"], "INTERLOCK_MODEL": meta["model"],
                       "INTERLOCK_EFFORT": meta["effort"], "INTERLOCK_REASONING_EFFORT": ""}.items():
        monkeypatch.setenv(key, value)


def call_run_project(out: Path) -> dict:
    async def go() -> dict:
        async with InMemoryTransport(server.mcp) as streams, ClientSession(*streams) as session:
            await session.initialize()
            reply = await session.call_tool("run_project", {"manifest_path": str(DEMO / "project.json"),
                                                            "out_dir": str(out)})
            assert not reply.is_error and isinstance(reply.structured_content, dict)
            return reply.structured_content
    return run_async(go())


def saved_steps(summary: dict) -> dict:
    return {Path(p).stem: json.loads(Path(p).read_text(encoding="utf-8"))
            for p in summary["paths"] if p.endswith(".json") and not p.endswith("summary.json")}


def test_the_reply_alone_answers_which_interface_needs_an_engineer(tmp_path, replay):
    summary = call_run_project(tmp_path / "out")
    assert summary["error"] is None
    screens = {s["rule"]: s for s in summary["results"]["interfaces"]}
    fault = screens["fault_duty"]
    assert (fault["state"], fault["result"], fault["limit"]) == ("INVESTIGATE", 67.8, 65.0)
    assert "5.75 x 0.925" in fault["calc"] and fault["action"]
    quoted = {(i["name"], i["doc"], i["page"]) for i in fault["inputs"]}
    assert ("sccr_ka", "ours_msb1_submittal.pdf", 1) in quoted
    assert ("impedance_pct", "ours_t1_submittal_rev1_substitution.pdf", 1) in quoted
    assert all(i["quote"] for i in fault["inputs"])
    # MSB-1 states ground-fault protection of equipment on its main (K1 4.2(1)): the screen decides.
    assert screens["ground_fault"]["state"] == "PASS" and not screens["ground_fault"].get("needs")
    assert ("gfp", "ours_msb1_submittal.pdf", 1) in {(i["name"], i["doc"], i["page"]) for i in screens["ground_fault"]["inputs"]}
    passed = screens["voltage_match"]
    assert passed["state"] == "PASS" and passed["calc"] and passed["confidence"] == 0.9
    assert all(i["doc"] and i["page"] and i["quote"] for i in passed["inputs"])
    assert passed["inputs"] and fault["confidence"] == 0.8
    assert "67.8" in summary["results"]["study_update_request"]
    roles = {c["doc"]: (c["role"], c["bidder"], c["replaced_by"]) for c in summary["results"]["compliance"]}
    assert roles["ours_t1_submittal_rev0.pdf"] == ("replaced", None, "ours_t1_submittal_rev1_substitution.pdf")
    assert roles["ours_bid_b.pdf"] == ("bid", "B", None)
    award = summary["results"]["award"]
    assert (award["state"], award["bidder"]) == ("needs_human", None)
    assert any('"Sound level shall be 64 dB maximum." is now "Sound level shall be 62 dB maximum."' in item
               for item in award["open_items"])
    assert any("oil sampling port" in item for item in award["open_items"])
    assert summary["results"]["award"]["confidence"] == saved_steps(summary)["level"]["award"]["confidence"]
    assert [row["confidence"] for row in summary["results"]["dates"]] == [
        row["confidence"] for row in saved_steps(summary)["dates"]["results"]
    ]
    assert summary["results"]["report"] == "interlock_report.xlsx"


def test_open_items_are_the_review_screens_items_with_both_sides_quoted(tmp_path, replay):
    summary = call_run_project(tmp_path / "out")
    everything = review.review_items(saved_steps(summary))
    shown = summary["results"]["open_items"]
    assert shown["total"] == len(everything)
    assert {i["key"] for i in shown["items"]} <= {i["key"] for i in everything}
    assert sum(shown["by_tool"].values()) == len(everything)
    # The engineer's item leads: fault duty INVESTIGATE. Ground fault is no longer open (K1 4.2(1), D1).
    assert shown["items"][0]["tool"] == "Interfaces" and "fault_duty" in shown["items"][0]["key"]
    assert not any("ground_fault" in i["key"] for i in everything)
    copper = next(i for i in shown["items"] if i.get("spec_quote") == "Windings shall be copper.")
    assert (copper["spec_doc"], copper["spec_page"]) == ("ours_spec.pdf", 2) and copper["key"].startswith("finding:")
    assert copper["quote"] == "Windings are aluminum instead of copper."


def finding(n: int, verdict: str = "deviates") -> dict:
    return {"requirement_id": f"R{n:03d}", "doc": "ours_sheet.pdf", "verdict": verdict, "reason": "x" * 400,
            "evidence": {"doc": "ours_sheet.pdf", "page": 1, "quote": "q", "verified": True}}


@pytest.fixture
def saved_run(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    shutil.copytree(EVIDENCE, runs / "x")
    monkeypatch.setenv("INTERLOCK_RUNS", str(runs))
    return runs


def test_open_items_reads_saved_run_without_rerun(monkeypatch, saved_run):
    def boom(*args, **kwargs):
        raise AssertionError("must not re-run the project")

    monkeypatch.setattr(service, "run_project", boom)
    monkeypatch.setattr(service, "check_documents", boom)

    async def go():
        async with InMemoryTransport(server.mcp) as streams, ClientSession(*streams) as session:
            await session.initialize()
            first = await session.call_tool("run_project", {"run": "x", "offset": 0})
            second = await session.call_tool("run_project", {"run": "x", "offset": 25})
            return first, second

    first, second = run_async(go())
    assert not first.is_error and not second.is_error
    _, steps, _ = load_run(saved_run / "x")
    total = len(review.review_items(steps))
    pages = [first.structured_content["results"]["open_items"], second.structured_content["results"]["open_items"]]
    assert pages[0]["total"] == total and pages[1]["total"] == total
    assert [len(page["items"]) for page in pages] == [25, min(review.MAX_ITEMS, total - 25)]
    assert [page["next_offset"] for page in pages] == [25, 50 if total > 50 else None]
    assert len(list(saved_run.iterdir())) == 1


def test_saved_run_paging_rejects_traversal(monkeypatch, saved_run):
    def blocked(*_args, **_kwargs):
        raise AssertionError("read outside root")

    monkeypatch.setattr(service, "_load_run", blocked)

    async def go():
        async with InMemoryTransport(server.mcp) as streams, ClientSession(*streams) as session:
            await session.initialize()
            return [
                await session.call_tool("run_project", {"run": "../x", "offset": 0}),
                await session.call_tool("run_project", {"run": str((saved_run / "x").resolve()), "offset": 0}),
            ]

    for reply in run_async(go()):
        assert not reply.is_error
        assert reply.structured_content.get("error") == "run not found"


def test_saved_run_page_shows_last_decision(saved_run):
    _, steps, _ = load_run(saved_run / "x")
    key = review.review_items(steps)[0]["key"]
    record = {"key": key, "decision": "resolve", "reviewer": "Pat", "time": "2026-12-01T12:00:00Z", "note": "ok"}
    with (saved_run / "x" / "reviews.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")

    async def go():
        async with InMemoryTransport(server.mcp) as streams, ClientSession(*streams) as session:
            await session.initialize()
            return await session.call_tool("run_project", {"run": "x", "offset": 0})

    reply = run_async(go())
    assert not reply.is_error
    open_items = reply.structured_content["results"]["open_items"]
    assert open_items["total"] == len(review.review_items(steps))
    row = next(item for item in open_items["items"] if item["key"] == key)
    assert row["last_decision"].startswith("resolve by")


def test_project_reply_names_run(tmp_path, replay):
    summary = call_run_project(tmp_path / "named-run")
    assert summary["results"]["run"] == "named-run"


def test_mcp_exposes_every_tool():
    async def go():
        async with InMemoryTransport(server.mcp) as streams, ClientSession(*streams) as session:
            await session.initialize()
            return (await session.list_tools()).tools

    tools = run_async(go())
    assert len(tools) == 12
    assert {tool.name for tool in tools} == set(OUTPUTS)


def test_open_items_are_capped_and_counted_and_long_text_is_cut():
    steps = {"submittal_ours_sheet": {"doc": "ours_sheet.pdf", "findings": [finding(n) for n in range(30)]
                                      + [finding(99, "needs_human")]}}
    shown = review.agent_results(steps)["open_items"]
    assert shown["total"] == 31 and shown["by_tool"] == {"Compliance": 31} and len(shown["items"]) == review.MAX_ITEMS
    assert all(i["item"].endswith("deviates") for i in shown["items"])  # deviations before items to read
    assert all(len(i["reason"]) == review.MAX_TEXT for i in shown["items"])


@pytest.mark.parametrize("tool, service_args", [
    ("run_project", {"manifest_path": "project.json", "out_dir": "runs/test"}),
    ("check_documents", {"spec": "spec.pdf", "packages": []}),
])
def test_project_tools_page_open_items(monkeypatch, tool, service_args):
    steps = {"submittal_ours_sheet": {"findings": [finding(n) for n in range(26)]}}

    def project(*args, **kwargs):
        return {**service._empty_summary(), "results": {**review.agent_results(steps), "report": None}}

    monkeypatch.setattr(service, tool, project)

    async def go():
        async with InMemoryTransport(server.mcp) as streams, ClientSession(*streams) as session:
            await session.initialize()
            first = await session.call_tool(tool, service_args)
            assert not first.is_error
            return [
                first,
                await session.call_tool(tool, {**service_args, "offset": 25}),
                await session.call_tool(tool, {**service_args, "offset": 26}),
                await session.call_tool(tool, {**service_args, "offset": -1}),
                await session.call_tool(tool, service_args),
            ]

    first, second, past, invalid, repeated = run_async(go())
    assert not any(reply.is_error for reply in (second, past, repeated))
    assert invalid.is_error
    pages = [reply.structured_content["results"]["open_items"] for reply in (first, second, past, repeated)]
    assert [len(page["items"]) for page in pages] == [25, 1, 0, 25]
    assert [page["next_offset"] for page in pages] == [25, None, None, 25]
    assert [page["total"] for page in pages] == [26] * 4
    assert pages[0] == pages[3]
    assert [row["key"] for page in pages[:2] for row in page["items"]] == [
        row["key"] for row in review.review_items(steps)
    ]


def screen(state: str, result: float) -> dict:
    cite = {"doc": "ours_a.pdf", "page": 1, "quote": "q", "verified": True}
    return {"rule": "fault_duty", "from_package": "t1", "to_package": "msb1", "state": state, "result": result,
            "limit": 65.0, "margin_pct": 1.0, "calc": "c", "confidence": 0.9, "inputs": [{"package": "t1", "name": "kva", "value": 1.0,
                                                                           "unit": "kVA", "cite": cite}]}


def test_project_summary_preserves_confidence_and_evidence_for_both_screen_verdicts():
    passing = screen("PASS", 50.0)
    open_screen = {**screen("INVESTIGATE", 70.0), "to_package": "msb2", "confidence": 0.8}
    steps = {
        "interfaces": {"results": [passing, open_screen]},
        "level": {"award": {"state": "recommend", "bidder": "A", "confidence": 0.95}},
        "dates": {"results": [{"item": "Board", "state": "on_track", "confidence": 0.75}]},
    }
    results = review.agent_results(steps)
    assert [(row["state"], row["confidence"], row["calc"]) for row in results["interfaces"]] == [
        ("PASS", 0.9, "c"), ("INVESTIGATE", 0.8, "c"),
    ]
    for row in results["interfaces"]:
        assert [(item["doc"], item["page"], item["quote"]) for item in row["inputs"]] == [("ours_a.pdf", 1, "q")]
    assert results["award"]["confidence"] == 0.95
    assert results["dates"][0]["confidence"] == 0.75


def test_the_study_request_follows_the_latest_screens_not_an_earlier_draft():
    steps = {"interfaces": {"results": [screen("INVESTIGATE", 70.0)], "study_update_request": "old draft"},
             "changes_0": {"rerun": [screen("PASS", 50.0)], "untouched": []}}
    results = review.agent_results(steps)
    assert results["interfaces"][0]["state"] == "PASS" and results["study_update_request"] is None


def test_a_run_that_fails_early_still_replies_without_raising(tmp_path, replay):
    summary = service.run_project(tmp_path / "ours_missing.json", tmp_path / "out")
    assert summary["error"]
    assert summary.get("results", {}).get("interfaces", []) == []


def test_screens_cite_the_current_submittal_after_a_substitution(tmp_path, replay):
    """A screen the revision left untouched no longer cites the replaced submittal."""
    summary = service.run_project(DEMO / "project.json", tmp_path / "out")
    assert summary["error"] is None and str(tmp_path / "out" / "interfaces_current.json") in summary["paths"]
    assert not [s for s in summary["steps"] if s.get("step") == "interfaces_current"]  # nothing moved
    ground = next(s for s in summary["results"]["interfaces"] if s["rule"] == "ground_fault")
    assert {i["doc"] for i in ground["inputs"] if i["package"] == "t1"} == {"ours_t1_submittal_rev1_substitution.pdf"}
    changes = json.loads((tmp_path / "out" / "changes_1.json").read_text(encoding="utf-8"))
    assert "ground_fault:t1->msb1" in changes["untouched"]  # the revision record keeps its meaning


def test_a_screen_wrongly_judged_untouched_is_reported_not_hidden(tmp_path, replay, monkeypatch):
    """If dependency metadata misses an input, the carried-forward result would be stale. Screening
    again on the current packages catches it, uses the current result, and says so."""
    from interlock import interfaces
    broken = {rule: dict(io) for rule, io in interfaces.RULE_INPUTS.items()}
    broken["fault_duty"]["from"] = {"kva"}  # forget that impedance feeds fault duty
    monkeypatch.setattr(interfaces, "RULE_INPUTS", broken)
    summary = service.run_project(DEMO / "project.json", tmp_path / "out")
    fault = next(s for s in summary["results"]["interfaces"] if s["rule"] == "fault_duty")
    assert (fault["state"], fault["result"]) == ("INVESTIGATE", 67.8)  # the current result, not 57.7 PASS
    note = next(s for s in summary["steps"] if s.get("step") == "interfaces_current")
    assert "fault_duty:t1->msb1" in note["error"] and "judged unchanged" in note["error"]


def test_first_reply_and_saved_pages_share_one_order(tmp_path, monkeypatch):
    """Steps saved in reverse name order: page 1 (built at run time) and later pages (read from the folder)
    must slice one order, so every item is reached once."""
    runs = tmp_path / "runs"
    folder = runs / "x"
    folder.mkdir(parents=True)
    monkeypatch.setenv("INTERLOCK_RUNS", str(runs))
    paths = []
    for n in range(30, 0, -1):
        path = folder / f"submittal_p{n:02d}.json"
        path.write_text(json.dumps({"package": {"package": f"p{n:02d}"}, "findings": [finding(1)]}), encoding="utf-8")
        paths.append(str(path))
    summary = service._empty_summary() | {"paths": paths, "project": "x"}
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    project = service._Project(summary)
    project.dest = folder
    project.digest()
    first = summary["results"]["open_items"]
    assert first["next_offset"] == 25
    second = service.open_items_page("x", 25, tool="run_project")["results"]["open_items"]
    keys = [item["key"] for item in first["items"] + second["items"]]
    assert len(keys) == len(set(keys)) == 30
