"""Build bid comparisons and apply the Round 1 award rule without a model."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from math import isfinite
from pathlib import Path
from typing import TypeGuard

from interlock import dates
from interlock.docs import norm
from interlock.inputs import CURRENCIES
from interlock.schema import (
    CONFIDENCE,
    NEEDS_HUMAN_BELOW,
    Adjustment,
    Award,
    Bid,
    Cite,
    DateItem,
    DateResult,
    Finding,
    FxRate,
    LedgerRow,
    LevelCell,
    LevelRow,
    Requirement,
    Sensitivity,
)
from interlock.submittal import HANDOFF_CONFIDENCE

# A buyer estimate may be off by its own size, so sensitivity counts it anywhere in [0, ESTIMATE_SPREAD x amount].
ESTIMATE_SPREAD = Decimal(2)
# A rate dated more than this many days from the decision date (either side) is not used.
FX_MAX_AGE_DAYS = 7
# An approved (uncited) exchange rate counts anywhere in rate x [1 - spread, 1 + spread] for sensitivity.
FX_ESTIMATE_SPREAD = Decimal("0.05")
CENT = Decimal("0.01")


@dataclass(frozen=True)
class _Fx:
    """A usable rate for one bid: multiply by factor to reach the base currency."""
    factor: Decimal
    spread: Decimal
    low: Decimal  # factor range for sensitivity: rate x [1 - spread, 1 + spread], inverted endpoint by endpoint
    high: Decimal
    calc: str  # "× 1.0832 (rate 2026-12-07, fx.pdf p1)"
    pair: str  # "EUR/USD"


def _fx(currency: str, base: str, rates: list[FxRate], on: date) -> tuple[_Fx | None, str]:
    """The one usable rate for currency -> base, or the reason there is none. A rate counts with a verified
    quote (firm) or a named approver and date (estimate), dated within FX_MAX_AGE_DAYS of the decision.
    The inverse (1 / rate) is used only when the given rate is quoted for base -> currency."""
    usable: list[_Fx] = []
    reasons: list[str] = []
    for fx in rates:
        pair = (norm(fx.from_ccy).upper(), norm(fx.to_ccy).upper())
        if pair not in {(currency, base), (base, currency)}:
            continue
        name = f"{pair[0]}/{pair[1]}"
        if _verified(fx.source):
            spread, where = Decimal(0), f"{Path(fx.source.doc).name} p{fx.source.page}"
        elif (fx.approved_by or "").strip() and fx.approved_on:
            spread, where = FX_ESTIMATE_SPREAD, f"approved by {(fx.approved_by or '').strip()} on {fx.approved_on}"
        else:
            reasons.append(f"{name} rate dated {fx.rate_date} has no verified quote or approval")
            continue
        if not isfinite(fx.rate) or fx.rate <= 0:
            reasons.append(f"{name} rate must be finite and positive")
            continue
        if abs((on - fx.rate_date).days) > FX_MAX_AGE_DAYS:
            reasons.append(f"{name} rate dated {fx.rate_date} is more than {FX_MAX_AGE_DAYS} days from the "
                           f"decision date {on}")
            continue
        rate = Decimal(str(fx.rate))
        inverse = pair == (base, currency)
        # An inverted range is [1 / (rate x (1 + spread)), 1 / (rate x (1 - spread))], not 1 / rate +- spread.
        ends = (rate * (1 - spread), rate * (1 + spread))
        low, high = (Decimal(1) / ends[1], Decimal(1) / ends[0]) if inverse else ends
        usable.append(_Fx(Decimal(1) / rate if inverse else rate, spread, low, high,
                          f"{'÷' if inverse else '×'} {_amount(rate)} (rate {fx.rate_date}, {where})", name))
    if len(usable) > 1:
        return None, f"more than one usable {currency}/{base} rate; keep one"
    if usable:
        return usable[0], ""
    return None, "; ".join(reasons) or f"no {currency} to {base} rate"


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


def _amount(value: Decimal) -> str:
    """Print a Decimal amount without exponent or trailing zeros."""
    return format(value.normalize(), "f")


def _usable_price(bid: Bid) -> bool:
    return bool(bid.price and _verified(bid.price.cite) and bid.price.cite.doc == bid.doc
                and isfinite(bid.price.value) and bid.price.value >= 0)


def _scoped(adjustment: Adjustment, bid: Bid) -> bool:
    """The exclusion or allowance is quoted, verified, on the bid's own document."""
    return _verified(adjustment.scope) and adjustment.scope.doc == bid.doc


def _counted(adjustment: Adjustment, bid: Bid) -> str:
    """How code counts an adjustment: a firm amount needs a verified quote on the bid, an estimate a named
    approver and date; anything else, or any line whose scope quote did not verify, is unknown."""
    amount = adjustment.amount
    if not _scoped(adjustment, bid) or amount is None or not isfinite(amount) or amount < 0:
        return "unknown"
    if adjustment.basis == "firm" and _verified(adjustment.amount_cite) and adjustment.amount_cite.doc == bid.doc:
        return "firm"
    if adjustment.basis == "estimate" and (adjustment.approved_by or "").strip() and adjustment.approved_on:
        return "estimate"
    return "unknown"


def _question(adjustment: Adjustment) -> str:
    """A supplier question for an unpriced item; it repeats the quote only when it was verified."""
    scope = adjustment.scope
    where = f"{Path(scope.doc).name} p{scope.page}"
    if _verified(scope):
        return f'Please confirm a firm price for {adjustment.item}, excluded at {where}: "{scope.quote}"'
    return f"Please confirm a firm price for {adjustment.item}; the cited exclusion was not found on {where}."


def _grouped(value: Decimal, cents: bool = False) -> str:
    """An amount with thousands separators, as a buyer reads it: 100,000 or 108,320.00."""
    return format(value.quantize(CENT), ",.2f") if cents else format(value.normalize(), ",f")


def _estimated(bid: Bid) -> list[Adjustment]:
    """Add-backs counted at an approved buyer estimate."""
    return [a for a in bid.adjustments if a.kind == "add_back" and _counted(a, bid) == "estimate"]


def _total(adjustments: list[Adjustment]) -> Decimal:
    return sum((Decimal(str(a.amount)) for a in adjustments), Decimal(0))


def _ledger(bids: list[Bid]) -> tuple[list[LedgerRow], dict[int, Decimal], dict[int, list[Adjustment]]]:
    """Each bid's known total (base + firm + approved estimates, in Decimal) and its unpriced add-backs.
    Allowances are listed only: they are already in the base price."""
    rows: list[LedgerRow] = []
    known: dict[int, Decimal] = {}
    unknown: dict[int, list[Adjustment]] = {}
    for index, bid in enumerate(bids):
        currency = norm(bid.price.unit).upper() if bid.price else ""
        firm = estimate = Decimal(0)
        row = LedgerRow(bidder=bid.bidder, currency=currency)
        unknown[index] = []
        for adjustment in bid.adjustments:
            counted = _counted(adjustment, bid)
            amount = Decimal(str(adjustment.amount)) if adjustment.amount is not None and counted != "unknown" else None
            if adjustment.kind == "allowance":
                row.allowances.append(adjustment.item + (f" ({currency} {_amount(amount)})" if amount is not None else ""))
            elif amount is None:
                unknown[index].append(adjustment)
                row.unknown_items.append(adjustment.item)
            elif counted == "firm":
                firm += amount
            else:
                estimate += amount
                row.notes.append(f"includes buyer estimate {currency} {_amount(amount)} for {adjustment.item}, "
                                 f"approved by {(adjustment.approved_by or '').strip()} on {adjustment.approved_on}")
        row.firm, row.estimate = float(firm), float(estimate)
        if _usable_price(bid):
            assert bid.price is not None
            known[index] = Decimal(str(bid.price.value)) + firm + estimate
            row.base, row.known_total = bid.price.value, float(known[index])
        rows.append(row)
    return rows, known, unknown


def level_bids(
    requirements: list[Requirement], bids: list[Bid], findings: dict[str, list[Finding]],
    required_on_site: date | None = None, review_days: int = 0, today: date | None = None,
    spec_gaps: list[str] | None = None, fx_rates: list[FxRate] | None = None, decision_date: date | None = None,
    base_currency: str | None = None,
) -> tuple[list[LevelRow], Award, list[DateResult]]:
    """Compare each requirement and recommend only an unambiguous, evidenced award. With fx_rates, prices in
    other currencies are converted to base_currency at a dated, cited or approved rate; without, they go
    to a person."""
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
    base = norm(base_currency).upper() if base_currency else ""
    converted: dict[int, _Fx] = {}
    if fx_rates is not None and (len(currencies) > 1 or (base and currencies - {base})):
        refused = [] if base else ["name a base currency to convert prices"]
        on = decision_date or today or date.today()  # the existing fallback when no date is passed
        for index, bid in enumerate(bids):
            currency = norm(bid.price.unit).upper() if bid.price else ""
            if base and bid.price and currency != base:
                rate, why = _fx(currency, base, fx_rates, on)
                if rate is None:
                    refused.append(f"{bid.bidder}: {why}")
                else:
                    converted[index] = rate
        if refused:
            converted = {}
            open_items.append("prices in different currencies" if len(currencies) > 1
                              else f"prices not in the base currency {base}")
            open_items.extend(refused)
    elif len(currencies) > 1:
        open_items.append("prices in different currencies")
    if currencies - CURRENCIES:
        open_items.append("unknown currency or price basis; confirm comparable total prices")
    open_items.extend(f"{row.requirement_id}: shared gap, no bid complies" for row in rows if row.shared_gap)

    delivery: dict[int, DateResult] = {}
    if required_on_site is not None and today is None:
        today = date.today()
    blockers: list[list[str]] = []
    cleared: dict[int, list[str]] = {}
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
        # A quoted add-back answers only the requirement it names, and only a checked deviates/missing
        # verdict; hand-offs, unverified evidence and low confidence stay blockers.
        added_back = {a.requirement_id: a for a in bid.adjustments
                      if a.kind == "add_back" and a.requirement_id and _scoped(a, bid)}
        scoped = {(a.scope.doc, a.scope.page, norm(a.scope.quote)) for a in bid.adjustments if _scoped(a, bid)}
        for row in rows:
            finding = row.cells[index].finding
            adjustment = added_back.get(row.requirement_id)
            if (adjustment and finding.verdict in {"deviates", "missing"}
                    and finding.confidence >= NEEDS_HUMAN_BELOW):
                cleared.setdefault(index, []).append(
                    f"{row.requirement_id} {finding.verdict}: excluded scope added back ({_counted(adjustment, bid)})")
            elif finding.verdict != "complies":
                blocked.append(f"{row.requirement_id}: {finding.verdict}: {finding.reason}" + _cite(finding.evidence))
        for qualification in bid.qualifications:
            if _verified(qualification) and (qualification.doc, qualification.page, norm(qualification.quote)) in scoped:
                cleared.setdefault(index, []).append("qualification priced in the ledger" + _cite(qualification))
                continue
            blocked.append("open qualification" + (_cite(qualification) or " (cite not verified)"))
        if bid.price and any(norm(a.currency).upper() != norm(bid.price.unit).upper()
                             for a in bid.adjustments if a.currency):
            blocked.append("adjustment currency differs from the bid price")
        if any(f.requirement_id not in requirement_ids for f in findings.get(bid.bidder, [])):
            blocked.append("finding references an unknown requirement")
        blockers.append(blocked)

    eligible = [i for i, blocked in enumerate(blockers) if not blocked]
    if not eligible:
        open_items.append("no eligible bid")
    ledger, known, unknown = _ledger(bids) if any(b.adjustments for b in bids) else ([], {}, {})
    holds: list[str] = []
    questions: list[str] = []
    sensitivity: list[Sensitivity] = []
    conversions: list[str] = []
    for index, rate in converted.items():
        bid = bids[index]
        if _usable_price(bid):
            assert bid.price is not None
            total = known.get(index, Decimal(str(bid.price.value)))
            currency = norm(bid.price.unit).upper()
            conversions.append(f"{bid.bidder}: converted {currency} {_grouped(total)} {rate.calc} = "
                               f"{base} {_grouped(total * rate.factor, cents=True)}")
            if ledger and index in known:
                ledger[index].converted_total = float((total * rate.factor).quantize(CENT))

    def done(award: Award) -> tuple[list[LevelRow], Award, list[DateResult]]:
        """Attach the ledger; an unpriced add-back on the lowest bid holds any award."""
        if conversions:
            award = award.model_copy(update={"reasons": award.reasons + conversions})
        if not ledger and not sensitivity:
            return rows, award, list(delivery.values())
        reasons = list(award.reasons)
        for index, bid in enumerate(bids if ledger else []):
            row = ledger[index]
            if bid.adjustments and index in known and not blockers[index]:
                assert row.base is not None
                parts = [f"base {_amount(Decimal(str(row.base)))}"]
                parts += [f"firm {_amount(Decimal(str(row.firm)))}"] if row.firm else []
                parts += [f"estimate {_amount(Decimal(str(row.estimate)))}"] if row.estimate else []
                unpriced = f"; not priced: {', '.join(row.unknown_items)}" if row.unknown_items else ""
                reasons.append(f"{bid.bidder}: known total {row.currency} {_amount(known[index])} "
                               f"({' + '.join(parts)}){unpriced}")
                reasons += [f"{bid.bidder}: {note}" for note in cleared.get(index, [])]
            row.notes = cleared.get(index, []) + row.notes
        if holds and award.state == "recommend":
            award = Award(state="needs_human", reasons=reasons, open_items=list(holds),
                          confidence=CONFIDENCE["award_needs_human"])
        else:
            award = award.model_copy(update={"reasons": reasons, "open_items": award.open_items + holds})
        update = {"ledger": ledger, "questions": questions, "sensitivity": sensitivity}
        return rows, award.model_copy(update=update), list(delivery.values())

    if open_items:
        return done(Award(state="needs_human", reasons=open_items, open_items=open_items + [
            f"{bid.bidder}: {item}" for bid, blocked in zip(bids, blockers) for item in blocked
        ], confidence=CONFIDENCE["award_needs_human"]))

    prices: dict[int, Decimal] = {}
    for i in eligible:
        eligible_price = bids[i].price
        assert eligible_price is not None  # Eligibility above excludes missing prices.
        prices[i] = known.get(i, Decimal(str(eligible_price.value))) * (converted[i].factor if i in converted else 1)
    lowest = min(prices.values())
    winners = [i for i in eligible if prices[i] == lowest]
    # Sensitivity: each counted line is an interval. Firm [a, a]; estimate [0, ESTIMATE_SPREAD x a]; unpriced
    # [0, inf). A leader's worst case is compared with every other bid's best case (estimates, unpriced at zero).
    # An approved exchange rate is a range too: rate x [1 - FX_ESTIMATE_SPREAD, 1 + FX_ESTIMATE_SPREAD].
    estimated = {i: _estimated(bids[i]) for i in eligible}
    factor = {i: converted[i].factor if i in converted else Decimal(1) for i in eligible}
    low = {i: converted[i].low if i in converted else factor[i] for i in eligible}
    high = {i: converted[i].high if i in converted else factor[i] for i in eligible}
    firm = {i: prices[i] / factor[i] - _total(estimated[i]) for i in eligible}  # own currency, estimates at zero
    best = {i: firm[i] * low[i] for i in eligible}
    worst = {i: (firm[i] + ESTIMATE_SPREAD * _total(estimated[i])) * high[i] for i in eligible}
    rated = {i: converted[i].pair for i in eligible if i in converted and converted[i].spread}

    def shown(value: Decimal, rounding: str = ROUND_FLOOR) -> str:
        """Converted amounts print to the cent, rounded to the safe side; others exactly as before."""
        return _amount(value.quantize(CENT, rounding) if converted else value)
    for w in winners:
        if not unknown.get(w):
            continue
        # Unpriced items are >= 0, so the gap to the next bid's best case is a guaranteed bound.
        items = ", ".join(a.item for a in unknown[w])
        currency = ledger[w].currency
        others = [i for i in eligible if i != w]
        sensitivity.extend(Sensitivity(
            bidder=bids[w].bidder, against=bids[j].bidder, item=items, currency=currency, state="hold",
            max_amount=float(shown((best[j] - worst[w]) / high[w])) if best[j] >= worst[w] else None) for j in others)
        if others:
            nearest = min(others, key=lambda i: best[i])
            verb = "may move" if unknown.get(nearest) or estimated[nearest] or nearest in rated else "moves"
            if best[nearest] >= worst[w]:
                holds.append(f"{bids[w].bidder} stays lowest while {items} total at most {currency} "
                             f"{shown((best[nearest] - worst[w]) / high[w])}; above that the award {verb} to "
                             f"{bids[nearest].bidder}")
            else:
                them = "it" if len(unknown[w]) == 1 else "them"
                holds.append(f"{bids[w].bidder}: {items} not priced, and {bids[nearest].bidder} may be lower "
                             f"even with {them} at zero")
        else:
            holds.append(f"{bids[w].bidder}: {items} not priced and no other eligible bid to compare")
        questions.extend(_question(a) for a in unknown[w])
    steady = ""
    if (ledger or rated) and len(winners) == 1 and not unknown.get(winners[0]):
        leader = winners[0]
        steady = _dominance(_Sides(bids, estimated, unknown, firm, best, worst, low, high, rated, shown),
                            leader, [i for i in eligible if i != leader], sensitivity, holds, questions,
                            decision_date or today or date.today())
    if required_on_site is not None:
        on_time = [i for i in eligible if delivery[i].state == "on_track"]
        if not on_time:
            return done(Award(
                state="needs_human", reasons=[_delivery_option(bids[i], delivery[i]) for i in eligible],
                open_items=["no eligible bid meets the required-on-site date at its long lead time"],
                confidence=CONFIDENCE["award_needs_human"],
            ))
        late_cheapest = [i for i in winners if delivery[i].state != "on_track"]
        if late_cheapest:
            cheapest = late_cheapest[0]
            timely = min(on_time, key=lambda i: prices[i])
            difference = prices[timely] - prices[cheapest]
            return done(Award(
                state="needs_human", reasons=[
                    _delivery_option(bids[cheapest], delivery[cheapest]),
                    f"{_delivery_option(bids[timely], delivery[timely])}, {shown(difference, ROUND_CEILING)} more",
                ],
                open_items=[f"price against delivery: choose between {bids[cheapest].bidder} and {bids[timely].bidder}"],
                confidence=CONFIDENCE["award_needs_human"],
            ))
    if len(winners) > 1:
        return done(Award(state="needs_human", reasons=["lowest eligible price tie"],
                          open_items=[f"{bids[i].bidder}: {_price(bids[i])}" for i in winners],
                          confidence=CONFIDENCE["award_needs_human"]))
    winner = winners[0]
    reasons = [f"{bids[winner].bidder}: lowest eligible price {_price(bids[winner])}"]
    if spec_gaps:
        # The bids were only checked against the spec text the tool could read and verify.
        return done(Award(state="needs_human", reasons=reasons + [
            f"not recommended yet: {len(spec_gaps)} spec item(s) the tool could not check; confirm them first"],
            open_items=list(spec_gaps), confidence=CONFIDENCE["award_needs_human"]))
    if required_on_site is not None:
        result = delivery[winner]
        lead = bids[winner].lead_time
        assert lead is not None
        reasons.append(f"{bids[winner].bidder} delivery on track: submit by {result.submit_by}" + _cite(lead.cite))
    for index, bid in enumerate(bids):
        if blockers[index]:
            price = ""
            if _usable_price(bid):
                price = f": {_price(bid)}"
            reasons.append(f"{bid.bidder}{price} excluded: " + "; ".join(blockers[index]))
    confidence = min(CONFIDENCE["award_recommend"], *(row.cells[winner].finding.confidence for row in rows))
    if ledger:
        reasons += ledger[winner].notes
        reasons += [steady] if steady else []
        if ledger[winner].estimate:
            confidence = min(confidence, CONFIDENCE["award_estimate"])
        others = [i for i in eligible if i != winner]
        if others:
            runner = min(others, key=lambda i: prices[i])
            reasons.append(f"next eligible bid {bids[runner].bidder} is {base if converted else ledger[winner].currency} "
                           f"{shown(prices[runner] - prices[winner])} higher")
    if rated:
        confidence = min(confidence, CONFIDENCE["award_estimate"])  # a ranking that rests on an approved rate
    return done(Award(state="recommend", bidder=bids[winner].bidder, reasons=reasons, confidence=confidence))


@dataclass(frozen=True)
class _Sides:
    """Each eligible bid's range in the base currency, and what it rests on."""
    bids: list[Bid]
    estimated: dict[int, list[Adjustment]]
    unknown: dict[int, list[Adjustment]]
    firm: dict[int, Decimal]  # own currency, estimates and unpriced lines at zero
    best: dict[int, Decimal]
    worst: dict[int, Decimal]
    low: dict[int, Decimal]  # lowest factor to the base currency
    high: dict[int, Decimal]
    rated: dict[int, str]  # bids converted at an approved (uncited) rate: their pair
    shown: Callable[..., str]


def _dominance(sides: _Sides, w: int, others: list[int], sensitivity: list[Sensitivity], holds: list[str],
               questions: list[str], on: date) -> str:
    """Test the priced leader w against every other bid's best case. Fills sensitivity; a leader that can lose
    gets one threshold line (the tightest other bid) and its questions; a sure leader gets a reason.
    Thresholds are in the currency of the bid whose lines they bound."""
    bids, estimated = sides.bids, sides.estimated
    leader = bids[w].bidder
    currency = _currency(bids[w])
    items = ", ".join(a.item for a in estimated[w])
    floor = sides.firm[w] * sides.high[w]  # the leader without its estimates, at the top of its rate range
    losing = []
    for j in others:
        room = (sides.best[j] - floor) / sides.high[w]  # most the leader's estimates may total, own currency
        state = "firm" if sides.worst[w] < sides.best[j] else "conditional"  # a tie is not a firm win
        if state == "conditional":
            losing.append(j)
        sensitivity.append(Sensitivity(
            bidder=leader, against=bids[j].bidder, currency=currency if room > 0 else _currency(bids[j]),
            state=state, item=items if room > 0 else ", ".join(a.item for a in estimated[j]),
            max_amount=float(sides.shown(room)) if room > 0 else None))
    if losing:
        j = min(losing, key=lambda i: sides.best[i])
        if sides.best[j] > floor and estimated[w]:
            holds.append(f"{leader} stays lowest while its estimate for {items} is at most {currency} "
                         f"{sides.shown((sides.best[j] - floor) / sides.high[w])}; above that the award may move "
                         f"to {bids[j].bidder}")
            questions.extend(_question(a) for a in estimated[w])
        elif estimated[j] and sides.best[j] <= floor:
            # Even at zero the leader's estimates cannot keep it lowest: the other bid's estimate decides.
            other = ", ".join(a.item for a in estimated[j])
            amount = sides.shown((sides.worst[w] - sides.best[j]) / sides.low[j], ROUND_CEILING)
            holds.append(f"{leader} stays lowest while {bids[j].bidder}'s estimate for {other} is above "
                         f"{_currency(bids[j])} {amount}; at or below that the award may move to {bids[j].bidder}")
            questions.extend(_question(a) for a in estimated[j])
        else:  # the ranking turns on an approved exchange rate
            pairs = sorted({sides.rated[i] for i in (w, j) if i in sides.rated})
            holds.append(f"{leader} may not stay lowest within the range of the approved exchange rate "
                         f"({', '.join(pairs)} ±{_amount(FX_ESTIMATE_SPREAD * 100)}%); {bids[j].bidder} could be lower")
            questions.extend(f"Please provide a cited {pair} exchange rate dated within {FX_MAX_AGE_DAYS} days of {on}"
                             for pair in pairs)
        return ""
    if estimated[w] or w in sides.rated or any(estimated[j] or sides.unknown.get(j) or j in sides.rated
                                               for j in others):
        rates = ", approved exchange rates at either end of their range" if sides.rated else ""
        return (f"{leader}: stays lowest with its estimates doubled and every other bid's estimates "
                f"and unpriced items at zero{rates}")
    return ""


def _currency(bid: Bid) -> str:
    return norm(bid.price.unit).upper() if bid.price else ""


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
