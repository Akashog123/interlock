"""K1 §3.8 discovery on the demo's recorded answers: offline, from the committed cache only."""
from __future__ import annotations

from test_agent_results import DEMO, saved_steps
from test_agent_results import replay as recorded_replay
from test_service import tmp_path as scratch_path

from interlock import service

tmp_path = scratch_path
replay = recorded_replay


def test_discovery_on_the_recorded_answers(tmp_path, replay):
    """K1 §3.8 and R5/R6: the demo's own run finds ALT-A supported and ALT-B short on fault duty, and the
    substitute offer that cites ALT-B is refused on fault duty, not on a finding."""
    summary = service.run_project(DEMO / "project.json", tmp_path / "out")
    assert summary["error"] is None
    steps = saved_steps(summary)
    found = steps["equivalents"]
    assert found["error"] is None and found["library"] == "library" and found["verdict"] == "equivalent_found"
    candidates = {c["id"]: c for c in found["candidates"]}
    assert set(candidates) == {"sample_t1_alt_a", "sample_t1_alt_b"}
    assert all(c["unchecked_rows"] == 0 for c in candidates.values())
    a, b = candidates["sample_t1_alt_a"], candidates["sample_t1_alt_b"]
    assert (a["state"], a["warnings"], a["unchecked_rows"]) == ("supported", [], 0)
    assert {s["rule"]: s["state"] for s in a["screens"]} == {
        "fault_duty": "PASS", "voltage_match": "PASS", "secondary_protection": "PASS", "ground_fault": "PASS"}
    assert b["state"] == "falls_short" and b["gate"] == "fault_duty:t1->msb1 is INVESTIGATE"
    assert [r["ref"] for r in b["rows"]] == ["fault_duty:t1->msb1"]
    assert next(s["state"] for s in b["screens"] if s["rule"] == "fault_duty") == "INVESTIGATE"
    # The substitute offer's own check of ALT-B: every t1 finding complies, none deviates (R6 1b).
    sub = steps["recovery_sub_1_check"]
    assert sub["error"] is None and sub["doc"].endswith("sample_t1_alt_b.pdf") and sub["findings"]
    assert all(f["verdict"] == "complies" for f in sub["findings"])
    recovery = steps["dates"]["recovery"]
    line = next(x for x in recovery["lines"] if x.startswith("t1: substitute offer 1:"))
    assert line == "t1: substitute offer 1: not eligible, fault_duty:t1->msb1 is INVESTIGATE"
    # The 3:00 beat: the expedite is picked and set against the purchase-order damages. The substitute
    # loses on fault duty. The plan is not firm until the engineer clears the open findings. The ids and
    # the one resubmittal round are the ones dates.py already counted.
    ids = "R014, fault duty screen t1->msb1"
    assert ids in next(row["action"] for row in steps["dates"]["results"] if row["item"] == "t1")
    assert (recovery["state"], recovery["picks"], recovery["open_items"]) == (
        "needs_human", ["t1: expedite offer 2"],
        [f"Engineer: clear {ids} on t1 before paying for the expedite: the dates assume 1 resubmittal round"])
    assert recovery["lines"] == [
        "Supplier: confirm the 34-week expedite for t1 at USD 24,000 (ours_t1_expedite.pdf p1), valid until 2026-12-31",
        "t1: substitute offer 1: not eligible, fault_duty:t1->msb1 is INVESTIGATE",
        ("t1: premium USD 24,000 vs liquidated damages USD 2,500/day \u00d7 15 days avoided = USD 37,500 "
         "(ours_po_excerpt.pdf p1; a person confirms the clause has no cap, condition or tier)")]
