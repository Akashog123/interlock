"""Award policy and the leveling edge-case matrix in BUILD_PLAN section 4."""
from copy import deepcopy

import pytest

from interlock.leveling import level_bids, to_table
from interlock.schema import Bid, Cite, Evidence, Finding, PackageValue, Requirement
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
    assert award.confidence == HANDOFF_CONFIDENCE == 0.95


def test_three_bids_share_an_unchecked_item():
    bids = [bid(name, price) for name, price in [("a", 100), ("b", 200), ("c", 300)]]
    rows, award = level_bids([requirement()], bids, {})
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
    rows, award = level_bids([requirement()], bids, findings)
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
    _, award = level_bids([requirement()], bids, findings)
    assert award.state == "recommend" and award.bidder == "c"
    assert len(award.reasons) == 3
    assert 'a p2: "Capacity 1500 kVA"' in award.reasons[1]
    assert 'b p3: "Installation excluded"' in award.reasons[2]
    assert "deviates" in award.reasons[1] and "open qualification" in award.reasons[2]


def test_lowest_qualification_moves_award_to_next_clean_bid():
    bids = [bid("a", 100), bid("b", 200)]
    qualification = Cite(doc="a", page=3, quote="Alternate construction", verified=True)
    bids[0].qualifications = [qualification]
    _, award = level_bids([requirement()], bids, checked(bids))
    assert award.state == "recommend" and award.bidder == "b"
    bids[1].qualifications = [qualification.model_copy(update={"doc": "b"})]
    _, award = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert all(any(b.bidder + ": open qualification" in item for item in award.open_items) for b in bids)


def test_unverified_qualification_still_blocks_without_repeating_quote():
    bids = [bid("a", 100), bid("b", 200)]
    bids[0].qualifications = [Cite(doc="a", page=3, quote="Unverified content")]
    _, award = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "b"
    assert "cite not verified" in str(award.reasons)
    assert "Unverified content" not in award.model_dump_json()


def test_no_price_is_ineligible_and_all_missing_prices_need_a_person():
    bids = [bid("a", None), bid("b", 200)]
    _, award = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "b"
    bids[1].price = None
    _, award = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert "a: price missing" in award.open_items and "b: price missing" in award.open_items


@pytest.mark.parametrize("units", [("USD", "EUR"), ("USD/lot", "USD/unit"), ("USD", ""), ("XYZ", "XYZ")])
def test_different_currencies_and_unknown_price_bases_need_a_person(units):
    bids = [bid("a", 100, units[0]), bid("b", 200, units[1])]
    _, award = level_bids([requirement()], bids, checked(bids))
    human(award)
    if units[0] != units[1]:
        assert "prices in different currencies" in award.reasons
    else:
        assert any("unknown currency" in item for item in award.open_items)


def test_currency_case_and_whitespace_use_the_document_normalizer():
    bids = [bid("a", 100, " usd "), bid("b", 200)]
    _, award = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "a"


def test_price_explanation_keeps_cents_for_large_prices():
    bids = [bid("a", 1234567.89), bid("b", 1234568.01)]
    _, award = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "a"
    assert '1234567.89 USD (a p1: "Total price 1234567.89 USD")' in award.reasons[0]


def test_price_tie_between_lowest_eligible_bids():
    bids = [bid("a", 100), bid("b", 100), bid("c", 200)]
    _, award = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert "tie" in award.reasons[0]
    assert len(award.open_items) == 2
    assert all("p1" in item for item in award.open_items)


def test_tie_with_an_ineligible_bid_does_not_block_award():
    bids = [bid("a", 100), bid("b", 100)]
    findings = checked(bids)
    findings["a"] = [finding("a", "deviates")]
    _, award = level_bids([requirement()], bids, findings)
    assert award.bidder == "b"


@pytest.mark.parametrize("count", [0, 1])
def test_fewer_than_two_bids(count):
    bids = [bid("a", 100)][:count]
    _, award = level_bids([requirement()], bids, checked(bids))
    human(award)
    assert "one bid, no competition" in award.reasons


def test_eight_bids_build_a_rectangular_cited_table():
    bids = [bid(f"bid{i}", 100 + i) for i in range(8)]
    requirements = [requirement(), requirement("R2")]
    findings = {b.bidder: [finding(b.bidder), finding(b.bidder, "deviates", "R2")] for b in bids}
    findings["bid0"][1] = finding("bid0", id="R2")
    rows, award = level_bids(requirements, bids, findings)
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
    _, award = level_bids([requirement(), requirement("R2")], bids, findings)
    assert award.bidder == "a" and award.confidence == 0.72


def test_words_handoff_keeps_reading_confidence_in_the_table():
    bids = [bid("a", 100), bid("b", 200)]
    findings = checked(bids)
    reading = findings["a"][0].model_copy(update={
        "verdict": "needs_human", "confidence": 0.69, "decided_by": "model",
        "reason": "model reading needs review",
    })
    findings["a"] = [reading]
    findings["b"] = [reading.model_copy(update={"doc": "b", "evidence": None})]
    rows, award = level_bids([requirement()], bids, findings)
    assert all(cell.finding.confidence == 0.69 for cell in rows[0].cells)
    human(award)


@pytest.mark.parametrize("verdict", ["deviates", "missing", "needs_human"])
def test_every_blocking_verdict_excludes_a_bid(verdict):
    bids = [bid("a", 100), bid("b", 200)]
    findings = checked(bids)
    findings["a"] = [finding("a", verdict)]
    _, award = level_bids([requirement()], bids, findings)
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
    rows, award = level_bids([requirement()], bids, findings)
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
    _, award = level_bids([requirement()], bids, checked(bids))
    assert award.bidder == "b"
    assert "Total price 100 USD" not in str(award.reasons)


def test_shared_gap_blocks_even_if_another_requirement_is_met():
    bids = [bid("a", 100), bid("b", 200)]
    rows, award = level_bids([requirement(), requirement("R2")], bids, checked(bids))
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
    _, award = level_bids(requirements, bids, findings)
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
    rows, _ = level_bids([requirement()], bids, checked(bids))
    rows[0].cells[0].finding.evidence.verified = False
    assert to_table(rows, list(reversed(bids)))[1] == ["R1", "complies (p2)", "complies"]


def test_generated_output_uses_screening_language():
    bids = [bid("a", 100), bid("b", 200)]
    rows, award = level_bids([requirement()], bids, {})
    output = str(to_table(rows, bids)) + award.model_dump_json()
    assert all(word not in output.lower() for word in ["unsafe", "fails", "violation", "non-compliant"])
