"""Award policy and bid-leveling edge cases."""
import json
import random
from copy import deepcopy
from datetime import date
from itertools import product
from pathlib import Path

import pytest

from interlock import dates
from interlock.leveling import level_bids, to_table
from interlock.schema import (
    CONFIDENCE,
    Adjustment,
    Bid,
    Cite,
    Evidence,
    Finding,
    FxRate,
    LeadTime,
    PackageValue,
    Requirement,
)
from interlock.submittal import HANDOFF_CONFIDENCE


def requirement(id: str = "R1") -> Requirement:
    return Requirement(id=id, doc="spec", page=1, package="equipment", parameter="capacity",
                       quote="Capacity shall be 500 kVA", kind="numeric", operator="=",
                       value="500", unit="kVA", verified=True)


def bid(name: str, price: float | None, unit: str = "USD") -> Bid:
    cite = Cite(doc=name, page=1, quote=f"Total price {price} {unit}", verified=True)
    return Bid(bidder=name, doc=name, price=None if price is None else PackageValue(value=price, unit=unit, cite=cite))


def finding(name: str, verdict: str = "complies", id: str = "R1", confidence: float = 0.95) -> Finding:
    evidence = None if verdict == "missing" else Evidence(
        doc=name, page=2, quote="Capacity 1500 kVA" if verdict == "deviates" else "Capacity 500 kVA",
        value="1500" if verdict == "deviates" else "500", unit="kVA", verified=True)
    return Finding(requirement_id=id, doc=name, verdict=verdict, confidence=confidence,
                   evidence=evidence, reason="capacity differs" if verdict == "deviates" else "checked",
                   decided_by="code")


def checked(bids: list[Bid]) -> dict[str, list[Finding]]:
    return {b.bidder: [finding(b.bidder)] for b in bids}


def human(award) -> None:
    assert award.state == "needs_human"
    assert award.bidder is None
    assert award.confidence == CONFIDENCE["award_needs_human"] == 0.95


def test_three_bids_share_an_unchecked_item():
    bids = [bid(name, price) for name, price in [("a", 100), ("b", 200), ("c", 300)]]
    rows, award, _ = level_bids([requirement()], bids, {})
    human(award)
    assert rows[0].shared_gap
    for cell in rows[0].cells:
        assert cell.finding.verdict == "missing"
        assert cell.finding.decided_by == "none"
        assert cell.finding.reason == "not checked"
    assert all(any(b.bidder in item for item in award.open_items) for b in bids)


def test_three_bids_one_complete_and_lowest():
    bids = [bid("a", 100), bid("b", 200), bid("c", 300)]
    findings = {"a": [finding("a")], "b": [finding("b", "deviates")], "c": [finding("c", "missing")]}
    rows, award, _ = level_bids([requirement()], bids, findings)
    assert not rows[0].shared_gap
    assert award.state == "recommend" and award.bidder == "a"
    assert award.confidence == 0.9
    assert '100 USD (a p1: "Total price 100 USD")' in award.reasons[0]
    assert len(award.reasons) == 3
    assert 'b p2: "Capacity 1500 kVA"' in award.reasons[1]
    assert "c p1" in award.reasons[2] and "R1: missing" in award.reasons[2]


def test_cheaper_exclusions_cite_findings_and_qualifications():
    bids = [bid("a", 50), bid("b", 75), bid("c", 100)]
    bids[1].qualifications = [Cite(doc="b", page=3, quote="Installation excluded", verified=True)]
    findings = checked(bids)
    findings["a"] = [finding("a", "deviates")]
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "c"
    assert len(award.reasons) == 3
    assert 'a p2: "Capacity 1500 kVA"' in award.reasons[1]
    assert 'b p3: "Installation excluded"' in award.reasons[2]
    assert "deviates" in award.reasons[1] and "open qualification" in award.reasons[2]


def test_lowest_qualification_moves_award_to_next_clean_bid():
    bids = [bid("a", 100), bid("b", 200)]
    qualification = Cite(doc="a", page=3, quote="Alternate construction", verified=True)
    bids[0].qualifications = [qualification]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.state == "recommend" and award.bidder == "b"
    bids[1].qualifications = [qualification.model_copy(update={"doc": "b"})]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert all(any(b.bidder + ": open qualification" in item for item in award.open_items) for b in bids)


def test_unverified_qualification_still_blocks_without_repeating_quote():
    bids = [bid("a", 100), bid("b", 200)]
    bids[0].qualifications = [Cite(doc="a", page=3, quote="Unverified content")]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "b"
    assert "cite not verified" in str(award.reasons)
    assert "Unverified content" not in award.model_dump_json()


def test_no_price_is_ineligible_and_all_missing_prices_need_a_person():
    bids = [bid("a", None), bid("b", 200)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "b"
    bids[1].price = None
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert "a: price missing" in award.open_items and "b: price missing" in award.open_items


@pytest.mark.parametrize("units", [("USD", "EUR"), ("USD/lot", "USD/unit"), ("USD", ""), ("XYZ", "XYZ")])
def test_different_currencies_and_unknown_price_bases_need_a_person(units):
    bids = [bid("a", 100, units[0]), bid("b", 200, units[1])]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    if units[0] != units[1]:
        assert "prices in different currencies" in award.reasons
    else:
        assert any("unknown currency" in item for item in award.open_items)


def test_currency_case_and_whitespace_use_the_document_normalizer():
    bids = [bid("a", 100, " usd "), bid("b", 200)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "a"


def test_price_explanation_keeps_cents_for_large_prices():
    bids = [bid("a", 1234567.89), bid("b", 1234568.01)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "a"
    assert '1234567.89 USD (a p1: "Total price 1234567.89 USD")' in award.reasons[0]


def test_price_tie_between_lowest_eligible_bids():
    bids = [bid("a", 100), bid("b", 100), bid("c", 200)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert "tie" in award.reasons[0]
    assert len(award.open_items) == 2
    assert all("p1" in item for item in award.open_items)


def test_tie_with_an_ineligible_bid_does_not_block_award():
    bids = [bid("a", 100), bid("b", 100)]
    findings = checked(bids)
    findings["a"] = [finding("a", "deviates")]
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.bidder == "b"


@pytest.mark.parametrize("count", [0, 1])
def test_fewer_than_two_bids(count):
    bids = [bid("a", 100)][:count]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert "one bid, no competition" in award.reasons


def test_eight_bids_build_a_rectangular_cited_table():
    bids = [bid(f"bid{i}", 100 + i) for i in range(8)]
    requirements = [requirement(), requirement("R2")]
    findings = {b.bidder: [finding(b.bidder), finding(b.bidder, "deviates", "R2")] for b in bids}
    findings["bid0"][1] = finding("bid0", id="R2")
    rows, award, _ = level_bids(requirements, bids, findings)
    table = to_table(rows, bids)
    assert len(table) == 3 and all(len(row) == 9 for row in table)
    assert table[0] == ["Requirement", *(b.bidder for b in bids)]
    assert table[1] == ["R1", *(["complies (p2)"] * 8)]
    assert table[2] == ["R2", "complies (p2)", *(["deviates: 1500 kVA (p2)"] * 7)]
    assert award.bidder == "bid0" and "bid0 p1" in award.reasons[0]
    for row in rows:
        assert all(cell.finding.evidence.verified for cell in row.cells)


def test_confidence_is_minimum_of_winners_findings_with_a_cap():
    bids = [bid("a", 100), bid("b", 200)]
    findings = {b.bidder: [finding(b.bidder, confidence=0.8), finding(b.bidder, id="R2", confidence=0.72)] for b in bids}
    _, award, _ = level_bids([requirement(), requirement("R2")], bids, findings)
    assert award.bidder == "a" and award.confidence == 0.72


@pytest.mark.parametrize("confidence", [0.10, 0.70])
def test_award_requires_findings_at_or_above_the_handoff_threshold(confidence):
    bids = [bid("a", 100), bid("b", 200)]
    findings = {b.bidder: [finding(b.bidder), finding(b.bidder, id="R2", confidence=confidence)] for b in bids}
    rows, award, _ = level_bids([requirement(), requirement("R2")], bids, findings)
    if confidence == 0.70:
        assert award.state == "recommend" and award.bidder == "a" and award.confidence == confidence
    else:
        human(award)
        assert all(cell.finding.verdict == "needs_human" for cell in rows[1].cells)
        assert any("R2" in item and "confidence" in item for item in award.open_items)


def test_words_handoff_keeps_reading_confidence_in_the_table():
    bids = [bid("a", 100), bid("b", 200)]
    findings = checked(bids)
    reading = findings["a"][0].model_copy(update={
        "verdict": "needs_human", "confidence": 0.69, "decided_by": "model",
        "reason": "model reading needs review",
    })
    findings["a"] = [reading]
    findings["b"] = [reading.model_copy(update={"doc": "b", "evidence": None})]
    rows, award, _ = level_bids([requirement()], bids, findings)
    assert all(cell.finding.confidence == 0.69 for cell in rows[0].cells)
    human(award)


@pytest.mark.parametrize("verdict", ["deviates", "missing", "needs_human"])
def test_every_blocking_verdict_excludes_a_bid(verdict):
    bids = [bid("a", 100), bid("b", 200)]
    findings = checked(bids)
    findings["a"] = [finding("a", verdict)]
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.bidder == "b"


@pytest.mark.parametrize("problem", ["unverified", "absent", "blank_quote", "different_doc", "duplicate"])
def test_ambiguous_or_unverified_findings_are_scrubbed(problem):
    bids = [bid("a", 100), bid("b", 200)]
    findings = checked(bids)
    item = findings["a"][0]
    if problem == "unverified":
        item.evidence.verified = False
    elif problem == "absent":
        item.evidence = None
    elif problem == "blank_quote":
        item.evidence.quote = " "
    elif problem == "different_doc":
        item.evidence.doc = "other"
    else:
        findings["a"].append(item.model_copy(deep=True))
    rows, award, _ = level_bids([requirement()], bids, findings)
    assert award.bidder == "b"
    assert rows[0].cells[0].finding.verdict == "needs_human"
    assert rows[0].cells[0].finding.confidence == HANDOFF_CONFIDENCE
    assert rows[0].cells[0].finding.evidence is None
    assert to_table(rows, bids)[1][1] == "needs_human"


@pytest.mark.parametrize("problem", ["unverified", "blank_quote", "different_doc", "negative", "nan", "infinity"])
def test_invalid_prices_are_not_eligible(problem):
    bids = [bid("a", 100), bid("b", 200)]
    price = bids[0].price
    if problem == "unverified":
        price.cite.verified = False
    elif problem == "blank_quote":
        price.cite.quote = " "
    elif problem == "different_doc":
        price.cite.doc = "other"
    else:
        price.value = {"negative": -1, "nan": float("nan"), "infinity": float("inf")}[problem]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "b"
    assert "Total price 100 USD" not in str(award.reasons)


def test_shared_gap_blocks_even_if_another_requirement_is_met():
    bids = [bid("a", 100), bid("b", 200)]
    rows, award, _ = level_bids([requirement(), requirement("R2")], bids, checked(bids))
    human(award)
    assert [row.shared_gap for row in rows] == [False, True]
    assert any("R2: shared gap" in item for item in award.open_items)


@pytest.mark.parametrize("problem", ["no_requirements", "duplicate_requirements", "duplicate_bidders", "unknown_requirement"])
def test_ambiguous_inputs_need_human_review(problem):
    bids = [bid("a", 100), bid("b", 200)]
    requirements = [requirement()]
    findings = checked(bids)
    if problem == "no_requirements":
        requirements = []
    elif problem == "duplicate_requirements":
        requirements.append(requirement())
    elif problem == "duplicate_bidders":
        bids[1].bidder = "a"
    else:
        for name in findings:
            findings[name].append(finding(name, id="unknown"))
    _, award, _ = level_bids(requirements, bids, findings)
    human(award)


def test_inputs_are_unchanged_and_empty_table_is_valid():
    bids = [bid("a", 100), bid("b", 200)]
    requirements, findings = [requirement()], checked(bids)
    before = deepcopy((requirements, bids, findings))
    level_bids(requirements, bids, findings)
    assert (requirements, bids, findings) == before
    assert to_table([], []) == [["Requirement"]]


def test_table_respects_requested_bid_order_and_hides_unverified_values():
    bids = [bid("a", 100), bid("b", 200)]
    rows, _, _ = level_bids([requirement()], bids, checked(bids))
    rows[0].cells[0].finding.evidence.verified = False
    assert to_table(rows, list(reversed(bids)))[1] == ["R1", "complies (p2)", "complies"]


def test_generated_output_uses_screening_language():
    bids = [bid("a", 100), bid("b", 200)]
    rows, award, _ = level_bids([requirement()], bids, {})
    output = str(to_table(rows, bids)) + award.model_dump_json()
    assert all(word not in output.lower() for word in ["unsafe", "fails", "violation", "non-compliant"])


def delivery_bid(name: str, price: float, minimum: float = 4, maximum: float = 6) -> Bid:
    result = bid(name, price)
    result.lead_time = LeadTime(weeks_min=minimum, weeks_max=maximum, basis="approval",
                               cite=Cite(doc=name, page=3, quote=f"Lead time {minimum} to {maximum} weeks",
                                         verified=True))
    return result


ROS = date(2027, 3, 1)
TODAY = date(2027, 1, 1)


def test_no_ros_keeps_existing_award_and_skips_delivery(monkeypatch):
    bids = [delivery_bid("a", 100, 20, 30), bid("b", 200)]
    def unexpected(*args):
        pytest.fail("dates must not run without a required-on-site date")
    monkeypatch.setattr(dates, "date_consequence", unexpected)
    _, award, delivery = level_bids([requirement()], bids, checked(bids), review_days=-1)
    assert award.bidder == "a" and delivery == []
    assert len(award.reasons) == 1


@pytest.mark.parametrize("tied", [False, True])
def test_all_on_time_keeps_lowest_price_and_tie_policy(tied):
    bids = [delivery_bid("b", 100 if tied else 200), delivery_bid("a", 100)]
    _, award, delivery = level_bids([requirement()], bids, checked(bids), ROS, 3, TODAY)
    assert [r.item for r in delivery] == ["b", "a"]
    assert all(r.state == "on_track" for r in delivery)
    assert delivery[0].spare_days_min == 14
    if tied:
        human(award)
        assert "tie" in award.reasons[0]
    else:
        assert award.bidder == "a"
        assert award.model_dump()["reasons"][1] == (
            'a delivery on track: submit by 2027-01-15 (a p3: "Lead time 4 to 6 weeks")'
        )


def test_award_delivery_reason_cites_its_winning_lead_time():
    bids = [delivery_bid("a", 100, 2, 2), delivery_bid("b", 200)]
    _, award, delivery = level_bids([requirement()], bids, checked(bids), ROS, 7, TODAY)
    assert (award.state, award.bidder) == ("recommend", "a")
    assert delivery[0].submit_by == date(2027, 2, 8)
    reason = award.model_dump()["reasons"][1]
    assert reason == 'a delivery on track: submit by 2027-02-08 (a p3: "Lead time 2 to 2 weeks")'
    assert 'b p3: "Lead time 4 to 6 weeks"' not in " ".join(award.reasons)


@pytest.mark.parametrize("minimum, maximum, state, spare", [
    (4, 10, "at_risk", "-11 to 31"),
    (10, 12, "past_order_by", "-25 to -11"),
])
def test_price_delivery_tradeoff_goes_to_person(minimum, maximum, state, spare):
    bids = [delivery_bid("b", 200), delivery_bid("a", 100, minimum, maximum), delivery_bid("c", 300)]
    _, award, delivery = level_bids([requirement()], bids, checked(bids), ROS, today=TODAY)
    human(award)
    assert [r.item for r in delivery] == ["b", "a", "c"]
    assert award.open_items == ["price against delivery: choose between a and b"]
    assert len(award.reasons) == 2
    assert award.reasons[0].startswith('a: 100 USD (a p1: "Total price 100 USD")')
    assert f", {state} (spare {spare} days)" in award.reasons[0]
    assert award.reasons[1].startswith('b: 200 USD (b p1: "Total price 200 USD")')
    assert award.reasons[0].endswith(f' (a p3: "Lead time {minimum} to {maximum} weeks")')
    assert ', on track (spare 17 to 31 days) (b p3: "Lead time 4 to 6 weeks"), 100 more' in award.reasons[1]


def test_no_eligible_bid_on_time_even_when_an_excluded_bid_is_on_time():
    bids = [delivery_bid("a", 100, 4, 10), delivery_bid("b", 200, 10, 12), delivery_bid("c", 300)]
    findings = checked(bids)
    findings["c"] = [finding("c", "deviates")]
    _, award, delivery = level_bids([requirement()], bids, findings, ROS, today=TODAY)
    human(award)
    assert len(delivery) == 3
    assert award.open_items == ["no eligible bid meets the required-on-site date at its long lead time"]
    assert "a:" in award.reasons[0] and "at_risk" in award.reasons[0]
    assert "b:" in award.reasons[1] and "past_order_by" in award.reasons[1]


def test_cheapest_on_time_can_be_recommended_with_later_expensive_bid():
    bids = [delivery_bid("a", 100), delivery_bid("b", 200, 4, 10)]
    _, award, _ = level_bids([requirement()], bids, checked(bids), ROS, today=TODAY)
    assert award.bidder == "a"


def test_tied_price_with_mixed_delivery_still_goes_to_person():
    bids = [delivery_bid("a", 100, 4, 10), delivery_bid("b", 100)]
    _, award, _ = level_bids([requirement()], bids, checked(bids), ROS, today=TODAY)
    human(award)
    assert award.open_items == ["price against delivery: choose between a and b"]
    assert award.reasons[1].endswith(", 0 more")


def test_tradeoff_price_difference_keeps_decimal_cents():
    bids = [delivery_bid("a", 100.1, 4, 10), delivery_bid("b", 100.3)]
    _, award, _ = level_bids([requirement()], bids, checked(bids), ROS, today=TODAY)
    human(award)
    assert award.reasons[1].endswith(", 0.2 more")


@pytest.mark.parametrize("problem", ["missing", "no_cite", "unverified", "different_doc", "blank_quote", "blank_doc"])
def test_missing_or_unverified_lead_time_blocks_bid_without_repeating_it(problem):
    bids = [delivery_bid("a", 100), delivery_bid("b", 200)]
    lead = bids[0].lead_time
    if problem == "missing":
        bids[0].lead_time = None
    elif problem == "no_cite":
        lead.cite = None
    elif problem == "unverified":
        lead.cite.verified = False
    elif problem == "different_doc":
        lead.cite.doc = "other"
    elif problem == "blank_quote":
        lead.cite.quote = " "
    else:
        lead.cite.doc = " "
    _, award, delivery = level_bids([requirement()], bids, checked(bids), ROS, today=TODAY)
    assert award.bidder == "b"
    assert [r.item for r in delivery] == ["b"]
    reason = "lead time not stated" if problem == "missing" else "lead time cite is not verified for this bid"
    assert reason in award.reasons[-1]
    assert award.reasons[1].endswith(' (b p3: "Lead time 4 to 6 weeks")')
    assert 'a p3: "Lead time 4 to 6 weeks"' not in " ".join(award.reasons)
    bids[1].lead_time = None
    _, award, _ = level_bids([requirement()], bids, checked(bids), ROS, today=TODAY)
    human(award)
    assert "no eligible bid" in award.open_items


def test_delegates_basis_open_findings_and_preserves_date_drivers(monkeypatch):
    bids = [delivery_bid("a", 100), delivery_bid("b", 200)]
    bids[0].lead_time.basis = "order"
    findings = checked(bids)
    findings["a"] += [finding("a", "missing", "R2"), finding("a", "needs_human", "R3")]
    original = dates.date_consequence
    seen = []
    def calculate(items, today):
        seen.extend(items)
        results = original(items, today)
        for result in results:
            result.drivers = [f"{items[0].lead_time_basis} lead time"]
            result.submit_by = date(2027, 1, 10)
        return results
    monkeypatch.setattr(dates, "date_consequence", calculate)
    before = deepcopy((bids, findings))
    _, award, delivery = level_bids([requirement()], bids, findings, ROS, 3, TODAY)
    assert seen[0].lead_time_basis == "order"
    assert seen[0].open_findings == ["R2", "R3"]
    assert seen[1].open_findings == []
    assert seen[0].cite == bids[0].lead_time.cite
    assert delivery[0].drivers == ["order lead time"]
    assert award.reasons[1] == 'b delivery on track: submit by 2027-01-10 (b p3: "Lead time 4 to 6 weeks")'
    assert (bids, findings) == before


def test_today_defaults_only_when_ros_is_present(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return TODAY
    monkeypatch.setattr("interlock.leveling.date", FixedDate)
    bids = [delivery_bid("a", 100), delivery_bid("b", 200)]
    default = level_bids([requirement()], bids, checked(bids), ROS)
    explicit = level_bids([requirement()], bids, checked(bids), ROS, today=TODAY)
    assert default == explicit


@pytest.mark.parametrize("problem", ["reversed", "infinite", "negative_review", "underflow"])
def test_invalid_delivery_inputs_are_blocked_without_raising(problem):
    bids = [delivery_bid("a", 100), delivery_bid("b", 200)]
    review_days, ros = 0, ROS
    if problem == "reversed":
        bids[0].lead_time.weeks_min = 7
    elif problem == "infinite":
        bids[0].lead_time.weeks_max = float("inf")
    elif problem == "negative_review":
        review_days = -1
    else:
        ros = date.min
    _, award, delivery = level_bids([requirement()], bids, checked(bids), ros, review_days, TODAY)
    assert any("delivery inputs need review" in reason for reason in award.reasons + award.open_items)
    if problem in {"reversed", "infinite"}:
        assert award.bidder == "b" and len(delivery) == 1
    else:
        human(award)
        assert delivery == []


def test_no_automatic_award_while_part_of_the_spec_went_unchecked():
    # Bids must account for spec text the tool cannot read too.
    bids = [bid("a", 100), bid("b", 200)]
    findings = {"a": [finding("a")], "b": [finding("b")]}
    gaps = ["Pages 7-9: model reply was truncated"]
    _, award, _ = level_bids([requirement()], bids, findings, spec_gaps=gaps)
    assert award.state == "needs_human" and award.open_items == gaps
    assert any("a: lowest eligible price" in reason for reason in award.reasons)
    assert level_bids([requirement()], bids, findings, spec_gaps=[])[1].state == "recommend"


# Commercial ledger: add-backs, allowances, firm/estimate/unknown amounts and the break-even bound.
WITNESS = "Factory witness testing is excluded."


def add_back(name: str, basis: str = "unknown", amount: float | None = None, kind: str = "add_back",
             requirement_id: str | None = "R1", scope_verified: bool = True, **extra) -> Adjustment:
    amount_cite = None
    if basis == "firm":
        amount_cite = Cite(doc=name, page=4, quote=f"Witness testing adder: USD {amount}", verified=True)
    return Adjustment(kind=kind, item="factory witness testing", requirement_id=requirement_id,
                      scope=Cite(doc=name, page=3, quote=WITNESS, verified=scope_verified),
                      basis=basis, amount=amount, amount_cite=amount_cite, **extra)


def excluded_b(adjustment: Adjustment | None = None, price: float = 398500) -> tuple[list[Bid], dict]:
    """A complies at 412000; B is cheaper but deviates on R1 (excluded scope)."""
    bids = [bid("a", 412000), bid("b", price)]
    if adjustment:
        bids[1].adjustments = [adjustment]
    return bids, {"a": [finding("a")], "b": [finding("b", "deviates")]}


@pytest.mark.parametrize("case", ["clean", "exclusion", "tie", "qualification", "unchecked", "delivery"])
def test_no_adjustments_output_unchanged(case):
    bids, findings = excluded_b()
    ros = None
    if case == "clean":
        findings["b"] = [finding("b")]
    elif case == "tie":
        bids, findings = [bid("a", 100), bid("b", 100)], checked([bid("a", 1), bid("b", 1)])
    elif case == "qualification":
        bids[0].qualifications = [Cite(doc="a", page=3, quote="Installation excluded", verified=True)]
    elif case == "unchecked":
        findings = {}
    elif case == "delivery":
        bids, ros = [delivery_bid("a", 100), delivery_bid("b", 90, 20, 30)], ROS
        findings = checked(bids)
    _, award, _ = level_bids([requirement()], bids, findings, ros, 0, TODAY)
    # With no adjustments nothing new appears: no ledger, no questions, no ledger lines in the reasons.
    assert award.ledger == [] and award.questions == []
    assert not any("known total" in reason or "next eligible bid" in reason for reason in award.reasons)


def test_unknown_add_back_on_cheapest_gives_break_even():
    bids, findings = excluded_b(add_back("b"))
    _, award, _ = level_bids([requirement()], bids, findings)
    human(award)
    assert any("b stays lowest while factory witness testing total at most USD 13500" in item
               for item in award.open_items)
    assert len(award.questions) == 1 and WITNESS in award.questions[0]
    ledger = {row.bidder: row for row in award.ledger}
    assert ledger["b"].unknown_items == ["factory witness testing"]
    assert ledger["b"].known_total == 398500 and ledger["a"].known_total == 412000
    # The original verdict stays visible next to the add-back.
    assert "R1 deviates: excluded scope added back (unknown)" in ledger["b"].notes
    assert any("R1 deviates: excluded scope added back (unknown)" in reason for reason in award.reasons)


def test_unknown_on_losing_bid_does_not_hold_award():
    bids = [bid("a", 400000), bid("b", 450000)]
    bids[1].adjustments = [add_back("b", requirement_id=None)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.state == "recommend" and award.bidder == "a"
    assert {row.bidder for row in award.ledger} == {"a", "b"}
    assert award.questions == []
    assert any("next eligible bid b is USD 50000 higher" in reason for reason in award.reasons)


def test_firm_add_back_changes_ranking():
    bids, findings = excluded_b(add_back("b", "firm", 20000))
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "a"
    assert any("next eligible bid b is USD 6500 higher" in reason for reason in award.reasons)
    assert {row.bidder: row.known_total for row in award.ledger}["b"] == 418500
    assert any("b: known total USD 418500 (base 398500 + firm 20000)" in reason for reason in award.reasons)


def test_firm_amount_with_unverified_quote_counts_as_unknown():
    adjustment = add_back("b", "firm", 20000)
    assert adjustment.amount_cite is not None
    adjustment.amount_cite.verified = False
    bids, findings = excluded_b(adjustment)
    _, award, _ = level_bids([requirement()], bids, findings)
    human(award)
    assert {row.bidder: row.unknown_items for row in award.ledger}["b"] == ["factory witness testing"]


def test_estimate_requires_approver_else_unknown():
    bids, findings = excluded_b(add_back("b", "estimate", 5000))
    _, award, _ = level_bids([requirement()], bids, findings)
    human(award)
    assert any("b stays lowest while factory witness testing total at most USD 13500" in item
               for item in award.open_items)


def test_estimate_with_approver_recommends_and_names_it():
    bids, findings = excluded_b(add_back("b", "estimate", 5000, approved_by="J. Rivera",
                                         approved_on=date(2026, 12, 1)))
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "b"
    assert any("includes buyer estimate USD 5000 for factory witness testing, approved by J. Rivera on 2026-12-01"
               in reason for reason in award.reasons)
    assert award.confidence <= CONFIDENCE["award_estimate"] < CONFIDENCE["award_recommend"]
    assert any("next eligible bid a is USD 8500 higher" in reason for reason in award.reasons)


@pytest.mark.parametrize("problem", ["needs_human", "unverified", "low_confidence", "not_checked"])
def test_add_back_never_clears_needs_human_or_unverified_finding(problem):
    bids, findings = excluded_b(add_back("b", "firm", 1000))
    if problem == "needs_human":
        findings["b"] = [finding("b", "needs_human")]
    elif problem == "unverified":
        assert findings["b"][0].evidence is not None
        findings["b"][0].evidence.verified = False
    elif problem == "low_confidence":
        findings["b"] = [finding("b", "deviates", confidence=0.5)]
    else:
        findings.pop("b")
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "a"
    assert any(reason.startswith("b: 398500 USD") and "excluded: R1" in reason for reason in award.reasons)


def test_unverified_scope_cite_does_not_clear_blocker():
    bids, findings = excluded_b(add_back("b", "firm", 1000, scope_verified=False))
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "a"
    assert any("excluded: R1: deviates" in reason for reason in award.reasons)
    assert {row.bidder: row.unknown_items for row in award.ledger}["b"] == ["factory witness testing"]


def test_unverified_scope_on_cheapest_holds_award_and_names_the_line():
    bids = [bid("a", 100), bid("b", 200)]
    bids[0].adjustments = [add_back("a", "firm", 10, requirement_id=None, scope_verified=False)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert award.open_items == [("a stays lowest while factory witness testing total at most USD 100; "
                                "above that the award moves to b")]
    assert award.questions == [("Please confirm a firm price for factory witness testing; "
                               "the cited exclusion was not found on a p3.")]


def test_adjustment_currency_mismatch_blocks_bid():
    bids, findings = excluded_b(add_back("b", "firm", 1000, currency="EUR"))
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "a"
    assert any("adjustment currency differs from the bid price" in reason for reason in award.reasons)


def test_break_even_with_tie_is_zero_and_needs_human():
    bids = [bid("a", 100), bid("b", 100)]
    bids[0].adjustments = [add_back("a", requirement_id=None)]
    bids[1].adjustments = [add_back("b", requirement_id=None)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert "a stays lowest while factory witness testing total at most USD 0; above that the award may move to b" \
        in award.open_items
    assert len(award.questions) == 2


def test_only_bid_with_unknown_has_no_bound_and_needs_human():
    bids = [bid("a", 100), bid("b", 200)]
    bids[0].adjustments = [add_back("a", requirement_id=None)]
    findings = {"a": [finding("a")], "b": [finding("b", "missing")]}
    _, award, _ = level_bids([requirement()], bids, findings)
    human(award)
    assert "a: factory witness testing not priced and no other eligible bid to compare" in award.open_items


def test_break_even_also_holds_a_price_against_delivery_choice():
    bids = [delivery_bid("a", 100), delivery_bid("b", 90, 20, 30)]
    bids[1].adjustments = [add_back("b", requirement_id=None)]
    _, award, _ = level_bids([requirement()], bids, checked(bids), ROS, 0, TODAY)
    human(award)
    assert award.open_items == ["price against delivery: choose between b and a",
                                ("b stays lowest while factory witness testing total at most USD 10; "
                                "above that the award moves to a")]


def test_allowance_listed_not_added():
    bids = [bid("a", 100), bid("b", 200)]
    bids[0].adjustments = [add_back("a", "firm", 50, kind="allowance", requirement_id=None)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.state == "recommend" and award.bidder == "a"
    row = {row.bidder: row for row in award.ledger}["a"]
    assert row.known_total == 100 and row.allowances == ["factory witness testing (USD 50)"]
    assert any("next eligible bid b is USD 100 higher" in reason for reason in award.reasons)


def test_allowance_never_clears_a_requirement_but_priced_scope_clears_its_qualification():
    bids, findings = excluded_b(add_back("b", "firm", 1000, kind="allowance"))
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.bidder == "a" and any("excluded: R1: deviates" in reason for reason in award.reasons)

    bids, findings = excluded_b(add_back("b", "firm", 1000, requirement_id=None))
    findings["b"] = [finding("b")]
    bids[1].qualifications = [Cite(doc="b", page=3, quote=WITNESS, verified=True)]
    _, award, _ = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "b"
    assert any("qualification priced in the ledger" in reason for reason in award.reasons)


# Award sensitivity: firm lines are points, approved estimates the range [0, 2 x amount], unpriced lines [0, inf).
SENSITIVITY_CASES = json.loads((Path(__file__).parent / "fixtures" / "sensitivity" / "cases.json")
                               .read_text(encoding="utf-8"))


def priced(name: str, base: float, firm=(), estimate=(), unknown=()) -> Bid:
    """A complying bid with requirement-free add-backs: cited firm amounts, approved estimates, unpriced lines."""
    result = bid(name, base)
    for page, (item, amount) in enumerate(firm, start=10):
        result.adjustments.append(Adjustment(
            kind="add_back", item=item, scope=Cite(doc=name, page=page, quote=f"{item} excluded", verified=True),
            basis="firm", amount=amount,
            amount_cite=Cite(doc=name, page=page, quote=f"{item} USD {amount}", verified=True)))
    for page, (item, amount) in enumerate(estimate, start=20):
        result.adjustments.append(Adjustment(
            kind="add_back", item=item, scope=Cite(doc=name, page=page, quote=f"{item} excluded", verified=True),
            basis="estimate", amount=amount, approved_by="J. Rivera", approved_on=date(2026, 12, 1)))
    for page, item in enumerate(unknown, start=30):
        result.adjustments.append(Adjustment(
            kind="add_back", item=item, scope=Cite(doc=name, page=page, quote=f"{item} excluded", verified=True)))
    return result


def sensitivity_state(award) -> str:
    states = {s.state for s in award.sensitivity}
    return "hold" if "hold" in states else "conditional" if "conditional" in states else "firm"


@pytest.mark.parametrize("case", SENSITIVITY_CASES, ids=[c["name"] for c in SENSITIVITY_CASES])
def test_sensitivity_labelled_cases(case):
    bids = [priced(name, spec["base"], spec.get("firm", ()), spec.get("estimate", ()), spec.get("unknown", ()))
            for name, spec in case["bids"].items()]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert sensitivity_state(award) == case["state"]
    if case["state"] == "firm":
        assert award.state == "recommend" and award.bidder == "a"
        return
    human(award)
    assert case["line"] in award.open_items
    assert award.questions, "every threshold carries a drafted supplier question"


def test_sensitivity_conditional_names_threshold_question_and_field():
    bids = [priced("a", 100, estimate=[("start-up", 20)]), priced("b", 130)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert award.questions == ['Please confirm a firm price for start-up, excluded at a p20: "start-up excluded"']
    assert [s.model_dump() for s in award.sensitivity] == [{
        "bidder": "a", "against": "b", "item": "start-up", "max_amount": 30.0, "currency": "USD",
        "state": "conditional"}]


def test_sensitivity_firm_with_estimate_says_why():
    bids = [priced("a", 100, estimate=[("start-up", 10)]), priced("b", 130)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.state == "recommend" and award.confidence == CONFIDENCE["award_estimate"]
    assert ("a: stays lowest with its estimates doubled and every other bid's estimates and unpriced items at zero"
            in award.reasons)
    assert award.sensitivity[0].state == "firm" and award.sensitivity[0].max_amount == 30


def test_sensitivity_firm_lines_only_adds_no_reason():
    bids = [priced("a", 100), priced("b", 200, firm=[("freight", 10)])]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.state == "recommend"
    assert not any("doubled" in reason for reason in award.reasons)


def test_no_adjustments_leave_sensitivity_out_of_the_output():
    bids = [bid("a", 100), bid("b", 200)]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.sensitivity == []
    assert "sensitivity" not in award.model_dump() and "sensitivity" not in award.model_dump_json()


def _oracle(bids: list[Bid]) -> str | None:
    """Brute-force every corner of every bid's interval: firm lines fixed, each estimate at 0 or 2x,
    each unpriced line at 0 or a very large amount. Written apart from leveling's arithmetic."""
    lines: dict[str, list[tuple[str, float]]] = {}
    for b in bids:
        assert b.price is not None
        lines[b.bidder] = [(a.basis, a.amount or 0.0) for a in b.adjustments]
    known = {name: next(x.price.value for x in bids if x.bidder == name)
             + sum(amount for basis, amount in rows if basis != "unknown") for name, rows in lines.items()}
    low = min(known.values())
    leaders = [name for name, total in known.items() if total == low]
    if len(leaders) > 1:
        return None
    leader = leaders[0]
    if any(basis == "unknown" for basis, _ in lines[leader]):
        return "hold"
    variable = [(name, i) for name, rows in lines.items() for i, (basis, _) in enumerate(rows) if basis != "firm"]
    for corner in product((0, 1), repeat=len(variable)):
        high = {key for key, up in zip(variable, corner) if up}
        totals = {}
        for name, rows in lines.items():
            total = next(x.price.value for x in bids if x.bidder == name)
            for i, (basis, amount) in enumerate(rows):
                if basis == "firm":
                    total += amount
                elif (name, i) in high:
                    total += 2 * amount if basis == "estimate" else 1e9
            totals[name] = total
        if any(totals[name] <= totals[leader] for name in totals if name != leader):
            return "conditional"
    return "firm"


def test_sensitivity_matches_brute_force_corners():
    rng = random.Random(20261208)
    compared = 0
    for _ in range(600):
        bids = []
        for name in "abcd"[:rng.randint(2, 4)]:
            rows = {"firm": [], "estimate": [], "unknown": []}
            for n in range(rng.randint(0, 2)):
                basis = rng.choice(["firm", "estimate", "unknown"])
                rows[basis].append(f"item{n}" if basis == "unknown" else (f"item{n}", rng.randint(0, 30)))
            bids.append(priced(name, rng.randint(80, 120), rows["firm"], rows["estimate"], rows["unknown"]))
        expected = _oracle(bids)
        if expected is None or not any(b.adjustments for b in bids):
            continue
        _, award, _ = level_bids([requirement()], bids, checked(bids))
        assert sensitivity_state(award) == expected, [b.model_dump() for b in bids]
        assert (award.state == "recommend") == (expected == "firm")
        compared += 1
    assert compared > 300


# Currency conversion with dated, cited or approved rates.
DECIDED = date(2026, 12, 8)


def fx(from_ccy: str = "EUR", to_ccy: str = "USD", rate: float = 1.0832, on: date = date(2026, 12, 7),
       how: str = "cited", **extra) -> FxRate:
    source = Cite(doc="fx", page=1, quote=f"{from_ccy}/{to_ccy} {rate}", verified=True) if how == "cited" else None
    approval = {"approved_by": "J. Rivera", "approved_on": date(2026, 12, 7)} if how == "approved" else {}
    return FxRate(from_ccy=from_ccy, to_ccy=to_ccy, rate=rate, rate_date=on, source=source, **approval, **extra)


def convert(bids: list[Bid], rates: list[FxRate], base: str | None = "USD", findings=None):
    return level_bids([requirement()], bids, findings or checked(bids), fx_rates=rates, decision_date=DECIDED,
                      base_currency=base)[1]


def test_cited_rate_converts_and_shows_its_calc():
    award = convert([bid("a", 100000, "EUR"), bid("b", 112000)], [fx()])
    assert award.state == "recommend" and award.bidder == "a" and award.confidence == 0.9
    assert "a: converted EUR 100,000 × 1.0832 (rate 2026-12-07, fx p1) = USD 108,320.00" in award.reasons
    assert "prices in different currencies" not in award.reasons


def test_approved_rate_converts_at_estimate_confidence():
    award = convert([bid("a", 100000, "EUR"), bid("b", 120000)], [fx(how="approved")])
    assert award.state == "recommend" and award.bidder == "a"
    assert award.confidence == CONFIDENCE["award_estimate"]
    assert ("a: converted EUR 100,000 × 1.0832 (rate 2026-12-07, approved by J. Rivera on 2026-12-07) "
            "= USD 108,320.00") in award.reasons


def test_approved_rate_is_a_range_in_sensitivity():
    # 100,000 x 1.1 = 110,000; at the top of the +/-5% range 115,500, above b's 114,000.
    award = convert([bid("a", 100000, "EUR"), bid("b", 114000)], [fx(rate=1.1, how="approved")])
    human(award)
    assert [s.state for s in award.sensitivity] == ["conditional"]
    assert any("approved exchange rate" in item for item in award.open_items)
    assert any("cited EUR/USD exchange rate" in q for q in award.questions)
    award = convert([bid("a", 100000, "EUR"), bid("b", 116000)], [fx(rate=1.1, how="approved")])
    assert award.state == "recommend" and award.confidence == CONFIDENCE["award_estimate"]


@pytest.mark.parametrize(("on", "usable"), [(date(2026, 12, 1), True), (date(2026, 11, 30), False),
                                            (date(2026, 12, 16), False), (date(2026, 12, 15), True)])
def test_rate_older_or_newer_than_seven_days_is_refused(on, usable):
    award = convert([bid("a", 100000, "EUR"), bid("b", 112000)], [fx(on=on)])
    if usable:
        assert award.state == "recommend"
        return
    human(award)
    assert "prices in different currencies" in award.reasons
    assert any(str(on) in item and "more than 7 days" in item for item in award.open_items)


@pytest.mark.parametrize("problem", ["missing", "url_only", "unverified", "no_base", "two_rates"])
def test_unusable_rate_keeps_today_hand_off_with_a_reason(problem):
    rates, base = [fx()], "USD"
    if problem == "missing":
        rates = [fx("GBP", "USD")]
    elif problem == "url_only":
        rates = [fx(how="none", source_url="https://rates.example/eurusd")]
    elif problem == "unverified":
        rates = [fx()]
        assert rates[0].source is not None
        rates[0].source.verified = False
    elif problem == "no_base":
        base = None
    else:
        rates = [fx(), fx(rate=1.09)]
    award = convert([bid("a", 100000, "EUR"), bid("b", 112000)], rates, base)
    human(award)
    assert "prices in different currencies" in award.reasons
    reason = {"missing": "a: no EUR to USD rate", "url_only": "has no verified quote or approval",
              "unverified": "has no verified quote or approval", "no_base": "name a base currency",
              "two_rates": "more than one usable EUR/USD rate"}[problem]
    assert any(reason in item for item in award.open_items), award.open_items


def test_inverted_approved_rate_inverts_the_range_endpoints():
    # USD->EUR approved at 1: EUR 100,000 is USD 100,000 / [1.05, 0.95] = [95,238.10, 105,263.16].
    # 1 / rate +- 5% would stop at 105,000 and call a firm win over b at 105,100.
    award = convert([bid("a", 100000, "EUR"), bid("b", 105100)], [fx("USD", "EUR", 1.0, how="approved")])
    human(award)
    assert [s.state for s in award.sensitivity] == ["conditional"]
    award = convert([bid("a", 100000, "EUR"), bid("b", 105300)], [fx("USD", "EUR", 1.0, how="approved")])
    assert award.state == "recommend" and award.bidder == "a"


def test_inverse_rate_only_when_that_pair_is_cited():
    award = convert([bid("a", 100000, "EUR"), bid("b", 112000)], [fx("USD", "EUR", 0.9232)])
    assert award.state == "recommend" and award.bidder == "a"
    assert "a: converted EUR 100,000 ÷ 0.9232 (rate 2026-12-07, fx p1) = USD 108,318.89" in award.reasons


def test_omitting_fx_arguments_leaves_output_identical():
    bids = [bid("a", 100000, "EUR"), bid("b", 112000)]
    plain = level_bids([requirement()], bids, checked(bids))
    named = level_bids([requirement()], bids, checked(bids), fx_rates=None, decision_date=None, base_currency=None)
    assert plain[1].model_dump_json() == named[1].model_dump_json()
    assert "converted_total" not in plain[1].model_dump_json()


def test_landed_cost_lines_flow_into_converted_total_and_sensitivity():
    a = priced("a", 100000, firm=[("freight", 2000)], estimate=[("duty", 3000)])
    assert a.price is not None
    a.price.unit = "EUR"
    # Known 105,000 EUR x 1.25 = 131,250 USD. Worst case (102,000 + 6,000) x 1.25 = 135,000 > b's 134,000.
    award = convert([a, bid("b", 134000)], [fx(rate=1.25)])
    human(award)
    assert "a: converted EUR 105,000 × 1.25 (rate 2026-12-07, fx p1) = USD 131,250.00" in award.reasons
    assert ("a stays lowest while its estimate for duty is at most EUR 5200; above that the award may move to b"
            in award.open_items)
    assert {row.bidder: row.converted_total for row in award.ledger} == {"a": 131250.0, "b": None}
    award = convert([a, bid("b", 136000)], [fx(rate=1.25)])
    assert award.state == "recommend" and award.bidder == "a"
    assert any("next eligible bid b is USD 4750 higher" in reason for reason in award.reasons)


def test_ledger_without_fx_arguments_dumps_without_the_new_key():
    bids = [priced("a", 100, firm=[("freight", 10)], estimate=[("duty", 5)]), priced("b", 200, unknown=["start-up"])]
    _, award, _ = level_bids([requirement()], bids, checked(bids))
    assert award.ledger and all(row.converted_total is None for row in award.ledger)
    dumped = award.model_dump(mode="json")
    assert all(set(row) == {"bidder", "currency", "base", "firm", "estimate", "unknown_items", "allowances",
                            "known_total", "notes"} for row in dumped["ledger"])
    assert "converted_total" not in award.model_dump_json()
