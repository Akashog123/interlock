"""Recovery options for late items, chosen in code from offers the buyer already holds.

An offer is used only when its lead time is quoted and verified, its new long-lead date meets the
required-on-site date (the same arithmetic as interlock.dates), and it is still valid. A substitute must
also comply with every finding it names and pass every interface screen it names. A premium counts when
it is quoted (firm) or approved by a named person on a date (estimate); otherwise the offer is unpriced,
and an unpriced offer that would work blocks a firm plan: it could be the cheaper one. A plan that costs
money is never firm on the quote alone: code reads one line of the offer, so whoever made the offer confirms it.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from itertools import product
from math import isfinite, prod
from pathlib import Path
from typing import TypeGuard

from interlock import dates
from interlock.paths import InputError, manifest_escapes
from interlock.prices import currency_code, daily_damages
from interlock.schema import (
    CONFIDENCE,
    NEEDS_HUMAN_BELOW,
    Cite,
    DateItem,
    DateResult,
    Finding,
    InterfaceResult,
    PackageValue,
    RecoveryOffer,
    RecoveryPlan,
)

# ponytail: brute force over one offer per late item; above this many combinations a person compares.
MAX_COMBINATIONS = 4096
OUTSIDE_MANIFEST = "document outside the manifest folder"
CLEARANCE = "Engineer: clear "
WHOLE_PRICE = "is the whole price"
OfferEvidence = dict[int, tuple[list[Finding], list[InterfaceResult]]]


def _verified[T: Cite](cite: T | None) -> TypeGuard[T]:
    return bool(cite and cite.verified and cite.doc.strip() and cite.quote.strip())


def _source(cite: Cite) -> str:
    """Document name and page; never a local path in an output."""
    return f"{Path(cite.doc).name} p{cite.page}"


def _money(value: Decimal) -> str:
    return format(value.normalize(), ",f")


def _label(offer: RecoveryOffer, number: int) -> str:
    return f"{offer.item}: {offer.kind} offer {number}"


def _screen_key(screen: InterfaceResult) -> str:
    return f"{screen.rule}:{screen.from_package}->{screen.to_package}"


def _substitute(offer: RecoveryOffer, findings: list[Finding], screens: list[InterfaceResult]) -> str:
    return substitute_gate(offer.substitute_findings, offer.substitute_screens, findings, screens)


def substitute_gate(finding_ids: list[str], screen_keys: list[str],
                    findings: list[Finding], screens: list[InterfaceResult]) -> str:
    """Why a substitute may not be used, or "" when every named finding complies and every named screen passes."""
    if not finding_ids and not screen_keys:
        return "no compliance findings or interface screens given for the substitute"
    for rid in finding_ids:
        matches = [f for f in findings if f.requirement_id == rid]
        if not matches:
            return f"{rid} was not checked"
        for f in matches:
            if f.verdict != "complies":
                return f"{rid} is {f.verdict}"
            if f.confidence < NEEDS_HUMAN_BELOW or not _verified(f.evidence):
                return f"{rid} complies below the hand-off threshold or without verified evidence"
    by_key = {_screen_key(s): s for s in screens}
    for key in screen_keys:
        if key not in by_key:
            return f"{key} was not screened"
        if by_key[key].state != "PASS":
            return f"{key} is {by_key[key].state}"
    return ""


def _ineligible(offer: RecoveryOffer, item: DateItem, today: date, findings: list[Finding],
                screens: list[InterfaceResult]) -> str:
    """Why an offer cannot bring its item back on time, or "" when it can."""
    if not _verified(offer.lead_time_cite):
        return "lead time quote not verified"
    if (not isfinite(offer.lead_time_weeks_min) or not isfinite(offer.lead_time_weeks_max)
            or offer.lead_time_weeks_min > offer.lead_time_weeks_max):
        return "lead time range is not valid"
    if offer.valid_until is not None:
        if not _verified(offer.valid_cite):
            return "validity date not quoted"
        if offer.valid_until < today:
            return f"expired on {offer.valid_until}"
    moved = item.model_copy(update={"lead_time_weeks_min": offer.lead_time_weeks_min,
                                    "lead_time_weeks_max": offer.lead_time_weeks_max, "cite": offer.lead_time_cite})
    try:
        result = dates.date_consequence([moved], today)[0]
    except ValueError:
        return "dates could not be computed"
    if result.state != "on_track":
        return (f"at {offer.lead_time_weeks_max:g} weeks it misses {item.required_on_site} "
                f"(spare {result.spare_days_min} days)")
    return _substitute(offer, findings, screens) if offer.kind == "substitute" else ""


def _basis(offer: RecoveryOffer) -> str:
    """firm (quoted premium), estimate (approved) or unpriced."""
    if offer.premium is None or not isfinite(offer.premium) or offer.premium < 0 or not (offer.currency or "").strip():
        return "unpriced"
    if _verified(offer.premium_cite):
        return "firm"
    if (offer.approved_by or "").strip() and offer.approved_on:
        return "estimate"
    return "unpriced"


def _pick_line(offer: RecoveryOffer, basis: str) -> str:
    """Next party to act, what to confirm, the price and where it is printed."""
    assert offer.premium is not None
    price = f"{currency_code(offer.currency or '')} {_money(Decimal(str(offer.premium)))}"
    if basis == "firm":
        assert offer.premium_cite is not None
        price += f" ({_source(offer.premium_cite)})"
    else:
        price += f" (buyer estimate approved by {(offer.approved_by or '').strip()} on {offer.approved_on})"
    valid = f", valid until {offer.valid_until}" if offer.valid_until else ""
    return (f"{offer.party.capitalize()}: confirm the {offer.lead_time_weeks_max:g}-week "
            f"{offer.kind.replace('_', ' ')} for {offer.item} at {price}{valid}")


def _damages_withheld(ld: PackageValue, currency: str, chosen: tuple[tuple[int, RecoveryOffer, str], ...],
                      carried: str | None, checked: bool) -> str | None:
    """Why no damages line is printed, or None when a firm pick can be compared.

    The verified flag is not enough: the quote text has to pass daily_damages, and the service has
    to have found it as a whole line of its page (checked). A reason the service found is kept."""
    if carried is not None and (carried == OUTSIDE_MANIFEST or carried.startswith("damages quote ")):
        return carried
    try:
        daily_damages(ld.cite.quote, ld.value, ld.unit)
    except InputError as exc:
        return str(exc)
    if not _verified(ld.cite) or not isfinite(ld.value):
        return "quote not verified"
    if not checked:
        return "the clause was not checked on its page"
    if currency_code(ld.unit) != currency_code(currency):
        return "currency differs from the premiums"
    if not any(basis == "firm" for _, _, basis in chosen):
        return "the pick's premium is an estimate"
    return None


def plan(items: list[DateItem], results: list[DateResult], today: date, offers: list[RecoveryOffer],
         findings: list[Finding] | None = None, screens: list[InterfaceResult] | None = None,
         ld_per_day: PackageValue | None = None, evidence: OfferEvidence | None = None,
         joint: Callable[[list[int]], str] | None = None, *,
         ld_reason: str | None = None, ld_checked: bool = False) -> RecoveryPlan:
    """The lowest counted-premium set of offers, at most one per late item, that brings every late item back
    on time. On-track items are never bought out."""
    findings, screens = findings or [], screens or []
    state = {r.item: r for r in results}
    schedule = {i.item: i for i in items}
    late = [i.item for i in items if state[i.item].state != "on_track"]
    if not late:
        return RecoveryPlan(state="firm", lines=["no item needs recovery: every item is on track"],
                            confidence=CONFIDENCE["recovery_firm"])
    lines: list[str] = []
    open_items: list[str] = []
    options: dict[str, list[tuple[int, RecoveryOffer, str]]] = {name: [] for name in late}
    for number, offer in enumerate(offers, 1):
        label = _label(offer, number)
        if offer.item not in options:
            lines.append(f"{label}: not used, {offer.item} is "
                         + ("on track" if offer.item in schedule else "not in the schedule"))
            continue
        own_f, own_s = (findings, screens) if evidence is None else evidence.get(number, ([], []))
        if number in manifest_escapes.get():
            lines.append(f"{label}: not eligible, {OUTSIDE_MANIFEST}")
            continue
        why = _ineligible(offer, schedule[offer.item], today, own_f, own_s)
        if why:
            lines.append(f"{label}: not eligible, {why}")
            continue
        basis = _basis(offer)
        if basis == "unpriced":
            quoted = offer.premium is not None and offer.premium_cite is not None
            why = ("its quoted premium could not be verified on its page as one payment in the offer's currency"
                   if quoted
                   else "it meets the date and could cost less than the pick")
            open_items.append(f"{offer.party.capitalize()}: please price the {offer.kind.replace('_', ' ')} for "
                              f"{offer.item} ({_source(offer.lead_time_cite)}): {why}")
            continue
        options[offer.item].append((number, offer, basis))
    open_items = [f"{name}: no priced, eligible offer brings it back on time"
                  for name in late if not options[name]] + open_items

    def held(*extra: str) -> RecoveryPlan:
        return RecoveryPlan(state="needs_human", lines=lines, open_items=open_items + list(extra),
                            confidence=CONFIDENCE["award_needs_human"])

    choices = [options[name] for name in late if options[name]]
    currencies = {currency_code(offer.currency or "") for choice in choices for _, offer, _ in choice}
    if len(currencies) > 1:
        return held(f"premiums in different currencies ({', '.join(sorted(currencies))}): compare them by hand")
    if not choices:
        return held()
    count = prod(len(choice) for choice in choices)
    if count > MAX_COMBINATIONS:
        return held(f"too many offers to compare ({count} combinations; limit {MAX_COMBINATIONS})")
    best: tuple[Decimal, int, list[int]] | None = None
    chosen: tuple[tuple[int, RecoveryOffer, str], ...] = ()
    for combo in product(*choices):
        key = (sum((Decimal(str(offer.premium)) for _, offer, _ in combo), Decimal(0)),
               sum(basis == "estimate" for _, _, basis in combo), [number for number, _, _ in combo])
        if best is None or key < best:
            best, chosen = key, combo
    assert best is not None
    substitutes = [n for n, offer, _ in chosen if offer.kind == "substitute"]
    if joint is not None and len(substitutes) >= 2 and (reason := joint(substitutes)):
        return held(reason)
    currency = currencies.pop()
    lines = [_pick_line(offer, basis) for _, offer, basis in chosen] + lines
    if ld_per_day is not None:
        # Compared only with a quoted premium, and only when the quote text states that daily rate.
        # The explanation is one line. It is not an open item and it does not change the plan state.
        withheld = _damages_withheld(ld_per_day, currency, chosen, ld_reason, ld_checked)
        if withheld is None:
            per_day = Decimal(str(ld_per_day.value))
            for _, offer, basis in chosen:
                if basis != "firm":
                    continue
                days = -state[offer.item].spare_days_min
                premium = Decimal(str(offer.premium))
                lines.append(f"{offer.item}: premium {currency} {_money(premium)} vs liquidated damages {currency} "
                             f"{_money(per_day)}/day × {days} days avoided = {currency} {_money(per_day * days)} "
                             f"({_source(ld_per_day.cite)}; a person confirms the clause has no cap, condition or tier)")
            lines += [f"liquidated damages not compared for {offer.item}: the pick's premium is an estimate"
                      for _, offer, basis in chosen if basis != "firm"]
        else:
            lines.append(f"liquidated damages not compared: {withheld}")
    estimates = [offer for _, offer, basis in chosen if basis == "estimate"]
    # The findings and screens a substitute names arrive with their verdicts and states already decided;
    # only their quotes are re-checked, so a person confirms them before the plan is firm.
    open_items += [f"{offer.party.capitalize()}: confirm the substitute for {offer.item} complies "
                   f"({', '.join([*offer.substitute_findings, *offer.substitute_screens])}): those verdicts "
                   "were supplied with the offer, not decided here"
                   for _, offer, _ in chosen if offer.kind == "substitute"]
    open_items += [f"{offer.party.capitalize()}: please confirm a firm price for the "
                   f"{offer.kind.replace('_', ' ')} for {offer.item}; the plan uses a buyer estimate"
                   for offer in estimates]
    # A quoted pick's dates hold only if open findings clear in the rounds date_consequence assumed
    # (dates.py: resubmittal_cycles while findings are open). A substitute already has its confirm item.
    for _, offer, basis in chosen:
        dated = schedule[offer.item]
        if offer.kind == "substitute" or not dated.open_findings:
            # "per transformer" can sit on the next line, in the next column or on the next page. (An
            # estimate already asks for a firm price, and a pick that waits for an engineer is not paid
            # yet: its price check comes once those findings clear.)
            if offer.premium and basis == "firm":
                open_items.append(f"{offer.party.capitalize()}: confirm {currency} {_money(Decimal(str(offer.premium)))} "
                                  f"{WHOLE_PRICE} of the {offer.kind.replace('_', ' ')} for {offer.item}, with no "
                                  "unit, period or condition elsewhere in the offer")
            continue
        rounds = dated.resubmittal_cycles
        line = (f"{CLEARANCE}{dates._finding_ids(dated.open_findings)} on {offer.item} before paying for the "
                f"{offer.kind.replace('_', ' ')}")
        if rounds == 0:
            open_items.append(line)
            continue
        noun = "round" if rounds == 1 else "rounds"
        open_items.append(f"{line}: the dates assume {rounds} resubmittal {noun}")
    firm = not open_items
    return RecoveryPlan(
        state="firm" if firm else "needs_human", picks=[_label(offer, number) for number, offer, _ in chosen],
        total_premium=float(best[0]), currency=currency, lines=lines, open_items=open_items,
        confidence=CONFIDENCE["recovery_firm"] if firm else CONFIDENCE["recovery_estimate"] if estimates
        else CONFIDENCE["award_needs_human"])
