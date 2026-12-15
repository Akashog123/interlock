"""Open decisions: one definition of "needs a person", shared with the review UI (ui/src/derive.ts)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from interlock import review

FIXTURE = Path(__file__).resolve().parents[1] / "ui" / "fixtures" / "demo_run"


def fixture_steps() -> dict:
    """The reference run as the API serves it: every step file except the summary."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(FIXTURE.glob("*.json"))
            if p.name not in {"summary.json", "open_items.json", "owners.json"}}


def test_owner_routing_matches_shared_file():
    owners = json.loads((FIXTURE / "owners.json").read_text(encoding="utf-8"))
    routed = {item["key"]: item["owner"] for item in review.review_items(fixture_steps())}
    assert routed == owners


def test_missing_finding_routes_to_supplier_with_requirement_quote():
    steps = {
        "extract": {"requirements": [{"id": "R1", "quote": "Shall be 42 volts", "doc": "spec.pdf", "page": 2}]},
        "submittal_x": {"findings": [{"doc": "a.pdf", "requirement_id": "R1", "verdict": "missing",
                                     "needs": ["Provide datasheet"], "reason": "not found"}],
                        "package": {"package": "gen"}},
    }
    item = review.review_items(steps)[0]
    assert item["owner"] == "supplier"
    assert "42 volts" in item["evidence_needed"]
    assert item["release_consequence"] == "blocks submittal approval for gen"


@pytest.mark.parametrize(("state", "release"), [
    ("at_risk", "submit by 2026-03-15"),
    ("past_order_by", "order-by date passed (2026-03-15)"),
])
def test_dates_route_to_buyer_with_latest_date(state, release):
    steps = {"dates": {"results": [{"item": "gen", "state": state, "submit_by": "2026-03-01",
                                     "order_by_latest": "2026-03-15"}]}}
    item = review.review_items(steps)[0]
    assert item["owner"] == "buyer"
    assert item["release_consequence"] == release


@pytest.mark.parametrize("state", ["at_risk", "past_order_by"])
def test_dates_older_recording_submit_by(state):
    steps = {"dates": {"results": [{"item": "gen", "state": state, "submit_by": "2026-03-01"}]}}
    assert review.review_items(steps)[0]["release_consequence"] == "order-by 2026-03-01"


def test_recovery_review_keys_owners_and_priority():
    texts = ["Supplier: price", "Engineer: check", "Buyer: approve", "T1: missing"]
    plan = {"state": "needs_human", "open_items": texts}
    steps = {"dates": {"recovery": plan}}
    rows = review.review_items(steps)
    assert [r["owner"] for r in rows] == ["supplier", "engineer", "buyer", "buyer"]
    assert rows[0]["key"] == "recovery:Supplier%3A%20price"
    for row, text in zip(rows, texts, strict=True):
        assert row["tool"] == row["where"] == "Recovery"
        assert row["item"] == f"Recovery: {text}" and row["reason"] == text
        assert review._priority(row) == 2
    plan["state"] = "firm"
    assert not review.review_items(steps)


def test_owner_fields_do_not_change_keys():
    expected = json.loads((FIXTURE / "open_items.json").read_text(encoding="utf-8"))
    assert sorted(item["key"] for item in review.review_items(fixture_steps())) == sorted(expected)


def test_review_item_keys_match_the_shared_reference_file():
    # The UI check (npm run check) compares derive.reviewItems against the same file: if either side's
    # idea of "what needs a person" drifts, its own check fails.
    expected = json.loads((FIXTURE / "open_items.json").read_text(encoding="utf-8"))
    items = review.review_items(fixture_steps())
    assert sorted(item["key"] for item in items
                  if item["tool"] != "Extraction" and not item["item"].endswith(": missing")) == expected


def test_review_queues_extraction_gaps_and_actionable_missing_findings_by_clause():
    note = "Inspect the diagram for requirements."
    unit = "Board shall be fully rated."
    action = "Check the supplier's second volume."

    def finding(doc, clause, verdict, *needs):
        return {"doc": doc, "requirement_id": clause, "verdict": verdict, "needs": list(needs), "reason": "Review rating"}

    steps = {
        "extract": {"doc": "spec.pdf", "needs_human": [note], "coverage": {"unaccounted": [unit]}},
        "submittal_old": {"findings": [finding("A.pdf", "R1", "deviates"), finding("A.pdf", "R2", "deviates")]},
        "submittal_new": {"findings": [finding("A2.pdf", "R1", "missing", action), finding("A2.pdf", "R3", "missing")]},
        "bids": [{"doc": doc, "bidder": "Supplier A"} for doc in ("A.pdf", "A2.pdf")],
        "level": {"award": {"state": "needs_human", "open_items": [note, "Resolve the bid price."]}},
    }
    queue = review.review_items(steps)
    keys = [row["key"] for row in queue]
    assert keys.index("finding:submittal_new:R1") == keys.index("finding:submittal_old:R1") + 1
    assert "finding:submittal_new:R3" not in keys
    assert next(row for row in queue if row["key"] == "finding:submittal_new:R1")["needs"] == [action]
    extraction = [row for row in queue if row["tool"] == "Extraction"]
    assert len(extraction) == 2 and all(row["doc"] == "spec.pdf" for row in extraction)
    assert any(unit in row["reason"] for row in extraction)
    assert sum(note == row["reason"] for row in queue) == 1
    assert "award:Resolve%20the%20bid%20price." in keys
    summary = review.agent_results(steps)["open_items"]
    assert summary["total"] == len(queue)
    assert summary["by_tool"] == {"Extraction": 2, "Compliance": 3, "Bids": 1}
    assert [row["key"] for row in summary["items"]] == keys


def test_resolve_closes_an_item_and_reopen_opens_it_again():
    steps = fixture_steps()
    key = next(item["key"] for item in review.review_items(steps) if item["key"].startswith("interface:"))
    total = len(review.open_decisions(steps, []))
    resolved = [{"key": key, "decision": "resolve", "note": "Engineer updated the study.", "reviewer": "Riddhi K",
                 "time": "2026-11-26T10:00:00+00:00"}]
    assert len(review.open_decisions(steps, resolved)) == total - 1
    reopened = resolved + [{"key": key, "decision": "reopen", "note": "", "reviewer": "Akash O G",
                            "time": "2026-11-26T11:00:00+00:00"}]
    still = review.open_decisions(steps, reopened)
    assert len(still) == total
    row = next(item for item in still if item["key"] == key)
    assert row["last_decision"] == "reopen by Akash O G, 2026-11-26"


def test_accept_records_a_view_but_the_item_stays_open_until_resolved():
    # Same rule as the Needs screen: accepting a deviation confirms it; it still needs action.
    steps = fixture_steps()
    finding = next(item["key"] for item in review.review_items(steps) if item["key"].startswith("finding:"))
    accepted = [{"key": finding, "decision": "accept", "note": "", "reviewer": "Riddhi K", "time": "2026-11-26T10:00:00Z"}]
    row = next(item for item in review.open_decisions(steps, accepted) if item["key"] == finding)
    assert row["last_decision"] == "accept by Riddhi K, 2026-11-26"


def test_latest_decision_wins_by_time_not_file_order():
    steps = fixture_steps()
    key = review.review_items(steps)[0]["key"]
    reviews = [{"key": key, "decision": "resolve", "note": "x", "reviewer": "A", "time": "2026-11-26T12:00:00Z"},
               {"key": key, "decision": "reopen", "note": "", "reviewer": "B", "time": "2026-11-26T09:00:00Z"}]
    assert key not in {item["key"] for item in review.open_decisions(steps, reviews)}


@pytest.mark.parametrize("text, encoded", [("no eligible bid", "no%20eligible%20bid"),
                                           ("A: R009 (p. 1) 6.25 %", "A%3A%20R009%20(p.%201)%206.25%20%25"),
                                           ("price ≥ USD 1,000/unit", "price%20%E2%89%A5%20USD%201%2C000%2Funit")])
def test_award_keys_are_encoded_like_the_browser(text, encoded):
    # The UI keys award items with encodeURIComponent; a review saved there must match here.
    steps = {"level": {"rows": [], "award": {"state": "needs_human", "open_items": [text], "reasons": [], "bidder": None,
                                             "confidence": 0.95}}}
    assert [item["key"] for item in review.review_items(steps)] == [f"award:{encoded}"]


def test_not_screened_link_is_queued():
    row = {
        "rule": "not_screened", "from_package": "msb1", "to_package": "ups1", "state": "INDETERMINATE",
        "confidence": 0.95, "inputs": [], "needs": ["no screening rule for switchboard -> ups"],
        "calc": "", "assumptions": [], "action": "",
    }
    steps = {"interfaces": {"results": [row]}}
    item = next(i for i in review.review_items(steps) if i["key"] == "interface:not_screened:msb1->ups1")
    assert item["tool"] == "Interfaces"
    assert item["owner"] == "engineer"


def test_a_screen_with_an_unverified_input_needs_a_person_even_if_it_passed():
    steps = fixture_steps()
    passed = next(r for r in steps["interfaces"]["results"] if r["state"] == "PASS")
    passed["inputs"][0]["cite"]["verified"] = False
    for name in [k for k in steps if k.startswith("changes")]:
        steps[name]["rerun"] = [r for r in steps[name].get("rerun", []) if r["rule"] != passed["rule"]]
    keys = {item["key"] for item in review.review_items(steps)}
    assert f"interface:{passed['rule']}:{passed['from_package']}->{passed['to_package']}" in keys


def test_date_items_are_listed_by_urgency_rank():
    # The shared queue ranks dates as the Schedule screen does; unranked (older) rows go last.
    steps = {"dates": {"results": [
        {"item": "Later", "state": "at_risk", "action": "Submit Later now.", "rank": 2},
        {"item": "Old", "state": "at_risk", "action": "Submit Old now."},
        {"item": "Urgent", "state": "past_order_by", "action": "Submit Urgent now.", "rank": 1},
        {"item": "Fine", "state": "on_track", "action": "", "rank": 3},
    ]}}
    assert [item["key"] for item in review.review_items(steps)] == ["dates:Urgent", "dates:Later", "dates:Old"]


def test_unpriced_ledger_hold_routes_to_supplier_and_other_award_holds_to_buyer():
    hold = "B stays lowest while witness testing total at most USD 13500; above that the award moves to A"
    other = "price against delivery: choose between B and A"
    steps = {"level": {"rows": [], "award": {
        "state": "needs_human", "open_items": [other, hold], "questions": ["Please confirm a firm price"],
        "ledger": [{"bidder": "B", "unknown_items": ["witness testing"]}, {"bidder": "A", "unknown_items": []}]}}}
    items = {item["key"]: item for item in review.review_items(steps)}
    held = items[f"award:{review._browser_encoded(hold)}"]
    assert (held["owner"], held["evidence_needed"], held["release_consequence"]) == (
        "supplier", "firm price for witness testing", "award held")
    assert items[f"award:{review._browser_encoded(other)}"]["owner"] == "buyer"
    award = review.agent_results(steps)["award"]
    assert award["questions"] == ["Please confirm a firm price"] and award["ledger"][0]["bidder"] == "B"
    # Old runs have no ledger: the award digest keeps its earlier keys only.
    assert set(review.agent_results(fixture_steps())["award"]) == {"state", "bidder", "reasons", "open_items",
                                                                   "confidence"}
