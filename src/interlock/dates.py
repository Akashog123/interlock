"""Calendar arithmetic for procurement order-by ranges."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from math import isfinite

from interlock.schema import CONFIDENCE, DateItem, DateResult


def _days(weeks: float) -> int:
    """Round decimal week inputs upward without binary float rounding drift."""
    return int((Decimal(str(weeks)) * 7).to_integral_value(rounding=ROUND_CEILING))


def date_consequence(items: list[DateItem], today: date) -> list[DateResult]:
    """Return conservative order-by dates using the caller's evaluation date."""
    results = []
    for item in items:
        if not isfinite(item.lead_time_weeks_min) or not isfinite(item.lead_time_weeks_max):
            raise ValueError("lead times must be finite")
        if item.lead_time_weeks_min > item.lead_time_weeks_max:
            raise ValueError("minimum lead time must not exceed maximum lead time")
        short_days = _days(item.lead_time_weeks_min)
        long_days = _days(item.lead_time_weeks_max)
        try:
            earliest = item.required_on_site - timedelta(days=long_days + item.review_days)
            latest = item.required_on_site - timedelta(days=short_days + item.review_days)
        except OverflowError:
            raise ValueError("order-by date is outside the supported calendar range") from None
        spare_min, spare_max = (earliest - today).days, (latest - today).days
        state = "past_order_by" if spare_max < 0 else "at_risk" if spare_min < 0 else "on_track"
        cited = item.cite is not None and item.cite.verified
        source = (f"lead time from {item.cite.doc}, page {item.cite.page}" if item.cite is not None and cited else
                  "lead time typed by the caller, no cite")
        calc = (
            f"earliest: {item.required_on_site} - ceil({item.lead_time_weeks_max} weeks * 7) "
            f"({long_days} days) - {item.review_days} review days = {earliest}; "
            f"latest: {item.required_on_site} - ceil({item.lead_time_weeks_min} weeks * 7) "
            f"({short_days} days) - {item.review_days} review days = {latest}; "
            f"spare days: {earliest} - {today} = {spare_min}, {latest} - {today} = {spare_max}; "
            f"calendar days, no holidays; {source}"
        )
        results.append(DateResult(item=item.item, order_by_earliest=earliest, order_by_latest=latest,
                                  spare_days_min=spare_min, spare_days_max=spare_max, state=state, calc=calc,
                                  confidence=CONFIDENCE["code_calc" if item.cite is not None and cited else "code_calc_uncited"]))
    return results
