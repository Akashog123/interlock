"""Calendar arithmetic for procurement order-by ranges."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from math import isfinite
from pathlib import Path

from interlock.schema import CONFIDENCE, Cite, DateItem, DateResult


def _source(cite: Cite) -> str:
    """Document name and page; never a local path in an output."""
    return f"{Path(cite.doc).name} p. {cite.page}"


def _days(weeks: float) -> int:
    """Round decimal week inputs upward without binary float rounding drift."""
    return int((Decimal(str(weeks)) * 7).to_integral_value(rounding=ROUND_CEILING))


def _finding_ids(ids: list[str]) -> str:
    """Keep the next action readable when a package has many open findings."""
    return ", ".join(ids[:5]) + (f" and {len(ids) - 5} more" if len(ids) > 5 else "")


def _action(item: DateItem, state: str, submit_by: date, latest: date) -> str:
    """Name the next buyer action and the cost of another comment round."""
    ids = _finding_ids(item.open_findings)
    days = item.review_days + item.supplier_days
    if state == "past_order_by":
        action = ("Past the order-by date even at the short lead time: ask the supplier to confirm "
                  "a factory slot and an expedited date, or find an alternate.")
        return action + (f" Resolve {ids} first; each round costs {days} days." if ids else "")
    if state == "at_risk":
        # At risk: the long-lead date has already passed; only the short lead time still meets the date.
        action = (f"The long-lead date ({submit_by}) has passed: submit by {latest} and ask the supplier "
                  f"to confirm the {item.lead_time_weeks_min:g}-week lead time.")
        return action + (f" Resolve {ids} before resubmitting; each round costs {days} days." if ids else "")
    if ids:
        return f"Resolve {ids} before {submit_by}; each round costs {days} days."
    return f"Submit by {submit_by}."


def _drivers(item: DateItem, long_days: int, resubmittals: int, review_total: int) -> list[str]:
    """Order the counted schedule components by days, then state clock caveats."""
    basis = "the order" if item.lead_time_basis == "order" else "approval"
    lead = f"lead time {item.lead_time_weeks_max:g} weeks from {basis} ({long_days} days)"
    if item.cite is not None and item.cite.verified:
        lead += f", {_source(item.cite)}"
    review_source = (_source(item.review_cite)
                     if item.review_cite is not None and item.review_cite.verified else "typed by the caller")
    drivers = [(long_days, lead), (item.review_days, f"first review {item.review_days} days, {review_source}")]
    if resubmittals:
        days = resubmittals * (item.review_days + item.supplier_days)
        drivers.append((days, (f"{resubmittals} resubmittal(s) for open findings "
                               f"{_finding_ids(item.open_findings)} ({days} days)")))
    ordered = [text for _, text in sorted(drivers, key=lambda driver: driver[0], reverse=True)]
    if resubmittals and item.supplier_days == 0:
        ordered.append("supplier turnaround not included")
    if item.lead_time_basis == "order":
        ordered.append("lead time counts from the order: if the factory starts before approval, "
                       f"dates move later by up to {review_total} days")
    return ordered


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
        resubmittals = item.resubmittal_cycles if item.open_findings else 0
        cycles = 1 + resubmittals
        review_total = item.review_days * cycles + item.supplier_days * resubmittals
        try:
            approve_by = item.required_on_site - timedelta(days=long_days)
            earliest = approve_by - timedelta(days=review_total)
            latest = item.required_on_site - timedelta(days=short_days + review_total)
        except OverflowError:
            raise ValueError("order-by date is outside the supported calendar range") from None
        spare_min, spare_max = (earliest - today).days, (latest - today).days
        state = "past_order_by" if spare_max < 0 else "at_risk" if spare_min < 0 else "on_track"
        cited = item.cite is not None and item.cite.verified
        source = (f"lead time from {Path(item.cite.doc).name}, page {item.cite.page}" if item.cite is not None and cited
                  else "lead time typed by the caller, no cite")
        calc = (
            f"earliest: {item.required_on_site} - ceil({item.lead_time_weeks_max:g} weeks * 7) "
            f"({long_days} days) - {review_total} review days = {earliest}; "
            f"latest: {item.required_on_site} - ceil({item.lead_time_weeks_min:g} weeks * 7) "
            f"({short_days} days) - {review_total} review days = {latest}; "
            f"spare days: {earliest} - {today} = {spare_min}, {latest} - {today} = {spare_max}; "
            f"calendar days, no holidays; {source}"
        )
        if resubmittals:
            calc += (f"; review total: {item.review_days} days * {cycles} cycles + "
                     f"{item.supplier_days} supplier days * {resubmittals} resubmittals = {review_total} days")
        if item.lead_time_basis == "unknown":
            calc += "; lead time basis not stated: counted from approval, the later event"
        if item.review_days > 0 and not (item.review_cite is not None and item.review_cite.verified):
            calc += "; review period typed by the caller"
        results.append(DateResult(item=item.item, order_by_earliest=earliest, order_by_latest=latest,
                                  spare_days_min=spare_min, spare_days_max=spare_max, state=state, calc=calc,
                                  approve_by=approve_by, submit_by=earliest, cycles=cycles,
                                  drivers=_drivers(item, long_days, resubmittals, review_total),
                                  action=_action(item, state, earliest, latest),
                                  confidence=CONFIDENCE["code_calc" if item.cite is not None and cited else "code_calc_uncited"]))
    for rank, result in enumerate(sorted(results, key=lambda r: (r.spare_days_min, r.spare_days_max)), 1):
        result.rank = rank
    return results
