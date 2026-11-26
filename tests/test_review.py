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
            if p.name not in {"summary.json", "open_items.json"}}


def test_review_item_keys_match_the_shared_reference_file():
    # The UI check (npm run check) compares derive.reviewItems against the same file: if either side's
    # idea of "what needs a person" drifts, its own check fails.
    expected = json.loads((FIXTURE / "open_items.json").read_text(encoding="utf-8"))
    assert sorted(item["key"] for item in review.review_items(fixture_steps())) == expected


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


def test_a_screen_with_an_unverified_input_needs_a_person_even_if_it_passed():
    steps = fixture_steps()
    passed = next(r for r in steps["interfaces"]["results"] if r["state"] == "PASS")
    passed["inputs"][0]["cite"]["verified"] = False
    for name in [k for k in steps if k.startswith("changes")]:
        steps[name]["rerun"] = [r for r in steps[name].get("rerun", []) if r["rule"] != passed["rule"]]
    keys = {item["key"] for item in review.review_items(steps)}
    assert f"interface:{passed['rule']}:{passed['from_package']}->{passed['to_package']}" in keys
