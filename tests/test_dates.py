"""Hand calculations and date boundaries for lead times, review rounds and order-by dates."""
from datetime import date

import pytest

from interlock.dates import date_consequence
from interlock.schema import CONFIDENCE, Cite, DateItem


def item(**changes) -> DateItem:
    fields = {"item": "equipment", "required_on_site": date(2027, 3, 1),
                  "lead_time_weeks_min": 4, "lead_time_weeks_max": 6, "review_days": 3}
    return DateItem(**(fields | changes))


def test_hand_worked_range_and_arithmetic():
    result = date_consequence([item()], date(2027, 1, 1))[0]
    assert result.order_by_earliest == date(2027, 1, 15)  # March 1 - 42 - 3
    assert result.order_by_latest == date(2027, 1, 29)  # March 1 - 28 - 3
    assert (result.spare_days_min, result.spare_days_max) == (14, 28)
    assert result.state == "on_track"
    for text in ["2027-03-01", "42 days", "28 days", "3 review days", "2027-01-15", "2027-01-29", "2027-01-01", "calendar days, no holidays"]:
        assert text in result.calc


@pytest.mark.parametrize("verified", [True, False, None])
def test_confidence_and_lead_time_assumption_follow_verified_cite(verified):
    cite = None if verified is None else Cite(doc="ours_lead_time", page=2,
                                             quote="Lead time: 4 to 6 weeks", verified=verified)
    result = date_consequence([item(cite=cite)], date(2027, 1, 1))[0]
    assert result.confidence == CONFIDENCE["code_calc" if verified else "code_calc_uncited"]
    source = "lead time from ours_lead_time, page 2" if verified else "lead time typed by the caller, no cite"
    assert result.calc.count(source) == 1
    assert result.order_by_earliest == date(2027, 1, 15)
    assert result.order_by_latest == date(2027, 1, 29)


def test_min_greater_than_max_is_a_plain_validation_error():
    with pytest.raises(ValueError, match="minimum lead time must not exceed maximum lead time"):
        date_consequence([item(lead_time_weeks_min=7)], date(2027, 1, 1))


@pytest.mark.parametrize("today, state, spare", [
    (date(2027, 1, 14), "on_track", (1, 15)),
    (date(2027, 1, 15), "on_track", (0, 14)),
    (date(2027, 1, 16), "at_risk", (-1, 13)),
    (date(2027, 1, 29), "at_risk", (-14, 0)),
    (date(2027, 1, 30), "past_order_by", (-15, -1)),
])
def test_injectable_today_and_state_boundaries(today, state, spare):
    result = date_consequence([item()], today)[0]
    assert result.state == state
    assert (result.spare_days_min, result.spare_days_max) == spare
    assert str(today) in result.calc


def test_review_days_move_both_ends_and_spares():
    today = date(2027, 1, 1)
    original, rework = date_consequence([item(review_days=0), item(review_days=10)], today)
    assert (original.order_by_earliest - rework.order_by_earliest).days == 10
    assert (original.order_by_latest - rework.order_by_latest).days == 10
    assert rework.spare_days_min == original.spare_days_min - 10
    assert rework.spare_days_max == original.spare_days_max - 10


@pytest.mark.parametrize("weeks, days", [(0, 0), (0.01, 1), (0.1, 1), (1.1, 8), (1.25, 9), (1.5, 11), (2.01, 15)])
def test_fractional_weeks_round_up_to_calendar_days(weeks, days):
    result = date_consequence([item(lead_time_weeks_min=weeks, lead_time_weeks_max=weeks, review_days=0)], date(2027, 1, 1))[0]
    assert (date(2027, 3, 1) - result.order_by_earliest).days == days
    assert result.order_by_earliest == result.order_by_latest


def test_zero_lead_time_on_required_day_is_on_track():
    result = date_consequence([item(lead_time_weeks_min=0, lead_time_weeks_max=0, review_days=0)], date(2027, 3, 1))[0]
    assert (result.spare_days_min, result.spare_days_max) == (0, 0)
    assert result.state == "on_track"


def test_calendar_days_include_weekends_and_leap_day():
    result = date_consequence([item(required_on_site=date(2028, 3, 1), lead_time_weeks_min=1, lead_time_weeks_max=1, review_days=1)], date(2028, 2, 22))[0]
    assert result.order_by_earliest == result.order_by_latest == date(2028, 2, 22)
    assert "calendar days, no holidays" in result.calc


def test_multiple_items_preserve_order_and_leave_inputs_unchanged():
    items = [item(item="first"), item(item="second", review_days=8)]
    before = [i.model_dump() for i in items]
    results = date_consequence(items, date(2027, 1, 1))
    assert [r.item for r in results] == ["first", "second"]
    assert [i.model_dump() for i in items] == before
    assert date_consequence([], date(2027, 1, 1)) == []


def test_nonfinite_lead_time_has_a_plain_validation_error():
    with pytest.raises(ValueError, match="lead times must be finite"):
        date_consequence([item(lead_time_weeks_max=float("inf"))], date(2027, 1, 1))


def test_date_underflow_has_a_plain_validation_error():
    with pytest.raises(ValueError, match="outside the supported calendar range"):
        date_consequence([item(required_on_site=date.min)], date(2027, 1, 1))


def test_no_findings_preserve_every_existing_field():
    result = date_consequence([item(resubmittal_cycles=9, supplier_days=7)], date(2027, 1, 1))[0]
    assumptions = ("; lead time basis not stated: counted from approval, the later event"
                   "; review period typed by the caller")
    assert result.model_dump(include={"item", "order_by_earliest", "order_by_latest",
                                     "spare_days_min", "spare_days_max", "state", "calc", "confidence"}) == {
        "item": "equipment", "order_by_earliest": date(2027, 1, 15),
        "order_by_latest": date(2027, 1, 29), "spare_days_min": 14, "spare_days_max": 28,
        "state": "on_track", "confidence": CONFIDENCE["code_calc_uncited"],
        "calc": "earliest: 2027-03-01 - ceil(6 weeks * 7) (42 days) - 3 review days = 2027-01-15; "
                "latest: 2027-03-01 - ceil(4 weeks * 7) (28 days) - 3 review days = 2027-01-29; "
                "spare days: 2027-01-15 - 2027-01-01 = 14, 2027-01-29 - 2027-01-01 = 28; "
                "calendar days, no holidays; lead time typed by the caller, no cite" + assumptions,
    }
    assert result.approve_by == date(2027, 1, 18)
    assert result.submit_by == result.order_by_earliest
    assert result.cycles == result.rank == 1
    assert result.drivers == ["lead time 6 weeks from approval (42 days)",
                              "first review 3 days, typed by the caller"]


def test_one_open_finding_costs_another_21_day_review():
    clean, opened = date_consequence([item(review_days=21), item(review_days=21, open_findings=["R1"])],
                                    date(2026, 12, 1))
    assert opened.approve_by == clean.approve_by == date(2027, 1, 18)
    assert clean.submit_by == date(2026, 12, 28)
    assert opened.submit_by == opened.order_by_earliest == date(2026, 12, 7)
    assert opened.order_by_latest == date(2026, 12, 21)
    assert (opened.spare_days_min, opened.spare_days_max) == (6, 20)
    assert opened.cycles == 2
    assert "1 resubmittal(s) for open findings R1 (21 days)" in opened.drivers
    assert "supplier turnaround not included" in opened.drivers


def test_two_resubmittals_include_supplier_turnaround_and_sort_drivers():
    result = date_consequence([item(review_days=21, open_findings=["R1", "R2"],
                                    resubmittal_cycles=2, supplier_days=7)], date(2026, 11, 1))[0]
    assert result.cycles == 3
    assert result.approve_by == date(2027, 1, 18)
    assert result.submit_by == result.order_by_earliest == date(2026, 11, 2)
    assert result.order_by_latest == date(2026, 11, 16)
    assert (result.spare_days_min, result.spare_days_max) == (1, 15)
    assert result.drivers == ["2 resubmittal(s) for open findings R1, R2 (56 days)",
                              "lead time 6 weeks from approval (42 days)",
                              "first review 21 days, typed by the caller"]
    assert "21 days * 3 cycles + 7 supplier days * 2 resubmittals = 77 days" in result.calc


@pytest.mark.parametrize("basis", ["approval", "order", "unknown"])
def test_clock_basis_keeps_conservative_dates(basis):
    result = date_consequence([item(lead_time_basis=basis, review_days=21, open_findings=["R1"],
                                    supplier_days=7)], date(2026, 12, 1))[0]
    assert result.approve_by == date(2027, 1, 18)
    assert result.submit_by == date(2026, 11, 30)  # 49 review/turnaround days
    assert ("lead time basis not stated: counted from approval, the later event" in result.calc) == (basis == "unknown")
    if basis == "order":
        assert result.drivers[0] == "lead time 6 weeks from the order (42 days)"
        assert result.drivers[-1] == ("lead time counts from the order: if the factory starts before approval, "
                                      "dates move later by up to 49 days")


@pytest.mark.parametrize("verified", [True, False, None])
def test_review_citation_and_lead_citation_are_independent(verified):
    lead = Cite(doc="ours_lead", page=2, quote="4 to 6 weeks", verified=True)
    review = None if verified is None else Cite(doc="ours_review", page=3, quote="3 days", verified=verified)
    result = date_consequence([item(cite=lead, review_cite=review)], date(2027, 1, 1))[0]
    assert result.drivers[0] == "lead time 6 weeks from approval (42 days), ours_lead p. 2"
    assert result.drivers[1] == "first review 3 days, " + ("ours_review p. 3" if verified else "typed by the caller")
    assert ("review period typed by the caller" in result.calc) == (not verified)
    assert result.confidence == CONFIDENCE["code_calc"]


def test_unverified_lead_cite_is_not_printed_in_drivers():
    result = date_consequence([item(cite=Cite(doc="ours_unverified", page=2, quote="6 weeks"),
                                    review_days=0)], date(2027, 1, 1))[0]
    assert "ours_unverified" not in " ".join(result.drivers)
    assert "review period typed by the caller" not in result.calc
    assert result.confidence == CONFIDENCE["code_calc_uncited"]


@pytest.mark.parametrize("today, opened, expected", [
    (date(2027, 1, 30), False, "Past the order-by date even at the short lead time: ask the supplier to confirm a factory slot and an expedited date, or find an alternate."),
    (date(2027, 1, 30), True, "Past the order-by date even at the short lead time: ask the supplier to confirm a factory slot and an expedited date, or find an alternate. Resolve R1 first; each round costs 10 days."),
    (date(2027, 1, 16), False, "The long-lead date (2027-01-15) has passed: submit by 2027-01-29 and ask the supplier to confirm the 4-week lead time."),
    (date(2027, 1, 16), True, "The long-lead date (2027-01-05) has passed: submit by 2027-01-19 and ask the supplier to confirm the 4-week lead time. Resolve R1 before resubmitting; each round costs 10 days."),
    (date(2027, 1, 1), True, "Resolve R1 before 2027-01-05; each round costs 10 days."),
    (date(2027, 1, 1), False, "Submit by 2027-01-15."),
])
def test_each_buyer_action(today, opened, expected):
    result = date_consequence([item(open_findings=["R1"] if opened else [], supplier_days=7)], today)[0]
    assert result.action == expected


def test_ranking_uses_both_spares_and_stable_ties_without_reordering():
    results = date_consequence([item(item="first"), item(item="urgent", review_days=8),
                                item(item="tie"), item(item="shorter", lead_time_weeks_min=5)],
                               date(2027, 1, 1))
    assert [r.item for r in results] == ["first", "urgent", "tie", "shorter"]
    assert [r.rank for r in results] == [3, 1, 4, 2]


def test_many_finding_ids_are_abbreviated_in_action_and_driver():
    result = date_consequence([item(open_findings=[f"R{i}" for i in range(1, 8)])], date(2027, 1, 1))[0]
    ids = "R1, R2, R3, R4, R5 and 2 more"
    assert result.action == f"Resolve {ids} before 2027-01-12; each round costs 3 days."
    assert f"1 resubmittal(s) for open findings {ids} (3 days)" in result.drivers


def test_open_findings_with_zero_resubmittals_still_have_an_action():
    result = date_consequence([item(open_findings=["R1"], resubmittal_cycles=0)], date(2027, 1, 1))[0]
    assert result.cycles == 1
    assert result.submit_by == date(2027, 1, 15)
    assert result.action == "Resolve R1 before 2027-01-15; each round costs 3 days."
    assert not any("resubmittal(s)" in driver or "turnaround" in driver for driver in result.drivers)


def test_review_total_outside_calendar_range_is_a_plain_validation_error():
    with pytest.raises(ValueError, match="outside the supported calendar range"):
        date_consequence([item(open_findings=["R1"], supplier_days=10**20)], date(2027, 1, 1))
