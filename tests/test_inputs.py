import json

import pytest

from interlock.inputs import number_cite, price_cite
from interlock.paths import InputError
from interlock.schema import Cite


@pytest.mark.parametrize("text,numbers", [("18-week", [18, 18]), ("30 to 38 weeks", [30, 38]),
                                          ("44-52 weeks", [44, 52]), ("600 A", [600])])
def test_week_span(tmp_path, monkeypatch, text, numbers):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    path = tmp_path / "page.json"
    quote = f"The supplier proposal states {text} for the main distribution switchboard."
    path.write_text(json.dumps([quote]))
    cite = Cite(doc=str(path), page=1, quote=quote)
    if text == "600 A":
        with pytest.raises(InputError):
            number_cite(cite, numbers)
    else:
        assert number_cite(cite, numbers).verified


@pytest.mark.parametrize("quote,currency,verified", [
    ("Total Bid Price: USD 412,000", "EUR", False),
    ("Total Bid Price: USD 412,000", "usd", True),
    ("Total Bid Price: 412,000 USD", "EUR", False),
    ("Total Bid Price: 412,000 USD", "USD", True),
    ("Total Bid Price: 412,000", "EUR", True),
    ("Subtotal: USD 5,000; total: EUR 412,000", "EUR", True),
    ("Subtotal: 412,000; total: USD 412,000", "EUR", False),
    ("Total Bid Price: USD 412,000 EUR", "USD", False),
    ("Total Bid Price: €412,000", "USD", False),
    ("Total Bid Price: €412,000", "EUR", True),
    # A bare "$" names the dollar family: USD bids printed as "$398,500" must still verify.
    ("Total Bid Price: $412,000", "USD", True),
    ("Total Bid Price: $412,000", "CAD", True),
    ("Total Bid Price: $412,000", "EUR", False),
    ("Total Bid Price: US$ 412,000", "CAD", False),
    ("Total Bid Price: US$412,000", "EUR", False),
    ("Total Bid Price: US$412,000", "USD", True),
])
def test_price_citation_binds_printed_currency_to_the_amount(tmp_path, monkeypatch, quote, currency, verified):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    path = tmp_path / "bid.json"
    path.write_text(json.dumps([f"Equipment supply proposal and commercial terms.\n{quote}"]), encoding="utf-8")
    cite = Cite(doc=str(path), page=1, quote=quote)
    if verified:
        assert price_cite(cite, 412000, currency).verified
    else:
        with pytest.raises(InputError, match="price currency does not match the quote"):
            price_cite(cite, 412000, currency)


@pytest.mark.parametrize(("quote", "value", "total", "reason"), [
    ("The base price is not USD 100000; the firm total price is USD 150000.", 100000, False, "negates"),
    ("Price excluding USD 2,000 freight.", 2000, False, "negates"),
    ("Rental cost USD 100 per month for 36 months.", 100, True, "per period"),
    ("Unit price: USD 4,500 each.", 4500, True, "per period"),
    ("The base price is not USD 100000; the firm total price is USD 150000.", 150000, True, None),
    ("Rental cost USD 100 per month.", 100, False, None),  # a rate is fine where a rate is asked for
    ("Total Bid Price: USD 412,000 per lot", 412000, True, None),
])
def test_negated_or_per_period_amount_is_not_a_bid_total(tmp_path, monkeypatch, quote, value, total, reason):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    path = tmp_path / "bid.json"
    path.write_text(json.dumps([f"Equipment supply proposal and commercial terms.\n{quote}"]), encoding="utf-8")
    cite = Cite(doc=str(path), page=1, quote=quote)
    if reason is None:
        assert price_cite(cite, value, "USD", total=total).verified
    else:
        with pytest.raises(InputError, match=reason):
            price_cite(cite, value, "USD", total=total)
