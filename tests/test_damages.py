"""A damages quote counts only when it states one amount as a daily rate."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from interlock import service
from interlock.inputs import daily_damages, price_cite
from interlock.paths import InputError
from interlock.schema import Cite, DateItem, PackageValue, RecoveryOffer

ROOT = Path(__file__).resolve().parents[1]
PERIOD = "damages quote names another period, a cap or a limit: compare by hand"
MANY = "damages quote prints more than one amount: compare by hand"
NOT_DAILY = "damages quote does not state this amount as a daily rate"
DEMO = "Liquidated damages: USD 2,500 per calendar day of late delivery"
TODAY = date(2026, 12, 8)
ROS = date(2027, 6, 1)

REFUSED = [
    ("USD 2,500 per week (about USD 357 a day)", PERIOD),
    ("USD 2,500 per week, subject to a daily maximum of USD 500", PERIOD),
    ("USD 2,500 per week; interest accrues daily", PERIOD),
    ("USD 2,500 per week. Notice is given each day of delay.", PERIOD),
    ("USD 2,500 lump sum, not per day", PERIOD),
    ("USD 2,500 per day per week", PERIOD),
    ("a day's delay costs USD 2,500 weekly", PERIOD),
    ("USD 2,500 per day, capped at USD 10,000", PERIOD),
    ("USD 2,500 a day, capped at 10%", PERIOD),
    ("a daily maximum of USD 2,500", PERIOD),
    ("USD 2,500 per working day", PERIOD),
    ("USD 2,500 per diem", NOT_DAILY),
    ("USD 2,500 for every day", NOT_DAILY),
    ("USD 2,500 per day or USD 100 per day", MANY),
]
ACCEPTED = [
    DEMO,
    "USD 2,500 per day",
    "2,500 USD per day",
    "USD 2,500/day",
    "a daily rate of USD 2,500",
    "USD 2,500 for each day of delay",
]


@pytest.mark.parametrize(("quote", "reason"), REFUSED)
def test_daily_damages_refuses(quote: str, reason: str):
    with pytest.raises(InputError, match=f"^{re.escape(reason)}$"):
        daily_damages(quote, 2500)


@pytest.mark.parametrize("quote", ACCEPTED)
def test_daily_damages_accepts(quote: str):
    assert daily_damages(quote, 2500) is None


def test_demo_project_quote_is_a_daily_rate():
    ld = json.loads((ROOT / "examples/demo/project.json").read_text(encoding="utf-8"))["ld_per_day"]
    assert ld["quote"] == DEMO
    daily_damages(ld["quote"], ld["value"])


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
    refused = "USD 2,500 per week (about USD 357 a day)"
    path = tmp_path / "damages.pdf"
    _pdf(path, [DEMO, refused])
    doc = str(path)
    assert price_cite(Cite(doc=doc, page=1, quote=DEMO), 2500, "USD", daily=True).verified
    with pytest.raises(InputError, match=f"^{re.escape(PERIOD)}$"):
        price_cite(Cite(doc=doc, page=1, quote=refused), 2500, "USD", daily=True)
    ok, reason = service._check_ld(PackageValue(value=2500, unit="USD", cite=Cite(doc=doc, page=1, quote=DEMO)))
    assert ok is not None and ok.cite.verified and reason is None
    bad, why = service._check_ld(PackageValue(value=2500, unit="USD", cite=Cite(doc=doc, page=1, quote=refused)))
    assert bad is not None and bad.cite.verified is False and why == PERIOD


def test_date_consequence_names_why_a_weekly_quote_is_not_compared(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    refused = "USD 2,500 per week (about USD 357 a day)"
    path = tmp_path / "offer.pdf"
    _pdf(path, ["14 to 14 weeks.", "Expedite premium USD 10,000.", DEMO, refused])
    doc = str(path)
    items = [DateItem(item="T1", required_on_site=ROS, lead_time_weeks_min=20, lead_time_weeks_max=30)]
    offer = RecoveryOffer(item="T1", kind="expedite", party="supplier", lead_time_weeks_min=14,
                          lead_time_weeks_max=14, lead_time_cite=Cite(doc=doc, page=1, quote="14 to 14 weeks"),
                          premium=10000, currency="USD",
                          premium_cite=Cite(doc=doc, page=1, quote="Expedite premium USD 10,000"))

    def run(quote: str | None):
        ld = None if quote is None else PackageValue(value=2500, unit="USD", cite=Cite(doc=doc, page=1, quote=quote))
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
