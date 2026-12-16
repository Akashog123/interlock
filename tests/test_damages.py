"""A damages quote counts only when it states one amount as a daily rate."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from interlock import recovery, service
from interlock.inputs import daily_damages, price_cite
from interlock.paths import InputError
from interlock.prices import one_payment, whole_clause
from interlock.schema import Cite, DateItem, PackageValue, RecoveryOffer

ROOT = Path(__file__).resolve().parents[1]
from interlock.prices import NOT_PLAIN, NOT_VALUE, NOT_WHOLE

PERIOD = NOT_PLAIN
DEMO = "Liquidated damages: USD 2,500 per calendar day of late delivery"
TODAY = date(2026, 12, 8)
ROS = date(2027, 6, 1)

# Every wording the Gate 2 reviews used to get a comparison printed. An allow-list refuses them all.
REFUSED = [
    "USD 2,500 per week (about USD 357 a day)",
    "USD 2,500 per week, subject to a daily maximum of USD 500",
    "USD 2,500 per week; interest accrues daily",
    "USD 2,500 per week. Notice is given each day of delay.",
    "USD 2,500 lump sum, not per day",
    "USD 2,500 per day per week",
    "a day's delay costs USD 2,500 weekly",
    "USD 2,500 per day, capped at USD 10,000",
    "USD 2,500 a day, capped at 10%",
    "a daily maximum of USD 2,500",
    "USD 2,500 per working day",
    "USD 2,500 per diem",
    "USD 2,500 for every day",
    "USD 2,500 per day or USD 100 per day",
    "USD 2,500 per day of delay up to 20 days",
    "USD 2,500 per day for the first ten days only",
    "USD 2,500 per day plus costs",
    "USD 2,500 per day, then 5,000 thereafter",
    "USD 2,500 per day, subject to a quarterly adjustment",
    "Liquidated damages of USD 2,500 per day do not apply to this order",
    "Liquidated damages are waived; previously USD 2,500 per day",
    "up to USD 2,500 per day",
    "Early completion bonus: USD 2,500 per day",
    "USD 2,500 per day per MVA",
    "USD 2,500 per day for each transformer",
    "USD 2,500 per day after a 14-day grace period",
    "USD 2,500 per day or the Buyer's actual loss, whichever is greater",
    "USD 2,500 per day (USD 17,500 per week)",
    "Liquidated damages are not USD 2,500 per day",
    "2.500,00 EUR per day",
    "USD 2,500 per-day",
    "2,500 per day",
]
REFUSED += [
    # Round 4: no "Liquidated damages" lead-in, so the amount could be anything (a bonus, a fee).
    "USD 2,500 per day",
    "$2,500 per day",
    "Early completion bonus USD 2,500 per day",
    "Damages: USD 2,500 per day",
    "Liquidated damages: ¢2,500 per day",
    "Liquidated damages: 2,500¢ per day",
    "Liquidated damages: ¤2,500 per day",
    # Round 5: a bare $ or ¥ names a family of currencies, not the premiums' one.
    "Liquidated damages: $2,500 per day",
    "Liquidated damages: ¥250,000 per day",
]
ACCEPTED = [
    DEMO,
    "Liquidated damages: USD 2,500 per day",
    "Liquidated damages: 2,500 USD per day",
    "Liquidated damages USD 2,500/day",
    "Liquidated damages: USD2,500/day",
    "Liquidated damages: US$2,500 per day",
    "Liquidated damages: USD 2,500 for each day of delay",
    "Liquidated damages shall be USD 2,500 per day.",
]


@pytest.mark.parametrize("quote", REFUSED)
def test_daily_damages_refuses(quote: str):
    with pytest.raises(InputError, match=f"^{re.escape(NOT_PLAIN)}$"):
        daily_damages(quote, 2500, "USD")


@pytest.mark.parametrize("quote", ["Liquidated damages: €2,500 per day", "Liquidated damages: £2,500 per day",
                                   "Liquidated damages: CA$2,500 per day", "Liquidated damages: EUR 2,500 per day"])
def test_daily_damages_refuses_another_currency(quote: str):
    with pytest.raises(InputError, match="^damages quote is not in USD$"):
        daily_damages(quote, 2500, "USD")


@pytest.mark.parametrize("quote", ACCEPTED)
def test_daily_damages_accepts(quote: str):
    assert daily_damages(quote, 2500, "USD") is None


def test_daily_damages_needs_the_value():
    with pytest.raises(InputError, match=f"^{re.escape(NOT_VALUE)}$"):
        daily_damages("Liquidated damages: USD 2,500 per day", 250, "USD")


PAGE = "Article 12 - Delivery and liquidated damages\n" + DEMO + "\nExcerpt only: the other terms.\n"


def test_whole_clause_accepts_the_demo_line():
    whole_clause(DEMO, PAGE)
    whole_clause(DEMO, DEMO + ".")


@pytest.mark.parametrize("page", [
    PAGE.replace("late delivery\n", "late delivery for up to 20 days\n"),
    "Unless waived in writing, " + DEMO + "\n",
    DEMO + ", capped at 10%.\n",
    DEMO + "\nSummary: " + DEMO + ", capped at USD 50,000.\n",
    DEMO + ".\nSummary: " + DEMO + " for up to 20 days only.\n",
    DEMO + "\nLiquidated damages: USD 2,500\nper calendar day of late delivery for up to 20 days only.\n",
    DEMO + "\nLiquidated dam-\nages: USD 2,500 per calendar day of late delivery for 20 days only.\n",
    "No such clause here.\n",
    "",
])
def test_whole_clause_refuses_a_cropped_line_or_copy(page: str):
    with pytest.raises(InputError, match=f"^{re.escape(NOT_WHOLE)}$"):
        whole_clause(DEMO, page)


def test_whole_clause_does_not_read_neighbouring_lines():
    """Text order is not layout order; the comparison line asks a person instead (see test_recovery)."""
    whole_clause(DEMO, "1. Only if the Buyer elects\n" + DEMO + "\n20 days maximum.\n")


def test_demo_project_quote_is_a_daily_rate():
    ld = json.loads((ROOT / "examples/demo/project.json").read_text(encoding="utf-8"))["ld_per_day"]
    assert ld["quote"] == DEMO
    daily_damages(ld["quote"], ld["value"], ld["currency"])


def _pdf(path: Path, lines: list[str]) -> None:
    import pymupdf
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        y = 72
        for line in lines:
            page.insert_text((50, y), line, fontsize=11)
            y += 28
        pdf.save(path)


def test_price_cite_and_check_ld_on_a_pdf(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    refused = "USD 3,000 per week (about USD 429 a day)"
    path = tmp_path / "damages.pdf"
    _pdf(path, [DEMO, refused])
    doc = str(path)
    assert price_cite(Cite(doc=doc, page=1, quote=DEMO), 2500, "USD", daily=True).verified
    with pytest.raises(InputError, match=f"^{re.escape(PERIOD)}$"):
        price_cite(Cite(doc=doc, page=1, quote=refused), 3000, "USD", daily=True)
    ok, reason = service._check_ld(PackageValue(value=2500, unit="USD", cite=Cite(doc=doc, page=1, quote=DEMO)))
    assert ok is not None and ok.cite.verified and reason is None
    bad, why = service._check_ld(PackageValue(value=3000, unit="USD", cite=Cite(doc=doc, page=1, quote=refused)))
    assert bad is not None and bad.cite.verified is False and why == PERIOD


def test_date_consequence_names_why_a_weekly_quote_is_not_compared(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    refused = "USD 3,000 per week (about USD 429 a day)"
    path = tmp_path / "offer.pdf"
    _pdf(path, ["14 to 14 weeks.", "Expedite premium USD 10,000.", DEMO, refused])
    doc = str(path)
    items = [DateItem(item="T1", required_on_site=ROS, lead_time_weeks_min=20, lead_time_weeks_max=30)]
    offer = RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=14,
                          lead_time_weeks_max=14, lead_time_cite=Cite(doc=doc, page=1, quote="14 to 14 weeks"),
                          premium=10000, currency="USD",
                          premium_cite=Cite(doc=doc, page=1, quote="Expedite premium USD 10,000"))

    def run(quote: str | None):
        value = 3000 if quote == refused else 2500
        ld = None if quote is None else PackageValue(value=value, unit="USD", cite=Cite(doc=doc, page=1, quote=quote))
        result = service.date_consequence(items, TODAY, offers=[offer], ld_per_day=ld)
        assert result.error is None and result.recovery is not None
        return result.recovery

    plain, accepted, weekly = run(None), run(DEMO), run(refused)
    assert any("vs liquidated damages" in line for line in accepted.lines)
    assert not any(line.startswith("liquidated damages not compared:") for line in accepted.lines)
    assert accepted.state == plain.state and accepted.open_items == plain.open_items and accepted.picks == plain.picks
    assert weekly.picks == plain.picks and weekly.state == plain.state and weekly.open_items == plain.open_items
    assert not any("vs liquidated damages" in line for line in weekly.lines)
    assert f"liquidated damages not compared: {PERIOD}" in weekly.lines


def test_whole_clause_period_on_the_quote_still_finds_a_longer_copy():
    page = DEMO + ".\nSummary: " + DEMO + " for up to 20 days only.\n"
    with pytest.raises(InputError, match=f"^{re.escape(NOT_WHOLE)}$"):
        whole_clause(DEMO + ".", page)
    whole_clause(DEMO + ".", DEMO + "\n" + DEMO + ".\n")


def test_daily_damages_reads_a_qualified_unit():
    daily_damages("Liquidated damages: USD 2,500 per day", 2500, "US$")


@pytest.mark.parametrize("premium_quote", [
    "Expedite premium USD 10,000 per week", "Expedite premium USD 10,000 per unit",
    "Weekly expedite premium: USD 10,000", "Expedite premium: USD 10,000 per working day",
    "USD 10,000 for each week of acceleration", "USD 10,000 every week", "USD 10,000 per working week",
    "Expedite premium: USD 10,000 fortnightly", "Quarterly expedite premium: USD 10,000",
    "Expedite premium: USD 10,000 a shipment", "Expedite premium: USD 10,000 subject to approval",
    "Expedite premium: up to USD 10,000", "Estimated expedite premium: USD 10,000",
    "Expedite premium: USD 10,000 plus air freight at cost", "Expedite premium: USD 10,000 apiece",
    "Expedite premium: $10,000", "Price: USD 10,000", "Fee: USD 10,000", "Total: USD 10,000", "USD 10,000",
    "USD 10,000 total",
])
def test_a_periodic_premium_is_not_a_quoted_one_off(tmp_path, monkeypatch, premium_quote):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    path = tmp_path / "offer.pdf"
    _pdf(path, ["14 to 14 weeks.", premium_quote + ".", DEMO])
    doc = str(path)
    items = [DateItem(item="T1", required_on_site=ROS, lead_time_weeks_min=20, lead_time_weeks_max=30)]
    offer = RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=14,
                          lead_time_weeks_max=14, lead_time_cite=Cite(doc=doc, page=1, quote="14 to 14 weeks"),
                          premium=10000, currency="USD", premium_cite=Cite(doc=doc, page=1, quote=premium_quote))
    ld = PackageValue(value=2500, unit="USD", cite=Cite(doc=doc, page=1, quote=DEMO))
    result = service.date_consequence(items, TODAY, offers=[offer], ld_per_day=ld)
    assert result.error is None and result.recovery is not None
    assert result.recovery.state == "needs_human"
    assert not any("vs liquidated damages" in line for line in result.recovery.lines)



def _premium_plan(tmp_path, monkeypatch, page_lines, premium_quote, ld_unit="USD"):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    path = tmp_path / "offer.pdf"
    _pdf(path, page_lines)
    doc = str(path)
    items = [DateItem(item="T1", required_on_site=ROS, lead_time_weeks_min=20, lead_time_weeks_max=30)]
    amount = int(re.search(r"\d[\d,]*", premium_quote)[0].replace(",", ""))
    offer = RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=14,
                          lead_time_weeks_max=14, lead_time_cite=Cite(doc=doc, page=1, quote="14 to 14 weeks"),
                          premium=amount, currency="USD", premium_cite=Cite(doc=doc, page=1, quote=premium_quote))
    ld = PackageValue(value=2500, unit=ld_unit, cite=Cite(doc=doc, page=1, quote=DEMO))
    result = service.date_consequence(items, TODAY, offers=[offer], ld_per_day=ld)
    assert result.error is None and result.recovery is not None
    return result.recovery


def test_a_premium_cut_from_a_periodic_line_is_not_firm(tmp_path, monkeypatch):
    plan = _premium_plan(tmp_path, monkeypatch, ["14 to 14 weeks.", "Expedite premium: USD 10,000 per week", DEMO],
                         "Expedite premium: USD 10,000")
    assert plan.state == "needs_human"
    assert not any("vs liquidated damages" in line for line in plan.lines)


@pytest.mark.parametrize("premium_quote", ["Expedite premium: USD 24,000", "Substitution premium: USD 18,500",
                                           "Lump sum USD 9,200", "Air freight surcharge USD 9,200",
                                           "Expedite premium: USD 24,000 (one-time)", "One-time fee: USD 9,200",
                                           "Expedite premium of USD 24,000, payable once",
                                           "Fixed expedite fee: USD 10,000", "One-off surcharge: USD 10,000",
                                           "Expedite premium: USD 10,000 (lump-sum)",
                                           "Total expedite premium: USD 24,000",
                                           "Lump-sum expedite premium: USD 10,000",
                                           "Expedite premium: USD 10,000 (one time)",
                                           "Expediting fee: USD 10,000 flat", "Expedite premium: USD 10,000 (total)",
                                           "Flat expedite fee: USD 10,000",
                                           "One-off expediting charge: USD 10,000 (once)",
                                           "Expedite premium: USD 10,000 all-in",
                                           "Expedite premium: USD 10,000 (all-in)",
                                           "Expedite premium: USD 10,000 (one-off payment)",
                                           "Expediting fee: USD 10,000 for the entire order",
                                           "Fixed price expedite fee: USD 10,000",
                                           "Fixed-price expedite fee: USD 10,000",
                                           "Expedite premium: USD 10,000 (one-time payment)",
                                           "Expediting fee: USD 10,000 (flat fee)",
                                           "One-time expediting charge: USD 10,000 (fixed price)",
                                           "Expedite premium: USD 10,000 one-time payment",
                                           "Expedite premium: USD 10,000 (one time payment)",
                                           "Expedite premium: USD 10,000 one time payment",
                                           "Expedite premium: USD 10,000 one-off payment",
                                           "Expedite premium: USD 10,000 (fixed-price)"])
def test_a_one_off_premium_on_its_own_line_is_priced(tmp_path, monkeypatch, premium_quote):
    plan = _premium_plan(tmp_path, monkeypatch, ["14 to 14 weeks.", premium_quote, DEMO], premium_quote)
    assert plan.picks and len(plan.open_items) == 1 and recovery.WHOLE_PRICE in plan.open_items[0]
    assert any("vs liquidated damages" in line for line in plan.lines)


def test_a_qualified_damages_unit_is_compared_end_to_end(tmp_path, monkeypatch):
    plan = _premium_plan(tmp_path, monkeypatch, ["14 to 14 weeks.", "Expedite premium: USD 10,000", DEMO],
                         "Expedite premium: USD 10,000", ld_unit="US$")
    assert any("vs liquidated damages" in line for line in plan.lines), plan.lines


def test_whole_clause_hyphen_join_does_not_hide_a_capped_copy():
    page = "Terms of late-\n" + DEMO.lower() + "\nSummary: " + DEMO + " for up to 20 days only.\n"
    with pytest.raises(InputError, match=f"^{re.escape(NOT_WHOLE)}$"):
        whole_clause(DEMO.lower(), page)


def test_whole_clause_removed_line_does_not_join_a_capped_copy():
    quote = DEMO.lower()
    page = "Terms of late-\n" + quote + "\n" + quote + " for up to 20 days\n"
    with pytest.raises(InputError, match=f"^{re.escape(NOT_WHOLE)}$"):
        whole_clause(quote, page)


def test_whole_clause_hyphen_join_does_not_hide_a_periodic_premium_copy():
    quote = "expedite premium: USD 10,000"
    page = quote + "\nOption B-\n" + quote + " per week\n"
    with pytest.raises(InputError):
        whole_clause(quote, page, "premium quote")


def test_us_dollar_signs_are_one_currency_across_offers(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    path = tmp_path / "offer.pdf"
    _pdf(path, ["14 to 14 weeks.", "16 to 16 weeks.", "Expedite premium: USD 10,000", "Expedite premium: US$ 9,000",
                DEMO])
    doc = str(path)
    items = [DateItem(item="T1", required_on_site=ROS, lead_time_weeks_min=20, lead_time_weeks_max=30)]

    def offer(weeks: int, amount: int, currency: str, quote: str) -> RecoveryOffer:
        return RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=weeks,
                             lead_time_weeks_max=weeks,
                             lead_time_cite=Cite(doc=doc, page=1, quote=f"{weeks} to {weeks} weeks"),
                             premium=amount, currency=currency, premium_cite=Cite(doc=doc, page=1, quote=quote))

    offers = [offer(14, 10000, "USD", "Expedite premium: USD 10,000"),
              offer(16, 9000, "US$", "Expedite premium: US$ 9,000")]
    ld = PackageValue(value=2500, unit="USD", cite=Cite(doc=doc, page=1, quote=DEMO))
    plan = service.date_consequence(items, TODAY, offers=offers, ld_per_day=ld).recovery
    assert plan is not None and plan.picks, plan
    assert plan.currency == "USD" and not any("different currencies" in item for item in plan.open_items)


@pytest.mark.parametrize("page", [
    "expedite premium: USD 10,000\nOption B-\nexpedite premium:\nUSD 10,000 per week\n",
    "Expedite premium: USD 10,000\nRates after late-\nexpedite premium:\nUSD 10,000 per week\n",
    "Expedite premium: USD 10,000\nSummary: Expedite premium:\nUSD 10,000-\nweekly\n",
    "Expedite premium: USD 10,000\nco-\nexpedite\npremium: USD 10,000 per week\n",
    "Expedite premium: USD 10,000\nExpedite premium: USD 10,000per week\n",
    "expedite premium: USD 10,000\nOption B-\nexpedite pre-\nmium: USD 10,000 per week\n",
    "Expedite premium: USD 10,000\nIf approved,Expedite premium: USD 10,000 per unit\n",
    "Terms late-\nexpedite premium: USD 10,000\nExpedite pre-\nmium: USD 10,000 per week\n",
    "Expedite premium: USD 10,000\nOption B.Expedite premium: USD 10,000 per week\n",
    "Expedite premium: USD 10,000\n2.Expedite premium: USD 10,000 per week\n",
    "Expedite premium: USD 10,000\nOption_Expedite premium: USD 10,000 per week\n",
])
def test_whole_clause_counts_every_copy_without_joins(page):
    quote = "expedite premium: USD 10,000" if page.startswith("expedite") else "Expedite premium: USD 10,000"
    with pytest.raises(InputError):
        whole_clause(quote, page, "premium quote")


def test_whole_clause_damages_hidden_split_copy():
    page = DEMO + "\nTerms of late-\nliquidated damages: USD 2,500 per calendar\nday of late delivery for up to 20 days\n"
    with pytest.raises(InputError):
        whole_clause(DEMO, page)


@pytest.mark.parametrize("page", [
    "Offer\nExpedite premium: USD 10,000\nValid until 2026\n",
    "Line above sec-\nExpedite premium: USD 10,000\n",
    "Expedite premium: USD 10,000\nExpedite premium: USD 10,000.\n",
    "Expedite premium: USD 10,000\nWe can re-\nsequence the order.\n",
])
def test_whole_clause_keeps_legitimate_pages(page):
    whole_clause("Expedite premium: USD 10,000", page, "premium quote")


def test_whole_clause_swap_attack_on_damages():
    quote = "liquidated damages: USD 2,500 per calendar day of late delivery"
    page = ("Note re-\n" + quote + "\nLiquidated dam-\nages: USD 2,500 per calendar day of late delivery, "
            "capped at 5%\n")
    with pytest.raises(InputError):
        whole_clause(quote, page)


def test_whole_clause_hyphenated_word_inside_the_quote():
    quote = "Expedite premium: USD 2,000 one-off"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\nExpedite premium: USD 2,000 one-\noff per week\n", "premium quote")


@pytest.mark.parametrize("hidden", [
    "Expedite premium: USD \uff12,000 per week",          # fullwidth digit
    "Expedite premium: USD \u0662,\u0660\u0660\u0660 per week",  # Arabic-Indic digits
    "\u0415xpedite premium: USD 2,000 per week",          # Cyrillic capital Ie
    "Expedite premium: USD 2,000 one-o\ufb00 per week",   # ff ligature
])
def test_whole_clause_counts_lookalike_copies(hidden):
    quote = "Expedite premium: USD 2,000" + (" one-off" if "o\ufb00" in hidden else "")
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\n" + hidden + "\n", "premium quote")


@pytest.mark.parametrize("page", [
    "Siemens M\u00fcnchen GmbH, Soci\u00e9t\u00e9 \u0160koda, 10 k\u03a9, 5 \u00b5s, 75 \u00b0C\n",
    ("\u672c\u62a5\u4ef7\u5305\u62ec\u52a0\u6025\u751f\u4ea7\u7684\u5168\u90e8\u8d39\u7528\uff0c"
    "\u4ef7\u683c\u5df2\u5305\u542b\u8fd0\u8f93\u548c\u4fdd\u9669\uff0c\u6709\u6548\u671f\u4e09\u5341\u5929\n"),
    ("\u0397 \u03c0\u03c1\u03bf\u03c3\u03c6\u03bf\u03c1\u03ac \u03b9\u03c3\u03c7\u03cd\u03b5\u03b9 "
    "\u03b3\u03b9\u03b1 \u03c4\u03c1\u03b9\u03ac\u03bd\u03c4\u03b1 \u03b7\u03bc\u03ad\u03c1\u03b5\u03c2\n"),
])
def test_whole_clause_keeps_non_ascii_text_beside_the_quote(page):
    whole_clause("Expedite premium: USD 24,000", page + "Expedite premium: USD 24,000\n", "premium quote")


@pytest.mark.parametrize("hidden", [
    "Expedite premium: USD $2,000 per week", "Expedite premium: USD \U0001f4b22,000 per week",
    "Expe\u3164dite premium: USD 2,000 per week",
    "Expedite premium: USD \u4e8c,\u3007\u3007\u3007 per week",
])
def test_whole_clause_counts_copies_with_signs_or_fillers(hidden):
    quote = "Expedite premium: USD 2,000"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\n" + hidden + "\n", "premium quote")


def test_whole_clause_counts_a_sign_dropped_copy_of_a_pound_quote():
    quote = "Expedite premium: \u00a32,000"
    for hidden in ("Expedite premium: 2,000 per week", "Expedite premium: \u20a42,000 per week"):
        with pytest.raises(InputError):
            whole_clause(quote, quote + "\n" + hidden + "\n", "premium quote")


def test_whole_clause_refuses_a_quote_with_non_ascii_digits():
    quote = "Expedite premium: USD \u0662,\u0660\u0660\u0660"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\nExpedite premium: USD 2,000 per week\n", "premium quote")


def test_whole_clause_counts_a_copy_with_a_sign_that_folds_to_letters():
    quote = "Expedite premium: INR 2,000"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\nExpedite premium: INR \u20a8 2,000 per week\n", "premium quote")


@pytest.mark.parametrize("other", [
    "Expedite premium: US$ 10,000 per week", "Expedite premium: USD 10,000.00 per unit",
    "Weekly rate 10 000", "Rate: CHF 10\u02bc000 per week", "USD 10\u2009000 monthly",
    "Expedite premium: USD10,000 per week", "Rate (item 7 10 000 USD/week), capped",
])
def test_whole_clause_refuses_the_amount_anywhere_else(other):
    quote = "Expedite premium: USD 10,000"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\n" + other + "\n", "premium quote", value=10000)


def test_whole_clause_amount_rule_keeps_the_demo_pages():
    page = ("Supplier A | Expedite offer for T1\nOffered: a priority factory slot for the submitted Model X-3000, 3000 kVA\n"
            "Expedited lead time for T1: 28 to 34 weeks after approved submittals\nExpedite premium: USD 24,000\n"
            "This offer is valid until 31 December 2026.\n")
    whole_clause("Expedite premium: USD 24,000", page, "premium quote", value=24000)
    whole_clause(DEMO, PAGE, value=2500)


@pytest.mark.parametrize("hidden", ["Expedite premium: CHF 2\u02bc000 per week", "Expedite premium\ua4fd CHF 2,000 per week"])
def test_whole_clause_drops_letters_that_print_as_punctuation(hidden):
    quote = "Expedite premium: CHF 2,000"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\n" + hidden + "\n", "premium quote")


def test_a_capped_damages_copy_keeps_its_reason_end_to_end(tmp_path, monkeypatch):
    plan = _premium_plan(tmp_path, monkeypatch,
                         ["14 to 14 weeks.", "Expedite premium: USD 10,000", DEMO, "Summary: " + DEMO + ", capped at 5%."],
                         "Expedite premium: USD 10,000")
    assert any(NOT_WHOLE in line for line in plan.lines), plan.lines


def test_whole_clause_amount_rule_keeps_lines_apart_and_reads_glued_codes():
    whole_clause("Expedite premium: USD10,000", "Expedite premium: USD10,000\n", "premium quote", value=10000)
    quote = "Expedite premium: USD 10,000.00"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\nExpedite premium: USD10,000 per week\n", "premium quote", value=10000)
    with pytest.raises(InputError):  # "Clause 4" then "500 USD ..." must not fold into 4500
        whole_clause("LD: USD 500", "LD: USD 500\nSee clause 4\n500 USD per day, capped\n", value=500)


@pytest.mark.parametrize("other", [
    "Rate: usd10,000 per week", "Rate: Rs.10,000 per week", "Rate: USD.10,000 weekly", "Rate ......10,000 USD weekly",
    "Air freight is charged at USD 10\n000 per week", "Air freight is charged at USD 10\x0c000 per week",
    "Rate: 10.000,00 EUR pro Woche", "Rate: USD 10,-\n000 weekly", "Order 110,000 pcs", "rateUSD10,000 weekly",
])
def test_amount_digits_anywhere_else_are_refused(other):
    quote = "Expedite premium: USD 10,000.00"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\n" + other + "\n", "premium quote", value=10000)


def test_amount_digits_inside_a_longer_group_are_refused():
    quote = "Expedite premium: USD 100,000.00"
    with pytest.raises(InputError):
        whole_clause(quote, quote + "\nRate: item 7 100 000 USD/week\n", "premium quote", value=100000)


@pytest.mark.parametrize("quote", ["Expedite premium: usd10,000", "Expedite premium: USD10000",
                                   "Expedite premium: USD 10,000 fixed price", "Expedite premium: USD 10,000 single payment",
                                   "Expedite premium: USD 10,000 (payable once)"])
def test_plain_one_off_premiums_stay_firm(quote):
    assert one_payment(quote) is None
    whole_clause(quote, "Expedite offer\nLead time: 28 to 34 weeks\n" + quote + "\nValid until 31 December 2026.\n",
                 "premium quote", value=10000)


@pytest.mark.parametrize("what", ["damages quote", "premium quote"])
@pytest.mark.parametrize("value", [5, 95, 99.99])
def test_an_amount_below_100_always_goes_to_a_person(what, value):
    quote = f"Expedite premium: USD {value}"
    with pytest.raises(InputError, match=f"^{what} is for less than 100"):
        whole_clause(quote, quote + "\n", what, value=value)
    whole_clause("Expedite premium: USD 100", "Expedite premium: USD 100\n", what, value=100)
    whole_clause("Resequence premium: USD 0", "Resequence premium: USD 0\nOffer 10, 20 weeks\n", what, value=0)


@pytest.mark.parametrize("tail", ["flat fee", "(flat fee)", "one-time fee", "(one-time fee)", "(one-off charge)",
                                  "one-off fee", "(one time charge)", "in total", "for the whole order", "(once)"])
def test_one_off_fee_wordings_are_one_payment(tail):
    assert one_payment(f"Expedite premium: USD 10,000 {tail}") is None


@pytest.mark.parametrize("tail", ["fee", "charge", "one-time fee per shipment", "flat fee per week",
                                  "(one-off charge per lot)", "once a week"])
def test_periodic_fee_wordings_are_not_one_payment(tail):
    with pytest.raises(InputError):
        one_payment(f"Expedite premium: USD 10,000 {tail}")


@pytest.mark.parametrize("dot", ["\ua78f", "\ua78c", "\u00b7"])
def test_a_middle_dot_read_as_a_letter_does_not_split_the_amount(dot):
    quote = "Expedite premium: USD 10,000"
    with pytest.raises(InputError):
        whole_clause(quote, f"{quote}\nAir freight is charged at USD 10{dot}000 per week\n", "premium quote", value=10000)


@pytest.mark.parametrize("beside", ["The premium is per transformer.", "per transformer", "per week of acceleration",
                                    "subject to factory approval"])
def test_a_paid_plan_is_never_firm_on_the_quote_alone(tmp_path, monkeypatch, beside):
    quote = "Expedite premium: USD 12,000"
    plan = _premium_plan(tmp_path, monkeypatch, ["14 to 14 weeks.", quote, beside, DEMO], quote)
    assert plan.state == "needs_human"
    assert any(recovery.WHOLE_PRICE in text for text in plan.open_items), plan.open_items


@pytest.mark.parametrize("quote", ["Expedite premium: EUR 125.000", "Expedite premium: EUR 125.000 flat fee",
                                   "Expedite premium: 125.000 EUR"])
def test_a_premium_with_one_dot_and_three_decimals_goes_to_a_person(quote):
    with pytest.raises(InputError, match="^premium quote has an amount such as 125.000"):
        one_payment(quote)


def test_damages_with_one_dot_and_three_decimals_go_to_a_person():
    with pytest.raises(InputError, match="^damages quote has an amount such as 125.000"):
        daily_damages("Liquidated damages: EUR 125.000 per day", 125, "EUR")
    daily_damages("Liquidated damages: EUR 125.50 per day", 125.5, "EUR")


@pytest.mark.parametrize("quote", ["Rush fee: USD 8,500", "Rush premium: USD 8,500.00", "Rush charge: USD 1,250,000"])
def test_a_rush_fee_is_a_premium_label(quote):
    assert one_payment(quote) is None
