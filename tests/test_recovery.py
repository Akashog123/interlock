"""Recovery options for late items, chosen in code from supplied, cited offers."""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from itertools import product
from math import ceil
from pathlib import Path

import pytest

from interlock import dates, recovery
from interlock.schema import (
    CONFIDENCE,
    Cite,
    DateItem,
    Evidence,
    Finding,
    InterfaceResult,
    PackageValue,
    RecoveryOffer,
)

TODAY = date(2026, 12, 8)
ROS = date(2027, 6, 1)  # 175 days after TODAY: an offer meets it when its long lead is at most 25 weeks
CASES = json.loads((Path(__file__).parent / "fixtures" / "recovery" / "cases.json").read_text(encoding="utf-8"))


def item(name: str = "T1", minimum: float = 20, maximum: float = 30) -> DateItem:
    return DateItem(item=name, required_on_site=ROS, lead_time_weeks_min=minimum, lead_time_weeks_max=maximum,
                    cite=Cite(doc="schedule", page=1, quote=f"{minimum} to {maximum} weeks", verified=True))


def offer(spec: dict) -> RecoveryOffer:
    """An offer from a fixture row: firm premiums are quoted, estimates approved, 'none' neither."""
    basis = spec.get("basis", "firm")
    premium = spec.get("premium")
    doc = f"{spec.get('item', 'T1')}_{spec.get('kind', 'expedite')}"
    valid = spec.get("valid_until")
    return RecoveryOffer(
        item=spec.get("item", "T1"), kind=spec.get("kind", "expedite"), party=spec.get("party", "supplier"),
        lead_time_weeks_min=spec.get("min", 18), lead_time_weeks_max=spec.get("max", 22),
        lead_time_cite=Cite(doc=doc, page=1, quote="lead time", verified=spec.get("lead_cited", True)),
        premium=premium, currency=spec.get("currency", "USD") if premium is not None else None,
        premium_cite=Cite(doc=doc, page=2, quote=f"premium {premium}", verified=True)
        if basis == "firm" and premium is not None else None,
        approved_by="J. Rivera" if basis == "estimate" else None,
        approved_on=date(2026, 12, 7) if basis == "estimate" else None,
        valid_until=date.fromisoformat(valid) if valid else None,
        valid_cite=Cite(doc=doc, page=3, quote=f"valid until {valid}", verified=True)
        if valid and spec.get("valid_cited", True) else None,
        substitute_findings=spec.get("findings", []), substitute_screens=spec.get("screens", []))


def finding(rid: str, verdict: str, confidence: float) -> Finding:
    return Finding(requirement_id=rid, doc="substitute", verdict=verdict, confidence=confidence, decided_by="code",
                   reason="checked", evidence=Evidence(doc="substitute", page=1, quote="value", verified=True))


def screen(key: str, state: str) -> InterfaceResult:
    rule, pair = key.split(":")
    left, right = pair.split("->")
    return InterfaceResult(rule=rule, from_package=left, to_package=right, state=state, confidence=0.9)


def scenario(case: dict):
    items = [item(i["item"], i.get("min", 20), i.get("max", 30)) for i in case.get("items", [{"item": "T1"}])]
    findings = [finding(rid, verdict, conf) for rid, (verdict, conf) in case.get("findings", {}).items()]
    screens = [screen(key, state) for key, state in case.get("screens", {}).items()]
    return items, [offer(o) for o in case["offers"]], findings, screens


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_labelled_recovery_cases(case):
    items, offers, findings, screens = scenario(case)
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers, findings, screens)
    expect = case["expect"]
    price_only = bool(plan.open_items) and all(recovery.WHOLE_PRICE in text for text in plan.open_items)
    state = "price_check" if price_only and plan.state == "needs_human" else plan.state
    assert (state, plan.picks, plan.total_premium) == (expect["state"], expect["picks"], expect["total"]), plan
    if plan.state == "firm":
        assert plan.confidence == CONFIDENCE["recovery_firm"] and not plan.open_items
    else:
        assert plan.open_items


def test_offer_evidence_never_falls_back_to_shared_findings():
    items, offers, findings, screens = scenario({
        "offers": [{"kind": "substitute", "findings": ["R014"], "premium": 1}],
        "findings": {"R014": ["complies", 0.95]},
    })
    result = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers, findings, screens,
                           evidence={})
    assert not result.picks and "R014 was not checked" in result.lines[0]


def test_lines_name_the_party_premium_cite_and_validity():
    items, offers, _, _ = scenario({"offers": [{"premium": 18000, "min": 10, "max": 14, "valid_until": "2026-12-20"}]})
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert ("Supplier: confirm the 14-week expedite for T1 at USD 18,000 (T1_expedite p2), valid until 2026-12-20"
            in plan.lines)


def test_estimate_pick_shows_the_plan_at_estimate_confidence():
    items, offers, _, _ = scenario({"offers": [{"premium": 9000, "basis": "estimate"}]})
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert plan.state == "needs_human" and plan.confidence == CONFIDENCE["recovery_estimate"] == 0.75
    assert any("buyer estimate approved by J. Rivera on 2026-12-07" in line for line in plan.lines)


def test_unpriced_offer_drafts_a_question_to_its_party():
    items, offers, _, _ = scenario({"offers": [{"premium": 10000}, {"basis": "none", "party": "engineer",
                                                                   "kind": "resequence"}]})
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert any(text.startswith("Engineer: please price the resequence for T1") for text in plan.open_items)


def test_investigate_substitute_gives_the_reason():
    case = next(c for c in CASES if c["name"].startswith("substitute with an INVESTIGATE"))
    items, offers, findings, screens = scenario(case)
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers, findings, screens)
    assert any("not eligible" in line and "fault_duty:T1->MSB1 is INVESTIGATE" in line for line in plan.lines)


def test_expired_offer_is_listed_not_used():
    items, offers, _, _ = scenario({"offers": [{"premium": 4000, "valid_until": "2026-12-01"}]})
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert any("expired on 2026-12-01" in line for line in plan.lines)


def test_liquidated_damages_line_only_with_a_verified_clause():
    items, offers, _, _ = scenario({"offers": [{"premium": 10000}]})
    results = dates.date_consequence(items, TODAY)
    ld = PackageValue(value=500, unit="USD", cite=Cite(doc="contract", page=9, quote="Liquidated damages: USD 500 per day", verified=True))
    plan = recovery.plan(items, results, TODAY, offers, ld_per_day=ld, ld_checked=True)
    # Late by 35 days at the long lead time (spare -35): avoided LD 35 x 500 = 17,500.
    assert ("T1: premium USD 10,000 vs liquidated damages USD 500/day × 35 days avoided = USD 17,500 "
            "(contract p9; a person confirms the clause has no cap, condition or tier)") in plan.lines
    ld.cite.verified = False
    plan = recovery.plan(items, results, TODAY, offers, ld_per_day=ld, ld_checked=True)
    bare = recovery.plan(items, results, TODAY, offers)
    assert not any("vs liquidated damages" in line for line in plan.lines)
    assert "liquidated damages not compared: quote not verified" in plan.lines
    assert plan.state == bare.state and plan.open_items == bare.open_items and plan.picks == bare.picks


def test_too_many_combinations_go_to_a_person():
    items = [item(f"I{n}") for n in range(13)]
    offers = [offer({"item": f"I{n}", "premium": p}) for n in range(13) for p in (1000, 2000)]
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert plan.state == "needs_human" and plan.picks == []
    assert any("too many offers to compare" in text for text in plan.open_items)


def test_no_offers_leaves_date_output_identical():
    from interlock import service
    items = [item().model_copy(update={"cite": None})]
    plain = service.date_consequence(items, TODAY)
    named = service.date_consequence(items, TODAY, offers=None, findings=None, screens=None, ld_per_day=None)
    assert plain.error is None and plain.recovery is None
    assert plain.model_dump_json(exclude={"run"}) == named.model_dump_json(exclude={"run"})
    assert "recovery" not in plain.model_dump_json()


def test_service_rechecks_offer_cites(tmp_path, monkeypatch):
    from interlock import service
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    path = tmp_path / "ours_offer.json"
    path.write_text(json.dumps([("Expedite: 14 weeks after approval.\nExpedite premium USD 18,000.\n"
                                 "Offer valid until 20 December 2026.")]), encoding="utf-8")
    doc = str(path)

    def offered(quote: str) -> RecoveryOffer:
        return RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=14,
                             lead_time_weeks_max=14, lead_time_cite=Cite(doc=doc, page=1, quote="14 weeks", verified=True),
                             premium=18000, currency="USD",
                             premium_cite=Cite(doc=doc, page=1, quote=quote, verified=True))

    items = [item().model_copy(update={"cite": None})]
    good = service.date_consequence(items, TODAY, offers=[offered("Expedite premium USD 18,000.")])
    assert good.error is None and good.recovery is not None
    assert good.recovery.picks and good.recovery.total_premium == 18000
    assert good.recovery.open_items == [("Supplier: confirm USD 18,000 is the whole price of the expedite for T1, "
                                         "with no unit, period or condition elsewhere in the offer")]
    forged = service.date_consequence(items, TODAY, offers=[offered("Expedite premium USD 12,000.")])
    assert forged.recovery is not None and forged.recovery.state == "needs_human" and forged.recovery.picks == []


def _oracle(items: list[dict], offers: list[dict], today: date, ros: date):
    """Brute force from the rules alone: calendar days, no shared code with dates or recovery."""
    def on_time(weeks_max: float) -> bool:
        return ros - timedelta(days=ceil(weeks_max * 7)) >= today

    late = [i["item"] for i in items if not on_time(i["max"])]
    if not late:
        return "firm", [], None
    options: dict[str, list[tuple[int, dict]]] = {name: [] for name in late}
    blocked = False
    for n, o in enumerate(offers, 1):
        if o["item"] not in options or not on_time(o["max"]) or not o["lead_cited"]:
            continue
        if o["valid_until"] is not None and (not o["valid_cited"] or o["valid_until"] < today):
            continue
        if o["basis"] == "none":
            blocked = True
            continue
        options[o["item"]].append((n, o))
    choices = [options[name] for name in late if options[name]]
    if not choices:
        return "needs_human", [], None
    if len({o["currency"] for opts in choices for _, o in opts}) > 1:
        return "needs_human", [], None
    best = None
    for combo in product(*choices):
        key = (sum(o["premium"] for _, o in combo), sum(o["basis"] == "estimate" for _, o in combo),
               [n for n, _ in combo])
        best = key if best is None or key < best else best
    if best is None:
        return "needs_human", [], None
    picks = [f"{offers[n - 1]['item']}: expedite offer {n}" for n in best[2]]
    firm = len(choices) == len(late) and not best[1] and not blocked
    return ("firm" if firm else "needs_human"), picks, best[0]


def test_matches_brute_force_oracle_on_random_cases():
    rng = random.Random(20261208)
    for _ in range(400):
        names = [f"I{n}" for n in range(rng.randint(1, 3))]
        items = [{"item": name, "max": rng.choice([20, 24, 25, 26, 30])} for name in names]
        offers = []
        for _ in range(rng.randint(0, 6)):
            offers.append({
                "item": rng.choice(names + ["X9"]), "max": rng.choice([14, 22, 25, 26, 28]),
                "premium": rng.choice([0, 1000, 2500, 4000, 10000]), "basis": rng.choice(["firm", "estimate", "none"]),
                "currency": rng.choice(["USD"] * 9 + ["EUR"]), "lead_cited": rng.random() > 0.1,
                "valid_until": rng.choice([None, None, TODAY - timedelta(days=1), TODAY, TODAY + timedelta(days=5)]),
                "valid_cited": rng.random() > 0.2})
        expected = _oracle(items, offers, TODAY, ROS)
        if expected[0] == "firm" and expected[2]:  # a paid plan waits for the supplier's price check
            expected = ("needs_human", *expected[1:])
        schedule = [item(i["item"], min(10, i["max"]), i["max"]) for i in items]
        built = [offer({**o, "min": min(10, o["max"]), "valid_until": o["valid_until"] and str(o["valid_until"])})
                 for o in offers]
        plan = recovery.plan(schedule, dates.date_consequence(schedule, TODAY), TODAY, built)
        assert (plan.state, plan.picks, plan.total_premium) == expected, (items, offers, plan)


def test_service_validity_quote_must_print_the_date(tmp_path, monkeypatch):
    """A real "valid until" quote with a different date cannot extend the offer."""
    from interlock import service
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    path = tmp_path / "ours_offer.json"
    path.write_text(json.dumps([("Expedite: 14 weeks after approval.\nExpedite premium USD 18,000.\n"
                                "Offer valid until 1 December 2026.")]), encoding="utf-8")
    doc = str(path)

    def offered(valid_until: date) -> RecoveryOffer:
        return RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=14,
                             lead_time_weeks_max=14, lead_time_cite=Cite(doc=doc, page=1, quote="14 weeks", verified=True),
                             premium=18000, currency="USD",
                             premium_cite=Cite(doc=doc, page=1, quote="Expedite premium USD 18,000.", verified=True),
                             valid_until=valid_until,
                             valid_cite=Cite(doc=doc, page=1, quote="Offer valid until 1 December 2026.", verified=True))

    items = [item().model_copy(update={"cite": None})]
    stretched = service.date_consequence(items, TODAY, offers=[offered(date(2027, 12, 31))])
    assert stretched.recovery is not None and stretched.recovery.picks == []
    assert any("validity date not quoted" in line for line in stretched.recovery.lines)
    honest = service.date_consequence(items, date(2026, 11, 20), offers=[offered(date(2026, 12, 1))])
    assert honest.recovery is not None and honest.recovery.state in {"firm", "needs_human"}
    assert not any("validity date not quoted" in line for line in honest.recovery.lines)


def test_expedite_on_open_findings_keeps_the_pick_and_asks_the_engineer():
    items = [item().model_copy(update={"open_findings": ["R014", "R015"]})]
    offers = [offer({"premium": 10000})]
    results = dates.date_consequence(items, TODAY)
    ld = PackageValue(value=500, unit="USD", cite=Cite(doc="contract", page=9, quote="Liquidated damages: USD 500 per day", verified=True))
    plan = recovery.plan(items, results, TODAY, offers, ld_per_day=ld, ld_checked=True)
    assert plan.state == "needs_human" and plan.confidence == CONFIDENCE["award_needs_human"]
    assert plan.picks == ["T1: expedite offer 1"] and plan.total_premium == 10000
    assert plan.open_items == [
        "Engineer: clear R014, R015 on T1 before paying for the expedite: the dates assume 1 resubmittal round"]
    assert ("T1: premium USD 10,000 vs liquidated damages USD 500/day × 35 days avoided = USD 17,500 "
            "(contract p9; a person confirms the clause has no cap, condition or tier)") in plan.lines


def test_open_findings_use_plural_rounds():
    items = [item().model_copy(update={"open_findings": ["R1"], "resubmittal_cycles": 2})]
    offers = [offer({"premium": 4000, "kind": "air_freight"})]
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert plan.state == "needs_human"
    assert plan.picks == ["T1: air_freight offer 1"] and plan.total_premium == 4000
    assert plan.open_items == [
        "Engineer: clear R1 on T1 before paying for the air freight: the dates assume 2 resubmittal rounds"]


def test_open_findings_with_zero_resubmittal_rounds_omit_the_dates_clause():
    items = [item().model_copy(update={"open_findings": ["R1"], "resubmittal_cycles": 0})]
    offers = [offer({"premium": 4000})]
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert plan.state == "needs_human" and plan.picks == ["T1: expedite offer 1"]
    assert plan.open_items == ["Engineer: clear R1 on T1 before paying for the expedite"]


def test_quoted_expedite_without_open_findings_waits_only_for_the_price():
    items, offers, _, _ = scenario({"offers": [{"premium": 10000}]})
    assert items[0].open_findings == []
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert plan.state == "needs_human" and plan.picks == ["T1: expedite offer 1"]
    assert len(plan.open_items) == 1 and recovery.WHOLE_PRICE in plan.open_items[0]


def test_substitute_pick_on_open_findings_keeps_only_the_confirm_items():
    case = next(c for c in CASES if c["name"].startswith("substitute that complies and passes"))
    items, offers, findings, screens = scenario(case)
    items = [row.model_copy(update={"open_findings": ["R014", "R015"], "resubmittal_cycles": 2}) for row in items]
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers, findings, screens)
    assert plan.picks == ["T1: substitute offer 2"] and plan.state == "needs_human"
    assert plan.open_items == [(
        "Supplier: confirm the substitute for T1 complies (R7, fault_duty:T1->MSB1): those verdicts "
        "were supplied with the offer, not decided here"), (
        "Supplier: confirm USD 5,000 is the whole price of the substitute for T1, with no unit, period or "
        "condition elsewhere in the offer")]


def test_each_quoted_pick_keeps_its_price_check_when_another_item_is_open():
    items = [item("T1"), item("G1")]
    offers = [offer({"premium": 12000}), offer({"item": "G1", "premium": 5000, "basis": "estimate"})]
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers)
    assert plan.state == "needs_human" and len(plan.open_items) == 2
    assert [text for text in plan.open_items if recovery.WHOLE_PRICE in text] == [(
        "Supplier: confirm USD 12,000 is the whole price of the expedite for T1, with no unit, period or "
        "condition elsewhere in the offer")]


def test_engineer_line_is_only_on_the_expedite_beside_a_substitute():
    items = [item("T1").model_copy(update={"open_findings": ["R014"]}),
             item("G1").model_copy(update={"open_findings": ["R9"]})]
    offers = [offer({"kind": "substitute", "premium": 5000, "findings": ["R7"],
                     "screens": ["fault_duty:T1->MSB1"]}),
              offer({"item": "G1", "premium": 3000})]
    findings, screens = [finding("R7", "complies", 0.95)], [screen("fault_duty:T1->MSB1", "PASS")]
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers, findings, screens)
    assert plan.picks == ["T1: substitute offer 1", "G1: expedite offer 2"]
    assert [text for text in plan.open_items if text.startswith("Engineer: clear ")] == [
        "Engineer: clear R9 on G1 before paying for the expedite: the dates assume 1 resubmittal round"]


def test_substitute_pick_names_the_supplied_verdicts():
    case = next(c for c in CASES if c["name"].startswith("substitute that complies and passes"))
    items, offers, findings, screens = scenario(case)
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, offers, findings, screens)
    assert plan.state == "needs_human"
    assert any("R7, fault_duty:T1->MSB1" in text and "supplied with the offer" in text for text in plan.open_items)


def test_verified_weekly_quote_prints_no_damages_line():
    items, offers, _, _ = scenario({"offers": [{"premium": 10000}]})
    results = dates.date_consequence(items, TODAY)
    bare = recovery.plan(items, results, TODAY, offers)
    ld = PackageValue(value=500, unit="USD", cite=Cite(doc="contract", page=9, quote="USD 500 per week", verified=True))
    plan = recovery.plan(items, results, TODAY, offers, ld_per_day=ld, ld_checked=True)
    assert plan.picks
    assert not any("vs liquidated damages" in line for line in plan.lines)
    assert ("liquidated damages not compared: damages quote is not one plain daily rate "
            '("Liquidated damages: <amount> per day" and nothing else): compare by hand') in plan.lines
    assert plan.state == bare.state and plan.open_items == bare.open_items and plan.picks == bare.picks


def test_damages_not_compared_when_currency_differs_or_the_premium_is_an_estimate():
    items, offers, _, _ = scenario({"offers": [{"premium": 10000}]})
    results = dates.date_consequence(items, TODAY)
    bare = recovery.plan(items, results, TODAY, offers)
    other = PackageValue(value=500, unit="EUR", cite=Cite(doc="contract", page=9, quote="Liquidated damages: EUR 500 per day", verified=True))
    plan = recovery.plan(items, results, TODAY, offers, ld_per_day=other, ld_checked=True)
    assert "liquidated damages not compared: currency differs from the premiums" in plan.lines
    assert not any("vs liquidated damages" in line for line in plan.lines)
    assert plan.state == bare.state and plan.open_items == bare.open_items and plan.picks == bare.picks
    outside = recovery.plan(items, results, TODAY, offers, ld_per_day=PackageValue(
        value=500, unit="USD", cite=Cite(doc="contract", page=9, quote="Liquidated damages: USD 500 per day", verified=True)), ld_checked=True,
        ld_reason=recovery.OUTSIDE_MANIFEST)
    assert "liquidated damages not compared: document outside the manifest folder" in outside.lines
    assert not any("vs liquidated damages" in line for line in outside.lines)
    assert outside.state == bare.state and outside.open_items == bare.open_items
    items, offers, _, _ = scenario({"offers": [{"premium": 9000, "basis": "estimate"}]})
    results = dates.date_consequence(items, TODAY)
    bare = recovery.plan(items, results, TODAY, offers)
    estimate = PackageValue(value=500, unit="USD", cite=Cite(doc="contract", page=9, quote="Liquidated damages: USD 500 per day",
                                                             verified=True))
    plan = recovery.plan(items, results, TODAY, offers, ld_per_day=estimate, ld_checked=True)
    assert plan.picks
    assert "liquidated damages not compared: the pick's premium is an estimate" in plan.lines
    assert not any("vs liquidated damages" in line for line in plan.lines)
    assert plan.state == bare.state and plan.open_items == bare.open_items and plan.picks == bare.picks


@pytest.mark.parametrize(("quote", "prints"), [
    ("Liquidated damages USD 2,500 per week", False),
    ("Liquidated damages USD 2,500 per month", False),
    ("Liquidated damages USD 2,500 lump sum", False),
    ("Liquidated damages: USD 2,500 per calendar day of late delivery", True),
])
def test_damages_line_needs_a_daily_quote(tmp_path, monkeypatch, quote, prints):
    from interlock import service
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    page = tmp_path / "ours_contract.json"
    page.write_text(json.dumps([f"14 to 14 weeks.\nExpedite premium USD 10,000.\n{quote}"]), encoding="utf-8")
    doc = str(page)
    items = [item().model_copy(update={"cite": None})]
    offered = RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=14,
                            lead_time_weeks_max=14, lead_time_cite=Cite(doc=doc, page=1, quote="14 to 14 weeks"),
                            premium=10000, currency="USD",
                            premium_cite=Cite(doc=doc, page=1, quote="Expedite premium USD 10,000"))
    ld = PackageValue(value=2500, unit="USD", cite=Cite(doc=doc, page=1, quote=quote))
    result = service.date_consequence(items, TODAY, offers=[offered], ld_per_day=ld)
    assert result.error is None and result.recovery is not None
    compared = [line for line in result.recovery.lines if "vs liquidated damages" in line]
    assert bool(compared) is prints
    if not prints:
        assert result.recovery.picks  # the offer still stands; only the damages line is withheld
        assert [line for line in result.recovery.lines if line.startswith("liquidated damages not compared:")] == [
            'liquidated damages not compared: damages quote is not one plain daily rate ("Liquidated damages: <amount> per day" and nothing else): compare by hand']
        plain = service.date_consequence(items, TODAY, offers=[offered])
        assert plain.recovery is not None
        assert result.recovery.state == plain.recovery.state
        assert result.recovery.open_items == plain.recovery.open_items
        assert result.recovery.picks == plain.recovery.picks


def test_damages_line_is_only_for_a_quoted_pick():
    items = [item("T1"), item("G1")]
    firm = offer({"item": "T1", "premium": 10000})
    estimate = offer({"item": "G1", "premium": 8000, "basis": "estimate"})
    ld = PackageValue(value=500, unit="USD", cite=Cite(doc="contract", page=9, quote="Liquidated damages: USD 500 per day", verified=True))
    plan = recovery.plan(items, dates.date_consequence(items, TODAY), TODAY, [firm, estimate], ld_per_day=ld, ld_checked=True)
    damages = [line for line in plan.lines if "vs liquidated damages" in line]
    assert plan.picks == ["T1: expedite offer 1", "G1: expedite offer 2"]
    assert len(damages) == 1 and damages[0].startswith("T1:")
    assert not any(line.startswith("liquidated damages not compared:") for line in plan.lines)


def test_a_verified_clause_without_the_page_check_prints_no_comparison():
    items, offers, _, _ = scenario({"offers": [{"premium": 10000}]})
    results = dates.date_consequence(items, TODAY)
    ld = PackageValue(value=500, unit="USD",
                      cite=Cite(doc="contract", page=9, quote="Liquidated damages: USD 500 per day", verified=True))
    plan = recovery.plan(items, results, TODAY, offers, ld_per_day=ld)
    assert not any("vs liquidated damages" in line for line in plan.lines)
    assert "liquidated damages not compared: the clause was not checked on its page" in plan.lines
