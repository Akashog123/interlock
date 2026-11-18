"""Hand calculations and date boundaries from BUILD_PLAN section 4."""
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
