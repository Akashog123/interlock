"""The shared data contract. Every tool reads and writes these models, so one
tool's output feeds the next tool's input without glue code.

Change this file deliberately: every tool and the UI read it. Tools must not add fields locally.

Conventions
- Pages are 1-based. A doc id is the PDF file stem (data/raw/<doc>.pdf).
- A Cite is evidence: an exact quote from one page. `verified` is set only by
  interlock.evidence, never by a model.
- Quantities in PackageRecord and InterfaceInput are canonical units:
  kVA, V, A, kA, %, Hz, MVA, count (phases, wires). Conversion happens before
  a value enters a PackageRecord.
- Confidence is 0..1 and means "chance this verdict/state is right".
  Policy (see CONFIDENCE below); anything under NEEDS_HUMAN_BELOW is handed off.
- There is no FAIL state for interfaces: the tool screens, a person decides.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Verdict = Literal["complies", "deviates", "missing", "needs_human"]
State = Literal["PASS", "INVESTIGATE", "INDETERMINATE"]
Operator = Literal["=", ">=", "<=", "range", "standard", "text"]
DecidedBy = Literal["code", "model", "none"]

# Confidence policy. Starting points, replaced by the reliability table from
# hand labels once eval/scorecard.py has enough labels (target 100+). Set from
# checked practice-set labels, four live runs, rounded to 0.05: words read by the model were
# right 71% of the time (52/73), "not found" 82-86% (1233/1496), hand-offs 27% (29/109).
# The blind set is the check that these were not fitted to one document.
CONFIDENCE = {
    "screen_pass": 0.90,
    "screen_investigate": 0.80,
    "screen_indeterminate": 0.95,
    "award_recommend": 0.90,
    "award_needs_human": 0.95,
    "award_not_checked": 0.0,
    "code_exact": 0.95,      # numeric, quote verified, same unit, compared in code
    "code_converted": 0.90,  # numeric, quote verified, unit converted in code
    "model_words_max": 0.70,  # words requirement judged by the model: model score capped here
    "missing_searched": 0.80,  # value not found anywhere in the document
    "requirement_numeric": 0.90,  # extracted requirement: quote verified, value and unit parsed in code
    "requirement_words": 0.80,  # extracted requirement in words: quote verified, classified by the model
    "code_calc": 0.95,  # code arithmetic or text comparison on verified inputs (dates, changes)
    "code_calc_uncited": 0.75,  # code arithmetic on caller-typed inputs that carry no verified cite
    "award_estimate": 0.75,  # recommend whose total includes a buyer estimate: caller-typed, approved, not quoted
    "recovery_firm": 0.90,  # recovery plan that costs nothing and whose every lead time is quoted and verified
    "recovery_estimate": 0.75,  # recovery plan that rests on an approved buyer estimate
}
NEEDS_HUMAN_BELOW = 0.70
# Schema confidence policy: chance the verdict is right. A hand-off asserts no answer, so its
# confidence is how often a careful reader also could not decide (label "unclear"). Measured on
# the labelled sets after the silence rule: 13% (13 of 98 hand-offs, two practice runs and the
# blind set, each 11-17%). Below NEEDS_HUMAN_BELOW, as a hand-off should be.
HANDOFF_CONFIDENCE = 0.15
# Currencies accepted by the award rule. A price basis such as USD/lot is not a currency.
CURRENCIES = {"USD", "EUR", "GBP", "INR", "JPY", "CNY", "CAD", "AUD", "CHF", "NZD", "SEK", "NOK", "DKK",
              "SGD", "HKD", "AED", "SAR", "ZAR", "BRL", "MXN"}

PackageType = Literal[
    "transformer", "switchboard", "switchgear", "ups", "chiller", "feeder",
    "generator", "utility", "panelboard", "ats", "other",
]

# Canonical value names a PackageRecord may carry, per package type. Interface
# rules read only these names. Unit after the colon.
PARAMS: dict[str, dict[str, str]] = {
    "transformer": {"kva": "kVA", "primary_v": "V", "secondary_v": "V", "phases": "count",
                    "hz": "Hz", "impedance_pct": "%", "impedance_min_pct": "%",
                    "secondary_ln_v": "V",  # line-to-neutral; present only for a wye secondary (480Y/277)
                    "dry_type": "bool"},  # 1 dry-type (UL 1561), 0 liquid-immersed (IEEE C57.12.00); picks the %Z tolerance
    "switchboard": {"sccr_ka": "kA", "voltage_v": "V", "phases": "count", "hz": "Hz",
                    "main_breaker_a": "A", "series_rated": "bool", "gfp": "bool"},
    "switchgear": {"sccr_ka": "kA", "voltage_v": "V", "phases": "count", "hz": "Hz",
                   "main_breaker_a": "A", "series_rated": "bool", "gfp": "bool"},
    "panelboard": {"sccr_ka": "kA", "voltage_v": "V", "phases": "count", "hz": "Hz",
                   "main_breaker_a": "A", "series_rated": "bool", "gfp": "bool"},
    "ups": {"bypass_v_min": "V", "bypass_v_max": "V", "bypass_hz_min": "Hz",
            "bypass_hz_max": "Hz", "phases": "count", "wires": "count"},
    "chiller": {"voltage_v": "V", "phases": "count", "hz": "Hz", "mca_a": "A", "mocp_a": "A",
                "voltage_tol_pct": "%"},
    "feeder": {"ampacity_a": "A", "ocpd_a": "A"},
    "generator": {"kva": "kVA", "voltage_v": "V", "phases": "count", "hz": "Hz",
                  "subtransient_x_pct": "%",
                  "x_base_kva": "kVA"},  # kVA base the data sheet states X″d on (often the alternator rating)
    "utility": {"fault_mva": "MVA", "voltage_v": "V"},
    # Automatic transfer switch: continuous rating and withstand and closing rating (UL 1008).
    "ats": {"voltage_v": "V", "phases": "count", "hz": "Hz", "ampere_a": "A", "wcr_ka": "kA"},
    "other": {"voltage_v": "V", "phases": "count", "hz": "Hz", "voltage_tol_pct": "%"},
}


class Cite(BaseModel):
    doc: str
    page: int = Field(ge=1)
    quote: str = Field(max_length=300, description="Exact text copied from the page.")
    verified: bool = Field(False, description="Set by evidence.check_cite only.")


class Requirement(BaseModel):
    id: str = Field(description="Stable id, e.g. R065. Unique within one spec.")
    doc: str
    page: int = Field(ge=1)
    package: str = Field(description="Equipment the requirement belongs to, from the section heading.")
    heading: str = Field("", description="Spec section heading the quote sits under.")
    quote: str = Field(max_length=300)
    parameter: str = Field(description="Short snake_case name, e.g. impedance_pct, capacity.")
    kind: Literal["numeric", "words"]
    operator: Operator
    value: str | None = None
    value_max: str | None = Field(None, description="Upper bound when operator is range.")
    unit: str | None = None
    standard: str | None = Field(None, description="Named standard, e.g. IEEE C57.12.00.")
    verified: bool = False
    confidence: float | None = Field(None, ge=0, le=1, description="Chance this is a real requirement, extracted correctly. Set by extract (CONFIDENCE).")


class Evidence(Cite):
    value: str | None = None
    unit: str | None = None


class Finding(BaseModel):
    requirement_id: str
    doc: str = Field(description="Supplier document checked.")
    verdict: Verdict
    confidence: float = Field(ge=0, le=1)
    evidence: Evidence | None = None
    reason: str
    decided_by: DecidedBy
    needs: list[str] = Field(default_factory=list, description="What a person must check.")


class PackageValue(BaseModel):
    value: float
    unit: str
    cite: Cite
    confidence: float = Field(
        default_factory=lambda data: CONFIDENCE["requirement_numeric"] if data["cite"].verified else 0.0,
        ge=0, le=1,
        description="Rating confidence. Defaults to the numeric extraction policy for verified citations "
                    "and zero when verification is absent.",
    )


class PackageRecord(BaseModel):
    package: str = Field(description="Package name in this project, e.g. transformer_t1.")
    type: PackageType
    doc: str
    supplier_doc: bool = True
    values: dict[str, PackageValue | None] = Field(default_factory=dict)


class Link(BaseModel):
    from_package: str
    to_package: str
    cite: Cite | None = None
    source: Literal["document", "caller"]


class InterfaceInput(BaseModel):
    package: str
    name: str
    value: float
    unit: str
    cite: Cite


class InterfaceResult(BaseModel):
    rule: Literal["fault_duty", "voltage_match", "secondary_protection", "ups_bypass", "chiller_feeder",
                  "generator_ats", "ground_fault", "not_screened"]
    from_package: str
    to_package: str
    state: State
    inputs: list[InterfaceInput] = Field(default_factory=list)
    calc: str = ""
    result: float | None = None
    limit: float | None = None
    margin_pct: float | None = Field(None, description="(limit - result) / limit * 100. Negative = over.")
    assumptions: list[str] = Field(default_factory=list)
    action: str = ""
    needs: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class PageText(BaseModel):
    page: int
    text: str


class Repoint(BaseModel):
    id: str = Field(description="Finding or requirement id from the old version.")
    old_page: int
    new_page: int | None
    status: Literal["unchanged", "moved", "stale", "removed"]
    confidence: float | None = Field(None, ge=0, le=1, description="Chance the status is right (CONFIDENCE).")


class Change(BaseModel):
    type: Literal["modified", "added", "removed"]
    class_: Literal["layout", "value", "wording"] = Field(alias="class")
    requirement: bool
    old: PageText | None = None
    new: PageText | None = None
    removed_words: str = ""
    added_words: str = ""
    affected_findings: list[str] = Field(default_factory=list)
    affected_interfaces: list[str] = Field(default_factory=list, description="'rule:from->to' keys.")
    confidence: float | None = Field(None, ge=0, le=1, description="Chance the change and its class are right (CONFIDENCE).")

    model_config = {"populate_by_name": True}


ClockBasis = Literal["approval", "order", "unknown"]


class LeadTime(BaseModel):
    """A quoted delivery lead time. The factory clock usually starts at the approved submittal or
    release to manufacture, not the purchase order; "unknown" is treated as approval, the later event."""
    weeks_min: float = Field(ge=0)
    weeks_max: float = Field(ge=0)
    basis: ClockBasis = Field("unknown", description="Event the lead time counts from: approval/release or order.")
    cite: Cite | None = None


class Adjustment(BaseModel):
    """A commercial line on one bid: scope the bid excludes that must be added back, or an allowance
    the base price already carries. Code decides how it counts; an unchecked line counts as unknown."""
    kind: Literal["add_back", "allowance"]
    item: str = Field(min_length=1, max_length=200)
    requirement_id: str | None = Field(None, description="Requirement whose deviates/missing blocker this add-back answers.")
    scope: Cite = Field(description="Where the bid states the exclusion or allowance; must be the bid's own document.")
    basis: Literal["firm", "estimate", "unknown"] = "unknown"
    amount: float | None = Field(None, ge=0)
    currency: str | None = Field(None, description="Defaults to the bid price currency.")
    amount_cite: Cite | None = Field(None, description="Firm amounts only: the bid's quote that prints the amount.")
    approved_by: str | None = Field(None, description="Estimates only: who approved the buyer estimate.")
    approved_on: date | None = None


class Bid(BaseModel):
    bidder: str
    doc: str
    price: PackageValue | None = None
    qualifications: list[Cite] = Field(default_factory=list, description="Exclusions, clarifications, alternates.")
    lead_time: LeadTime | None = None
    adjustments: list[Adjustment] = Field(default_factory=list, description="Add-backs and allowances.")


class LevelCell(BaseModel):
    bidder: str
    finding: Finding


class LevelRow(BaseModel):
    requirement_id: str
    cells: list[LevelCell]
    shared_gap: bool = Field(description="True when no bid complies.")


class LedgerRow(BaseModel):
    """One bid's commercial total, computed in code from verified amounts."""
    bidder: str
    currency: str
    base: float | None = Field(None, description="Verified bid price; None when it is not usable.")
    firm: float = 0.0
    estimate: float = 0.0
    unknown_items: list[str] = Field(default_factory=list, description="Add-backs with no checked amount.")
    allowances: list[str] = Field(default_factory=list, description="Listed only: already in the base price.")
    known_total: float | None = Field(None, description="base + firm + estimate; a floor while unknown_items remain.")
    # Additive: present only when level_bids converted this bid to a base currency.
    converted_total: float | None = Field(None, exclude_if=lambda v: v is None,
                                          description="known_total in the base currency, rounded to cents.")
    notes: list[str] = Field(default_factory=list)


class FxRate(BaseModel):
    """An exchange rate for level_bids (additive). It counts only with a verified quote (source) or a named
    approver and date (then it is an estimate). A URL alone does not count: no network calls are made."""
    from_ccy: str
    to_ccy: str
    rate: float = Field(gt=0, description="Units of to_ccy per one from_ccy.")
    rate_date: date
    source: Cite | None = Field(None, description="Quote that prints the rate.")
    source_url: str | None = None
    approved_by: str | None = None
    approved_on: date | None = None


class Sensitivity(BaseModel):
    """Whether the price leader stays lowest when estimates and unpriced lines move within their range (additive)."""
    bidder: str = Field(description="The price leader.")
    against: str = Field(description="The other eligible bid compared.")
    item: str = Field("", description="Lines the threshold applies to.")
    max_amount: float | None = Field(None, description="Most those lines may total with the leader still lowest; None when no bound exists.")
    currency: str
    state: Literal["firm", "conditional", "hold"]


class Award(BaseModel):
    state: Literal["recommend", "needs_human"]
    bidder: str | None = None
    reasons: list[str] = Field(default_factory=list)
    open_items: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    ledger: list[LedgerRow] = Field(default_factory=list, description="Present when any bid has adjustments.")
    questions: list[str] = Field(default_factory=list, description="Drafted supplier questions for unpriced items.")
    # Additive: left out of the output when empty, so awards without adjustments serialise as before.
    sensitivity: list[Sensitivity] = Field(default_factory=list, exclude_if=lambda v: not v,
                                           description="Leader against each other eligible bid; present when any bid has adjustments.")


class DateItem(BaseModel):
    item: str
    required_on_site: date
    lead_time_weeks_min: float = Field(ge=0)
    lead_time_weeks_max: float = Field(ge=0)
    review_days: int = Field(0, ge=0, description="Days the engineer takes to review one submission.")
    cite: Cite | None = None
    lead_time_basis: ClockBasis = Field("unknown", description="Event the lead time counts from; unknown is treated as approval.")
    review_cite: Cite | None = Field(None, description="Quote that states the review period.")
    package: str | None = Field(None, description="Package whose open findings add resubmittal cycles.")
    open_findings: list[str] = Field(default_factory=list, description="Requirement ids not yet complying (deviates, missing, needs_human).")
    resubmittal_cycles: int = Field(1, ge=0, description="Revise-and-resubmit rounds expected when any finding is open.")
    supplier_days: int = Field(0, ge=0, description="Supplier's turnaround per resubmittal, typed by the caller; 0 = not included.")


class DateResult(BaseModel):
    item: str
    order_by_earliest: date = Field(description="Order-by date if lead time is at its max.")
    order_by_latest: date = Field(description="Order-by date if lead time is at its min.")
    spare_days_min: int
    spare_days_max: int
    state: Literal["on_track", "at_risk", "past_order_by"]
    calc: str
    confidence: float | None = Field(None, ge=0, le=1, description="Chance the state is right given its inputs (CONFIDENCE).")
    approve_by: date | None = Field(None, description="Latest approval/release date that meets the required-on-site date at the long lead time.")
    submit_by: date | None = Field(None, description="Latest date to submit for approval, after the review cycles still owed.")
    cycles: int = Field(1, ge=0, description="Review rounds counted: the first review plus expected resubmittals.")
    drivers: list[str] = Field(default_factory=list, description="What sets the date, largest first, each with its days.")
    action: str = Field("", description="What to do next, in the buyer's terms.")
    rank: int | None = Field(None, description="1 = most urgent item in this run.")


class RunInfo(BaseModel):
    tool: str
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cost_known: bool = Field(True, description="False when a model was called but its price is not configured: cost_usd is then 0 but the run was not free.")
    seconds: float = 0.0
    cache_hits: int = 0
    log_id: str = ""


# ---- Tool outputs. Every tool returns one of these; `error` is set instead of raising.

class Coverage(BaseModel):
    units: int = Field(description="Text units (sentences, list items, table rows) in the page range.")
    accounted: int = Field(description="Units the tool classified as requirement or not.")
    requirements: int = 0
    rejected_quotes: int = 0
    empty_pages: list[int] = Field(default_factory=list)
    ocr_pages: list[int] = Field(default_factory=list)
    unaccounted: list[str] = Field(default_factory=list, description="First 80 chars of each unit left over.")

    @property
    def line(self) -> str:
        return f"{self.accounted} of {self.units} text units accounted for"


class NotRequirement(BaseModel):
    page: int
    text: str = Field(max_length=120)
    category: Literal["heading", "admin", "definition", "informational", "reference", "other"]


class ExtractResult(BaseModel):
    doc: str
    first_page: int
    last_page: int
    requirements: list[Requirement] = Field(default_factory=list)
    not_requirements: list[NotRequirement] = Field(default_factory=list)
    coverage: Coverage
    needs_human: list[str] = Field(default_factory=list)
    run: RunInfo
    error: str | None = None


class SubmittalResult(BaseModel):
    doc: str
    package: PackageRecord | None = None
    findings: list[Finding] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict, description="verdict -> count")
    needs_human: list[str] = Field(default_factory=list)
    run: RunInfo
    error: str | None = None


class InterfaceRun(BaseModel):
    results: list[InterfaceResult] = Field(default_factory=list)
    study_update_request: str | None = Field(None, description="Draft text for the engineer when any INVESTIGATE.")
    run: RunInfo
    error: str | None = None


class ChangeResult(BaseModel):
    same_document: bool
    addendum_like: bool = False
    changes: list[Change] = Field(default_factory=list)
    repointed: list[Repoint] = Field(default_factory=list)
    rerun: list[InterfaceResult] = Field(default_factory=list)
    study_update_request: str | None = Field(None, description="Draft text for the engineer when a re-run screen is INVESTIGATE.")
    untouched: list[str] = Field(default_factory=list, description="'rule:from->to' keys proved untouched.")
    counts: dict[str, int] = Field(default_factory=dict)
    needs_human: list[str] = Field(default_factory=list)
    run: RunInfo
    error: str | None = None


class LevelResult(BaseModel):
    rows: list[LevelRow] = Field(default_factory=list)
    award: Award | None = None
    delivery: list[DateResult] = Field(default_factory=list, description="One row per bidder with a lead time: item = bidder.")
    run: RunInfo
    error: str | None = None


class RecoveryOffer(BaseModel):
    """An offer the buyer already holds for a late item (additive). Code decides feasibility and price."""
    item: str
    kind: Literal["expedite", "substitute", "resequence", "air_freight"]
    party: Literal["supplier", "engineer", "buyer"] = Field(description="Who acts next on this offer, and confirms its price with whoever made it.")
    lead_time_weeks_min: float = Field(ge=0)
    lead_time_weeks_max: float = Field(ge=0)
    lead_time_cite: Cite
    premium: float | None = Field(None, ge=0)
    currency: str | None = None
    premium_cite: Cite | None = Field(None, description="Quote that prints the premium: the amount, until the whole price is confirmed.")
    approved_by: str | None = Field(None, description="Buyer estimate of the premium: who approved it.")
    approved_on: date | None = None
    valid_until: date | None = None
    valid_cite: Cite | None = None
    substitute_findings: list[str] = Field(default_factory=list, description="Requirement ids the substitute must comply with.")
    substitute_screens: list[str] = Field(default_factory=list, description="'rule:from->to' screens the substitute must PASS.")


class RecoveryPlan(BaseModel):
    """The cheapest supplied offers that bring every late item back on time (additive)."""
    state: Literal["firm", "needs_human"]
    picks: list[str] = Field(default_factory=list, description="'<item>: <kind> offer <n>', n = 1-based offer index.")
    total_premium: float | None = None
    currency: str | None = None
    lines: list[str] = Field(default_factory=list)
    open_items: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class DateRun(BaseModel):
    results: list[DateResult] = Field(default_factory=list)
    # Additive: present only when offers were passed.
    recovery: RecoveryPlan | None = Field(None, exclude_if=lambda v: v is None)
    run: RunInfo
    error: str | None = None


class LeadTimeRow(BaseModel):
    row_id: str
    family: Literal["transformer", "switchgear", "switchboard"]
    kva_min: float | None
    kva_max: float | None
    kv_min: float
    kv_max: float
    construction: Literal["liquid", "dry", "any", "na"]
    supply: Literal["stock", "custom", "any"]
    weeks_min: float = Field(ge=0)
    weeks_max: float = Field(ge=0)
    clock: ClockBasis
    source: str
    source_date: date
    cite: Cite
    band_cite: Cite | None = None
    sha256: str
    sha256_ok: bool = False


class LeadTimeSource(BaseModel):
    row_id: str
    source: str
    source_date: date
    clock: ClockBasis
    pdf: str
    cite: Cite
    sha256_ok: bool


class LeadTimeEstimate(BaseModel):
    item: str
    basis: Literal["firm", "estimate", "unknown"]
    weeks_min: float | None = None
    weeks_max: float | None = None
    clock: ClockBasis = "unknown"
    quote: LeadTime | None = None
    drivers: list[str] = Field(default_factory=list)
    sources: list[LeadTimeSource] = Field(default_factory=list)
    needs: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class LeadTimeRun(BaseModel):
    estimates: list[LeadTimeEstimate] = Field(default_factory=list)
    date_items: list[DateItem] = Field(default_factory=list)
    run: RunInfo
    error: str | None = None


# ---- find_equivalents (K1 §1.3). Tool output only: never sent to a model, so the prompt freeze is untouched.

EquivalentState = Literal["supported", "needs_human", "falls_short"]


class LibraryEntry(BaseModel):
    """One sheet in a candidate library (library.json)."""
    id: str
    doc: str = Field(description="A .pdf path relative to the library folder, or a bare id resolved in data/raw.")
    type: PackageType
    manufacturer: str = ""
    model: str = ""
    sample: bool
    sha256: str


class OpenRow(BaseModel):
    kind: Literal["finding", "screen"]
    ref: str = Field(description="Requirement id or 'rule:from->to'.")
    state: str = Field(description="Verdict or State as produced.")
    reason: str
    confidence: float | None = Field(None, description="The finding's or screen's own confidence.")
    cite: Cite | None = Field(None, description="The candidate's own quote and page.")


class EquivalentCandidate(BaseModel):
    id: str
    doc: str = Field(description="File name only.")
    manufacturer: str = ""
    model: str = ""
    sample: bool
    state: EquivalentState
    rank: int | None = Field(None, description="1 = best.")
    open_rows: int = Field(description="Full count of open rows.")
    unchecked_rows: int = Field(0, description="Findings whose reason starts 'not checked:', plus 1 when a package "
                                               "note starts 'package not checked:'.")
    rows: list[OpenRow] = Field(default_factory=list, description="Every deviates finding and every non-PASS applicable "
                                                                   "screen, never truncated; then other open rows up to 25 in total.")
    gate: str = Field("", description="substitute_gate text, verbatim.")
    blockers: list[str] = Field(default_factory=list, description="Every other reason it is not supported; "
                                                                  "supported <=> gate == '' and not blockers.")
    warnings: list[str] = Field(default_factory=list, description="The check's needs_human lines and the needs of "
                                                                  "each applicable screen.")
    package: PackageRecord | None = None
    screens: list[InterfaceResult] = Field(default_factory=list, description="Applicable screens only.")
    confidence: float = Field(ge=0, le=1)
    error: str | None = None


class EquivalentsResult(BaseModel):
    package: str
    package_type: PackageType
    library: str = Field(description="Folder name only.")
    verdict: Literal["equivalent_found", "no_verified_equivalent"]
    candidates: list[EquivalentCandidate] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list, description="'<id>: <reason>'.")
    needs_human: list[str] = Field(default_factory=list)
    run: RunInfo
    error: str | None = None
