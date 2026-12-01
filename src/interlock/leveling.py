"""Build bid comparisons and apply the Round 1 award rule without a model."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from math import isfinite
from pathlib import Path
from typing import TypeGuard

from interlock import dates
from interlock.docs import norm
from interlock.inputs import CURRENCIES
from interlock.schema import (
    CONFIDENCE,
    NEEDS_HUMAN_BELOW,
    Award,
    Bid,
    Cite,
    DateItem,
    DateResult,
    Finding,
    LevelCell,
    LevelRow,
    Requirement,
)
from interlock.submittal import HANDOFF_CONFIDENCE


def _verified[T: Cite](cite: T | None) -> TypeGuard[T]:
    """Trust only populated citations marked by the upstream evidence check."""
    return bool(cite and cite.verified and cite.doc.strip() and cite.quote.strip())


def _cite(cite: Cite | None) -> str:
    """Render verified evidence; do not repeat an unverified quote."""
    return f' ({Path(cite.doc).name} p{cite.page}: "{cite.quote}")' if _verified(cite) else ""


def _cell(requirement: Requirement, bid: Bid, matches: list[Finding]) -> LevelCell:
    """Fill an unchecked cell and hand ambiguous or uncited findings to a person."""
    reason = ""
    if not matches:
        finding = Finding(requirement_id=requirement.id, doc=bid.doc, verdict="missing",
                          confidence=CONFIDENCE["award_not_checked"], reason="not checked", decided_by="none")
        return LevelCell(bidder=bid.bidder, finding=finding)
    if len(matches) != 1:
        reason = "multiple findings for this requirement"
    else:
        finding = matches[0]
        if finding.doc != bid.doc or (finding.evidence and finding.evidence.doc != bid.doc):
            reason = "finding cites a different bid document"
        elif (finding.evidence is not None or finding.verdict in {"complies", "deviates"}) and not _verified(finding.evidence):
            reason = "finding evidence is not verified"
        elif finding.verdict in {"complies", "deviates"} and finding.confidence < NEEDS_HUMAN_BELOW:
            reason = f"finding confidence is below {NEEDS_HUMAN_BELOW:.2f}"
            return LevelCell(bidder=bid.bidder, finding=finding.model_copy(update={
                "verdict": "needs_human", "reason": reason, "needs": [reason], "decided_by": "code",
            }))
        else:
            return LevelCell(bidder=bid.bidder, finding=finding)
    return LevelCell(bidder=bid.bidder, finding=Finding(
        requirement_id=requirement.id, doc=bid.doc, verdict="needs_human",
        confidence=HANDOFF_CONFIDENCE, reason=reason, decided_by="code"))


def _price(bid: Bid) -> str:
    """Describe a usable price with its source, for an award explanation."""
    assert bid.price is not None
    value = str(bid.price.value).removesuffix(".0")
    return f"{value} {bid.price.unit}" + _cite(bid.price.cite)


def level_bids(
    requirements: list[Requirement], bids: list[Bid], findings: dict[str, list[Finding]],
    required_on_site: date | None = None, review_days: int = 0, today: date | None = None,
    spec_gaps: list[str] | None = None,
) -> tuple[list[LevelRow], Award, list[DateResult]]:
    """Compare each requirement and recommend only an unambiguous, evidenced award."""
    rows = []
    for requirement in requirements:
        cells = [_cell(requirement, bid, [f for f in findings.get(bid.bidder, [])
                                         if f.requirement_id == requirement.id]) for bid in bids]
        rows.append(LevelRow(requirement_id=requirement.id, cells=cells,
                             shared_gap=not any(c.finding.verdict == "complies" for c in cells)))

    open_items = []
    if len(bids) < 2:
        open_items.append("one bid, no competition")
    if not requirements:
        open_items.append("no requirements to compare")
    if len({b.bidder for b in bids}) != len(bids):
        open_items.append("duplicate bidder names")
    requirement_ids = {r.id for r in requirements}
    if len(requirement_ids) != len(requirements):
        open_items.append("duplicate requirement ids")
    currencies = {norm(b.price.unit).upper() for b in bids if b.price}
    if len(currencies) > 1:
        open_items.append("prices in different currencies")
    if currencies - CURRENCIES:
        open_items.append("unknown currency or price basis; confirm comparable total prices")
    open_items.extend(f"{row.requirement_id}: shared gap, no bid complies" for row in rows if row.shared_gap)

    delivery: dict[int, DateResult] = {}
    if required_on_site is not None and today is None:
        today = date.today()
    blockers: list[list[str]] = []
    for index, bid in enumerate(bids):
        blocked = []
        if required_on_site is not None:
            lead = bid.lead_time
            if lead is None:
                blocked.append("lead time not stated")
            elif not _verified(lead.cite) or lead.cite.doc != bid.doc:
                blocked.append("lead time cite is not verified for this bid")
            else:
                assert today is not None
                try:
                    item = DateItem(
                        item=bid.bidder, required_on_site=required_on_site,
                        lead_time_weeks_min=lead.weeks_min, lead_time_weeks_max=lead.weeks_max,
                        review_days=review_days, cite=lead.cite, lead_time_basis=lead.basis,
                        open_findings=[f.requirement_id for f in findings.get(bid.bidder, [])
                                       if f.verdict != "complies" or f.confidence < NEEDS_HUMAN_BELOW],
                    )
                    delivery[index] = dates.date_consequence([item], today)[0]
                except ValueError as exc:
                    blocked.append(f"delivery inputs need review: {exc}")
        if bid.price is None:
            blocked.append("price missing")
        elif not _verified(bid.price.cite) or bid.price.cite.doc != bid.doc:
            blocked.append("price cite is not verified for this bid")
        elif not isfinite(bid.price.value) or bid.price.value < 0:
            blocked.append("price must be finite and nonnegative")
        if bid.price and norm(bid.price.unit).upper() not in CURRENCIES:
            blocked.append("unknown currency or price basis")
        for row in rows:
            finding = row.cells[index].finding
            if finding.verdict != "complies":
                blocked.append(f"{row.requirement_id}: {finding.verdict}: {finding.reason}" + _cite(finding.evidence))
        for qualification in bid.qualifications:
            blocked.append("open qualification" + (_cite(qualification) or " (cite not verified)"))
        if any(f.requirement_id not in requirement_ids for f in findings.get(bid.bidder, [])):
            blocked.append("finding references an unknown requirement")
        blockers.append(blocked)

    eligible = [i for i, blocked in enumerate(blockers) if not blocked]
    if not eligible:
        open_items.append("no eligible bid")
    if open_items:
        return rows, Award(state="needs_human", reasons=open_items, open_items=open_items + [
            f"{bid.bidder}: {item}" for bid, blocked in zip(bids, blockers) for item in blocked
        ], confidence=CONFIDENCE["award_needs_human"]), list(delivery.values())

    prices = {}
    for i in eligible:
        eligible_price = bids[i].price
        assert eligible_price is not None  # Eligibility above excludes missing prices.
        prices[i] = eligible_price.value
    lowest = min(prices.values())
    winners = [i for i in eligible if prices[i] == lowest]
    if required_on_site is not None:
        on_time = [i for i in eligible if delivery[i].state == "on_track"]
        if not on_time:
            return rows, Award(
                state="needs_human", reasons=[_delivery_option(bids[i], delivery[i]) for i in eligible],
                open_items=["no eligible bid meets the required-on-site date at its long lead time"],
                confidence=CONFIDENCE["award_needs_human"],
            ), list(delivery.values())
        late_cheapest = [i for i in winners if delivery[i].state != "on_track"]
        if late_cheapest:
            cheapest = late_cheapest[0]
            timely = min(on_time, key=lambda i: prices[i])
            difference = Decimal(str(prices[timely])) - Decimal(str(prices[cheapest]))
            return rows, Award(
                state="needs_human", reasons=[
                    _delivery_option(bids[cheapest], delivery[cheapest]),
                    f"{_delivery_option(bids[timely], delivery[timely])}, {format(difference.normalize(), 'f')} more",
                ],
                open_items=[f"price against delivery: choose between {bids[cheapest].bidder} and {bids[timely].bidder}"],
                confidence=CONFIDENCE["award_needs_human"],
            ), list(delivery.values())
    if len(winners) > 1:
        return rows, Award(state="needs_human", reasons=["lowest eligible price tie"],
                           open_items=[f"{bids[i].bidder}: {_price(bids[i])}" for i in winners],
                           confidence=CONFIDENCE["award_needs_human"]), list(delivery.values())
    winner = winners[0]
    reasons = [f"{bids[winner].bidder}: lowest eligible price {_price(bids[winner])}"]
    if spec_gaps:
        # The bids were only checked against the spec text the tool could read and verify.
        return rows, Award(state="needs_human", reasons=reasons + [
            f"not recommended yet: {len(spec_gaps)} spec item(s) the tool could not check; confirm them first"],
            open_items=list(spec_gaps), confidence=CONFIDENCE["award_needs_human"]), list(delivery.values())
    if required_on_site is not None:
        result = delivery[winner]
        lead = bids[winner].lead_time
        assert lead is not None
        reasons.append(f"{bids[winner].bidder} delivery on track: submit by {result.submit_by}" + _cite(lead.cite))
    for index, bid in enumerate(bids):
        if blockers[index]:
            price = ""
            if bid.price and _verified(bid.price.cite) and bid.price.cite.doc == bid.doc and isfinite(bid.price.value) and bid.price.value >= 0:
                price = f": {_price(bid)}"
            reasons.append(f"{bid.bidder}{price} excluded: " + "; ".join(blockers[index]))
    confidence = min(CONFIDENCE["award_recommend"], *(row.cells[winner].finding.confidence for row in rows))
    return rows, Award(state="recommend", bidder=bids[winner].bidder, reasons=reasons, confidence=confidence), list(delivery.values())


def _delivery_option(bid: Bid, delivery: DateResult) -> str:
    """Show an evidenced price and the delegated schedule range for a person."""
    state = "on track" if delivery.state == "on_track" else delivery.state
    lead = bid.lead_time
    assert lead is not None
    return (f"{bid.bidder}: {_price(bid)}, {state} "
            f"(spare {delivery.spare_days_min} to {delivery.spare_days_max} days)" + _cite(lead.cite))


def to_table(rows: list[LevelRow], bids: list[Bid]) -> list[list[str]]:
    """Export a plain table; only verified evidence may add a value or page."""
    table = [["Requirement", *(bid.bidder for bid in bids)]]
    for row in rows:
        cells = {cell.bidder: cell.finding for cell in row.cells}
        values = [row.requirement_id]
        for bid in bids:
            finding = cells.get(bid.bidder)
            if finding is None:
                values.append("missing")
                continue
            value: str = finding.verdict
            if _verified(finding.evidence):
                evidence = finding.evidence
                if finding.verdict == "deviates" and evidence.value is not None:
                    value += f": {evidence.value}" + (f" {evidence.unit}" if evidence.unit else "")
                value += f" (p{evidence.page})"
            values.append(value)
        table.append(values)
    return table
