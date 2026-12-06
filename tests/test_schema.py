import pytest
from pydantic import ValidationError

from interlock import submittal
from interlock.schema import CONFIDENCE, Coverage, PackageValue


def test_package_rating_gets_confidence_when_built(monkeypatch):
    quote = "Capacity rating: 500 kVA."
    proposal = submittal.Ratings(values=[
        submittal.Rating(name="kva", page=1, quote=quote, value="500", unit="kVA"),
    ])
    page = f"{quote}\nTransformer nameplate data for the indoor distribution equipment."
    monkeypatch.setattr(submittal.docs, "load", lambda doc: [page])
    monkeypatch.setattr(submittal, "_ask", lambda *args: (proposal, None))
    record, notes = submittal.build_package("supplier.pdf", "t1", "transformer", llm=object())
    rating = record.values["kva"]
    assert rating is not None, notes
    assert rating.cite.verified and rating.value == 500
    assert rating.model_dump()["confidence"] == CONFIDENCE["requirement_numeric"]


def test_coverage_accepts_saved_json_without_ocr_pages():
    assert Coverage.model_validate({"units": 10, "accounted": 8, "requirements": 3}).ocr_pages == []


def test_package_value_accepts_legacy_json_and_bounds_explicit_confidence():
    old = {"value": 500, "unit": "kVA", "cite": {"doc": "supplier.pdf", "page": 1, "quote": "500 kVA"}}
    assert PackageValue.model_validate(old).confidence == 0
    assert PackageValue.model_validate({**old, "confidence": 0.75}).confidence == 0.75
    with pytest.raises(ValidationError, match="confidence"):
        PackageValue.model_validate({**old, "confidence": 1.1})
