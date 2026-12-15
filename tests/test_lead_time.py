import csv
import inspect
import io
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from data.leadtime import check_table
from interlock import docs, service
from interlock import lead_time as lt
from interlock.schema import (
    CONFIDENCE,
    Cite,
    DateItem,
    LeadTime,
    PackageRecord,
    PackageValue,
    RecoveryOffer,
)

HERE = Path(__file__).resolve().parents[1] / "data" / "leadtime"
TABLE = (HERE / "table.csv").read_text(encoding="utf-8")
TODAY = date(2026, 12, 15)
SITE = date(2027, 9, 20)
RAW = {r["row_id"]: r for r in csv.DictReader(io.StringIO(TABLE))}
PAD = "tr-tcg-pad-0-5mva"
GEAR = "sg-tcg-5-15kv"
BOARD = "sg-u46-memo"


def table(key=PAD, **changes):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=check_table.HEADER)
    writer.writeheader()
    writer.writerow(RAW[key] | changes)
    return stream.getvalue()


INVALID = [
    (PAD, {field: value}) for field, value in [
        ("source", " "), ("family", "other"), ("construction", "na"), ("supply", "maybe"),
        ("clock", "release"), ("source_date", "20260201"), ("page", "0"), ("sha256", "x"),
        ("quote", "x"*301), ("quote", "... 40-65 wk"), ("pdf", "../a.pdf"), ("pdf", "x.json"),
        ("kva_min", "-1"), ("kva_min", "inf"), ("kva_max", "Infinity"), ("kv_min", "nan"),
        ("kva_min", "5001"), ("kva_max", "inf"), ("kva_max", "5"), ("kva_min", "40"),
        ("range_min_weeks", "-1"), ("range_max_weeks", "inf"), ("range_max_weeks", "39"),
        ("range_min_weeks", "41"), ("quote", "0-5 MVA 40-65 months"),
        ("quote", "0-5 MVA special enclosures 40-65 weeks"), ("band_page", "1"),
        ("band_quote", "Low Voltage"), ("quote", "0-5 MVA 480 V 40-65 weeks"),
        ("quote", "0-5 MVA 15 kV 40-65 weeks"),
    ]
] + [
    (BOARD, {"construction": "any"}), (BOARD, {"kva_min": "0"}),
    (BOARD, {"band_quote": "switchboard"}), (BOARD, {"band_quote": "1001 V"}),
    (BOARD, {"band_page": "0"}), (BOARD, {"band_quote": "x"*301}),
    (GEAR, {"kv_min": "0"}), (GEAR, {"kv_min": "0", "kv_max": "1"}),
    (GEAR, {"kv_min": "4", "quote": "4 kV / 15 kV 52-72 weeks"}),
    (GEAR, {"kv_max": "27"}), (GEAR, {"kv_max": "inf"}),
    ("tr-se-ex-300up", {"quote": "300 kVA 8 weeks"}),
    ("tr-se-exn", {"band_quote": "Low voltage 9 kVA"}),
]
# Rules check_table.py tests only against the source PDF (page range, digest, weeks re-read).
NEEDS_PDF = {("page", "0"), ("sha256", "x"), ("range_min_weeks", "41"), ("quote", "0-5 MVA 40-65 months"),
             ("band_page", "0")}
# Stricter here than check_table.py: the contract says YYYY-MM-DD; date.fromisoformat also takes 20260201.
STRICTER = {("source_date", "20260201")}


@pytest.mark.parametrize("key,changes", INVALID)
def test_invalid_rows(key, changes):
    with pytest.raises(ValueError, match=key):
        lt.parse_table(table(key, **changes))


@pytest.mark.parametrize("key,changes", INVALID)
def test_checker_rejects_the_same_rows(tmp_path, monkeypatch, key, changes):
    """R7: parse_table and check_table.py apply the same rules (static rules always; all rules with the PDFs)."""
    rule = next(iter(changes.items()))
    if rule in STRICTER:
        assert not [e for e in check_table.check_row(RAW[key] | changes, TODAY, {}) if "machine" not in e]
        return
    present = all((HERE / row["pdf"]).exists() for row in RAW.values())
    if not present:
        if rule in NEEDS_PDF:
            pytest.skip("check_table.py checks this rule against the source PDF, not on this machine")
        monkeypatch.setattr(check_table, "HERE", tmp_path)
    try:
        errors = [e for e in check_table.check_row(RAW[key] | changes, TODAY, {}) if "not on this machine" not in e]
    except ValueError:  # the checker builds a Cite: a quote over 300 characters raises
        errors = ["raised"]
    assert errors


@pytest.mark.parametrize("proof", ["low-voltage", "Low Voltage", "UL 891", "208Y/120V", "1,000 V", "0.6 kV"])
def test_checker_accepts_the_same_band_proof(tmp_path, monkeypatch, proof):
    monkeypatch.setattr(check_table, "HERE", tmp_path)  # static rules only: a made-up band quote is not on p7
    row = RAW[BOARD] | {"band_quote": proof}
    assert check_table.check_row(row, TODAY, {}) == [f"pdf {row['pdf']} not on this machine"]


def test_mirrors():
    from interlock import paths
    from interlock.inputs import SPAN

    assert lt._SPAN == SPAN and lt.KV_CLASSES == check_table.KV_CLASSES
    assert lt._PDF.pattern == paths.FILE_NAME.pattern and lt._PDF.flags == paths.FILE_NAME.flags
    for text in ["40\u201365 wk", "0\u2013 5 MVA", "trans-\nformer\u00a0\u201cUL 891\u201d \ufb01xed", "  A  B "]:
        assert lt._norm(text) == docs.norm(text)


@pytest.mark.parametrize("text", ["", TABLE.splitlines()[0], TABLE.replace("family", "type"),
                                  TABLE + TABLE.splitlines()[1], table().strip() + ",extra"])
def test_table_structure(text):
    with pytest.raises(ValueError):
        lt.parse_table(text)


@pytest.mark.parametrize("proof", ["low-voltage", "Low Voltage", "UL 891", "208Y/120V", "1,000 V", "0.6 kV"])
def test_band_proof(proof):
    row, = lt.parse_table(table(BOARD, band_quote=proof))
    assert row.band_cite.quote == proof and not row.band_cite.verified


def test_checker_agrees():
    rows = lt.parse_table(TABLE)
    assert len(rows) == len(RAW) == 18
    assert list(RAW) == [r.row_id for r in rows]
    assert lt.KV_CLASSES == check_table.KV_CLASSES
    cache = {}
    for r in rows:
        assert not r.sha256_ok and not r.cite.verified
        errors = check_table.check_row(RAW[r.row_id], TODAY, cache)
        assert errors == ([] if (HERE / r.cite.doc).exists() else [f"pdf {r.cite.doc} not on this machine"])


def package(family="transformer", volts=13800, kva=3000, dry=0, doc="test"):
    values = {}
    ratings = [("primary_v" if family == "transformer" else "voltage_v", volts, "V")]
    if family == "transformer":
        ratings += [("kva", kva, "kVA"), ("dry_type", dry, "bool")]
    for name, number, unit in ratings:
        if number is None:
            continue
        quote = f"Equipment rating is {number} {unit}."
        if unit == "bool":
            quote = "Transformer construction: dry-type." if dry else "Transformer construction: liquid-immersed."
        values[name] = PackageValue(value=number, unit=unit, cite=Cite(doc=doc, page=1, quote=quote, verified=True))
    return PackageRecord(package="unit", type=family, doc=doc, values=values)


def verified(key=PAD, **changes):
    row, = lt.parse_table(table(key, **changes))
    row.sha256_ok = row.cite.verified = True
    if row.band_cite:
        row.band_cite.verified = True
    return row


@pytest.mark.parametrize("edge", lt.KV_CLASSES)
@pytest.mark.parametrize("delta", [-0.1, 0, 0.1])
def test_ladder(edge, delta):
    kv = edge + delta
    expected = next((v for v in (1, 5, 15, 27, 38) if v >= kv), None)
    assert lt.kv_class(kv) == expected
    rows = [verified(key) for key in RAW if RAW[key]["family"] == "switchgear"]
    result = lt.estimate(package("switchgear", kv*1000), rows, TODAY)
    assert [s.row_id for s in result.sources] == [
        r.row_id for r in rows if expected and r.kv_min <= expected <= r.kv_max]


@pytest.mark.parametrize("edge", [0, 9, 25, 30, 150, 225, 300, 2000, 5000, 25000, 50000, 100000])
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_kva_edges(edge, delta):
    kva = edge + delta
    rows = [verified(k) for k in RAW if k.startswith("tr-")]
    result = lt.estimate(package(volts=480, kva=kva, dry=1), rows, TODAY, supply="custom")
    assert [s.row_id for s in result.sources] == [r.row_id for r in rows if 0 < kva and r.kva_min <= kva <= r.kva_max]


@pytest.mark.parametrize("given", ["stock", "custom", "unknown"])
@pytest.mark.parametrize("supply", ["stock", "custom", "any"])
@pytest.mark.parametrize("dry", [0, 1, None])
@pytest.mark.parametrize("construction", ["liquid", "dry", "any"])
def test_supply_construction(given, supply, dry, construction):
    row = verified(supply=supply, construction=construction)
    est = lt.estimate(package(dry=dry), [row], TODAY, supply=given)
    matches = supply in ("any", given) and construction in ("any", {0: "liquid", 1: "dry"}.get(dry))
    assert (est.basis == "estimate") == matches


@pytest.mark.parametrize("age", [-1, 0, 365, 366])
def test_age(age):
    row = verified()
    result = lt.estimate(package(), [row], row.source_date + timedelta(days=age))
    assert (result.basis == "estimate") == (0 <= age <= 365)
    assert result.drivers if result.sources else result.needs


def test_evidence_and_missing_drivers():
    row = verified()
    for p in [package(kva=None), package(volts=39000), package(volts=0), package(kva=0), package("panelboard")]:
        assert lt.estimate(p, [row], TODAY).basis == "unknown"
    wildcard = verified("tr-se-exn")
    p = package(volts=480, kva=None)
    assert lt.estimate(p, [wildcard], TODAY, supply="custom").basis == "estimate"
    assert lt.estimate(p, [row, wildcard], TODAY, supply="custom").basis == "unknown"
    assert lt.estimate(package(volts=None), [row], TODAY).basis == "estimate"
    for obj, field in [(row, "sha256_ok"), (row.cite, "verified"), (wildcard.band_cite, "verified")]:
        setattr(obj, field, False)
        assert lt.estimate(package(volts=480), [wildcard if obj is wildcard.band_cite else row],
                           TODAY, supply="custom").basis == "unknown"
        setattr(obj, field, True)
    assert "UL 891" in str(lt.estimate(package("switchboard", 480), [verified(BOARD, band_quote="UL 891")],
                                        TODAY).drivers)


def test_board_drivers_once():
    boards = [verified(k, band_quote="UL 891") for k in RAW if RAW[k]["family"] == "switchboard"]
    assert len(boards) == 2
    drivers = lt.estimate(package("switchboard", 480), boards, TODAY).drivers
    assert len(drivers) == len(set(drivers))
    assert sum("UL 891" in d for d in drivers) == sum("low-voltage evidence" in d for d in drivers) == 1


def test_graybar_clock_is_approval():
    """'from the release of the order': release counts as approval (schema.LeadTime), the safer reading."""
    assert RAW["sg-u46-graybar"]["clock"] == "approval"


@pytest.mark.parametrize("age", [-1, 366])
def test_stale_match_is_named(age):
    fresh, old = verified(), verified(row_id="tr-old", range_max_weeks="65")
    old.source_date = TODAY - timedelta(days=age)
    old.weeks_max = 99
    est = lt.estimate(package(), [fresh, old], TODAY)
    assert est.basis == "estimate" and est.weeks_max == 65 and [s.row_id for s in est.sources] == [PAD]
    assert est.needs == ["tr-old: future-dated or more than 365 days old; not counted"]
    assert lt.estimate(package(), [fresh], TODAY).needs == []


@pytest.fixture
def installed(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path))
    monkeypatch.setattr(docs, "DATA", tmp_path)
    path = tmp_path / "unit.json"
    path.write_text(json.dumps([("Equipment rating is 13800 V. Equipment rating is 3000 kVA. "
                                 "Transformer construction: liquid-immersed. Supply in 10 to 12 weeks.")]))
    return package(doc=str(path))


def test_no_sources_and_supplier(installed):
    p = installed
    run = service.estimate_lead_time(p, required_on_site=SITE)
    est, = run.estimates
    assert est.basis == "unknown" and "source not on this machine" in est.needs
    assert not run.date_items and est.confidence == CONFIDENCE["screen_indeterminate"]
    cite = Cite(doc=p.doc, page=1, quote="Supply in 10 to 12 weeks.")
    lead = LeadTime(cite=cite, weeks_min=10, weeks_max=12, basis="approval")
    run = service.estimate_lead_time(p, lead, required_on_site=SITE, review_days=21)
    est, = run.estimates
    assert est.basis == "firm" and est.confidence == CONFIDENCE["code_calc"] and not est.sources
    assert est.needs == []  # no table notes on a firm quote
    item, = run.date_items
    assert item.cite.verified and item.lead_time_basis == "approval" and not cite.verified
    assert lt.to_date_item(est, SITE, 21, cite).review_cite == cite
    lead.weeks_max = 10
    assert service.estimate_lead_time(p, lead).estimates[0].basis == "unknown"
    assert "RecoveryOffer" not in inspect.getsource(lt)


@pytest.mark.parametrize("family,volts,kva,expected,clock", [
    ("transformer", 13800, 3000, (40, 65), "order"),
    ("transformer", 13800, 5000, (40, 95), "order"),
    ("switchboard", 480, 0, (12, 18), "unknown"),
    ("switchgear", 13800, 0, (52, 80), "order"),
    ("switchgear", 480, 0, (None, None), "unknown"),
])
def test_demo(tmp_path, monkeypatch, family, volts, kva, expected, clock):
    if any(not (HERE / row["pdf"]).exists() for row in RAW.values()):
        pytest.skip("lead-time source PDFs not on this machine")
    monkeypatch.setattr(docs, "DATA", tmp_path)  # page caches stay out of the checkout
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    path = tmp_path / "ratings.json"
    p = package(family, volts, kva, doc=str(path))
    path.write_text(json.dumps(["Supplier equipment data for the main distribution system. " +
                                " ".join(v.cite.quote for v in p.values.values())]))
    run = service.estimate_lead_time(p, required_on_site=SITE, review_days=21, today=date(2026, 12, 1))
    assert not run.error
    est, = run.estimates
    print(family, volts, kva, est.basis, est.weeks_min, est.weeks_max, est.clock, [s.row_id for s in est.sources])
    assert (est.weeks_min, est.weeks_max) == expected and est.clock == clock
    if expected[0] is None:
        assert est.basis == "unknown" and est.needs and not run.date_items
        return
    assert est.basis == "estimate" and est.confidence == CONFIDENCE["code_calc_uncited"]
    assert all(s.cite.verified and s.sha256_ok and Path(s.cite.doc) == HERE / s.pdf for s in est.sources)
    assert any("class ladder" in d for d in est.drivers)
    item, = run.date_items
    assert item.package == item.item == p.package and item.cite is None and item.review_days == 21
    if kva == 3000:
        assert [s.row_id for s in est.sources] == [PAD]
        assert sum("not stated by the source" in d for d in est.drivers) == 3
        result, = service.date_consequence([item], date(2026, 12, 1)).results
        assert (result.order_by_earliest, result.order_by_latest) == (date(2026, 6, 1), date(2026, 11, 23))
        assert (result.spare_days_min, result.spare_days_max, result.state) == (-183, -8, "past_order_by")
    if family == "switchboard":
        assert [s.clock for s in est.sources] == ["unknown", "approval"]


def offer_for(cite):
    return RecoveryOffer(item="unit", party="supplier", kind="expedite", lead_time_weeks_min=10,
                         lead_time_weeks_max=12, lead_time_cite=cite)


def supplier(cite):
    return LeadTime(weeks_min=10, weeks_max=12, cite=cite, basis="order")


@pytest.mark.parametrize("bad", ["missing", "invalid", "oversize", "unreadable", "large_pdf", "not_regular"])
def test_broken_index(installed, tmp_path, monkeypatch, bad):
    folder = tmp_path / "leadtime"
    folder.mkdir()
    path = folder / "table.csv"
    if bad != "missing":
        path.write_text({"invalid": "bad", "oversize": " " * 1_000_001}.get(bad, TABLE), encoding="utf-8")
    if bad == "unreadable":
        (folder / "extra.PDF").touch()

        def denied(path):
            raise PermissionError
        monkeypatch.setattr(docs, "sha256", denied)
    if bad == "large_pdf":
        from interlock import api
        monkeypatch.setattr(api, "MAX_UPLOAD", 1)
        (folder / "large.pdf").write_bytes(b"ab")
    if bad == "not_regular":
        (folder / "directory.pdf").mkdir()
    cite = Cite(doc=installed.doc, page=1, quote="Supply in 10 to 12 weeks.", verified=True)
    offer = offer_for(cite)
    result, = service.estimate_lead_time(installed, supplier(cite)).estimates
    reason = "lead-time sources could not be indexed"
    assert result.basis == "unknown" and reason in result.needs
    assert not service._check_offer(offer).lead_time_cite.verified
    item = lt.to_date_item(lt.estimate(installed, [verified()], TODAY), TODAY)
    plan = service.date_consequence([item], TODAY, [offer]).recovery
    assert reason in plan.open_items and "lead time quote not verified" in str(plan.lines)


@pytest.fixture
def published(tmp_path, installed):
    import pymupdf

    folder = tmp_path / "leadtime"
    folder.mkdir()
    path = folder / "source.pdf"
    quote = "Transformer 0-5 MVA delivery in 10 to 12 weeks."
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((30, 60), "Publication of equipment lead times. " + quote)
        pdf.new_page().insert_text((30, 60), "Equipment system voltage classes covered are 5 kV to 15 kV.")
        pdf.save(path)
    data = {"pdf": path.name, "page": "1", "sha256": docs.sha256(path), "quote": quote, "range_min_weeks": "10",
                "range_max_weeks": "12", "kv_min": "5", "kv_max": "15", "band_quote": "5 kV to 15 kV", "band_page": "2",
                "construction": "liquid"}
    (folder / "table.csv").write_text(table(**data), encoding="utf-8")
    return path, data


@pytest.mark.parametrize("kind", ["original", "copy", "digest_only", "unlisted", "bare", "trailing_byte", "resaved"])
def test_table_never_firm(installed, published, tmp_path, kind):
    import pymupdf

    from interlock.inputs import number_cite

    path, data = published
    doc = str(path)
    if kind != "original":
        copy = tmp_path / "raw" / "renamed.pdf"
        copy.parent.mkdir()
        copy.write_bytes(path.read_bytes() + (b"\n" if kind == "trailing_byte" else b""))
        if kind == "resaved":
            with pymupdf.open(path) as pdf:
                pdf.save(copy, garbage=4, deflate=True)
        doc = "renamed" if kind == "bare" else str(copy)
        if kind in ("trailing_byte", "resaved"):
            assert docs.sha256(copy) != docs.sha256(path)  # a new digest: only the quote text gives it away
    if kind == "digest_only":
        path.unlink()
    if kind == "unlisted":
        (path.parent / "table.csv").write_text(table(), encoding="utf-8")
    cite = Cite(doc=doc, page=1, quote=data["quote"])
    assert number_cite(cite, [10, 12]).verified
    est, = service.estimate_lead_time(installed, supplier(cite), today=TODAY).estimates
    assert est.basis == ("unknown" if kind in ("digest_only", "unlisted") else "estimate")
    assert any("published" in n for n in est.needs)
    assert not service._check_offer(offer_for(cite)).lead_time_cite.verified


@pytest.mark.parametrize("change", ["hash", "page", "band_page", "band_quote", "quote", "missing"])
def test_recheck_source(installed, published, change):
    path, data = published
    if change == "missing":
        path.unlink()
    else:
        data.update({"hash": {"sha256": "0"*64}, "page": {"page": "2"}, "band_page": {"band_page": "1"},
                     "band_quote": {"band_quote": "unprinted 5 kV to 15 kV"},
                     "quote": {"quote": "unprinted " + data["quote"]}}[change])
        (path.parent / "table.csv").write_text(table(**data), encoding="utf-8")
    est, = service.estimate_lead_time(installed, today=TODAY).estimates
    assert est.basis == "unknown" and est.needs
    if change == "missing":
        assert "source not on this machine" in est.needs


@pytest.mark.parametrize("name", ["kva", "primary_v", "dry_type"])
def test_canonical_units(installed, published, name):
    installed.values[name].unit = "kV"
    est, = service.estimate_lead_time(installed, today=TODAY).estimates
    assert est.basis == "unknown" and name in str(est.needs)


def test_supplier_wins(installed, published):
    cite = Cite(doc=installed.doc, page=1, quote="Supply in 10 to 12 weeks.")
    assert service._check_offer(offer_for(cite)).lead_time_cite.verified
    est, = service.estimate_lead_time(installed, supplier(cite), today=TODAY).estimates
    assert est.basis == "firm" and not est.sources and est.quote.cite.verified
    assert est.clock == "order" and (est.weeks_min, est.weeks_max) == (10, 12)


# ---- R8: a page of a published table PDF is a published estimate, whoever cites it.
GRAYBAR_PAGE = ("** QUOTE NOTES **\n-- Field services switchboard startup.\n** LEAD TIMES **\n"
                "-- Switchboard is an 18-week lead time from the release of the order.\nGEAR\nQty")
TERRAPIN_PAGE = ("EQUIPMENT\nRANGE\nPad-mount loop switches\nSWITCHGEAR\n32\u201350 wk\n"
                 "Pad-mount transformer 0\u2013\n5 MVA\nTRANSFORMERS\n40\u201365 wk\nStart Procurement Planning")
REVIEWER = [  # quote, weeks, retyped page; none contains a whole row quote, so only the page test catches it
    ("-- Switchboard is an 18-week lead time from the release", (18, 18), GRAYBAR_PAGE),
    ("LEAD TIMES ** -- Switchboard is an 18-week lead time", (18, 18), GRAYBAR_PAGE),
    ("Pad-mount loop switches SWITCHGEAR 32\u201350 wk", (32, 50), TERRAPIN_PAGE),  # other text, table page
]


@pytest.fixture
def committed(installed, tmp_path):
    """The committed table installed without its PDFs: the index is usable and holds the row quotes."""
    (tmp_path / "leadtime").mkdir()
    (tmp_path / "leadtime" / "table.csv").write_text(TABLE, encoding="utf-8")
    return installed


def retyped(tmp_path, page):
    path = tmp_path / "retyped.json"
    path.write_text(json.dumps([page]), encoding="utf-8")
    return str(path)


def published_checks(p, cite, weeks):
    from interlock.inputs import number_cite

    assert number_cite(cite, list(weeks)).verified  # it verifies: only R8 stops it
    q = docs.norm(cite.quote)
    whole_row = any((t := docs.norm(r["quote"])) in q or q in t for r in RAW.values())
    assert whole_row == (cite.quote == RAW[PAD]["quote"])  # the reviewer quotes slip past the text check
    lead = LeadTime(weeks_min=weeks[0], weeks_max=weeks[1], cite=cite, basis="order")
    est, = service.estimate_lead_time(p, lead, today=TODAY).estimates
    assert est.basis != "firm" and est.quote is None and service._PUBLISHED in est.needs
    offer = RecoveryOffer(item="unit", party="supplier", kind="expedite", lead_time_weeks_min=weeks[0],
                          lead_time_weeks_max=weeks[1], lead_time_cite=cite)
    assert not service._check_offer(offer).lead_time_cite.verified
    item = DateItem(item="unit", required_on_site=SITE, lead_time_weeks_min=weeks[0],
                    lead_time_weeks_max=weeks[1], cite=cite)
    plain = item.model_copy(update={"cite": None})
    result, bare = service.date_consequence([item, plain], TODAY).results
    assert result.confidence == CONFIDENCE["code_calc_uncited"] != CONFIDENCE["code_calc"]
    assert (result.order_by_earliest, result.order_by_latest) == (bare.order_by_earliest, bare.order_by_latest)
    page = f"({Path(cite.doc).name} p. {cite.page})"
    assert result.drivers[-1] == f"lead time is a published estimate {page}, not a supplier quote"
    return result


@pytest.mark.parametrize("quote,weeks,page", REVIEWER)
def test_table_page_retyped(committed, tmp_path, quote, weeks, page):
    published_checks(committed, Cite(doc=retyped(tmp_path, page), page=1, quote=quote), weeks)


def test_date_item_on_terrapin_pad_mount_retyped(committed, tmp_path):
    cite = Cite(doc=retyped(tmp_path, TERRAPIN_PAGE), page=1, quote=RAW[PAD]["quote"])
    published_checks(committed, cite, (40, 65))


def test_supplier_date_item_keeps_code_calc(committed, installed):
    cite = Cite(doc=installed.doc, page=1, quote="Supply in 10 to 12 weeks.")
    item = DateItem(item="unit", required_on_site=SITE, lead_time_weeks_min=10, lead_time_weeks_max=12, cite=cite)
    result, = service.date_consequence([item], TODAY).results
    assert result.confidence == CONFIDENCE["code_calc"] and "published" not in str(result.drivers)


def test_date_item_without_lead_time_folder_is_unchanged(installed, tmp_path):
    cite = Cite(doc=retyped(tmp_path, TERRAPIN_PAGE), page=1, quote=RAW[PAD]["quote"])
    item = DateItem(item="unit", required_on_site=SITE, lead_time_weeks_min=40, lead_time_weeks_max=65, cite=cite)
    result, = service.date_consequence([item], TODAY).results
    assert result.confidence == CONFIDENCE["code_calc"]


def test_date_item_fails_closed_on_a_broken_index(installed, tmp_path):
    (tmp_path / "leadtime").mkdir()
    (tmp_path / "leadtime" / "table.csv").write_text("bad", encoding="utf-8")
    cite = Cite(doc=installed.doc, page=1, quote="Supply in 10 to 12 weeks.")
    item = DateItem(item="unit", required_on_site=SITE, lead_time_weeks_min=10, lead_time_weeks_max=12, cite=cite)
    result, = service.date_consequence([item], TODAY).results
    assert result.confidence == CONFIDENCE["code_calc_uncited"]
    assert result.drivers[-1] == "lead-time sources could not be indexed"


@pytest.mark.parametrize("quote,weeks,page", REVIEWER + [(RAW[PAD]["quote"], (40, 65), TERRAPIN_PAGE)])
@pytest.mark.parametrize("copy", ["original", "resaved"])
def test_table_page_real_pdf(tmp_path, monkeypatch, quote, weeks, page, copy):
    """The real PDFs, as installed in data/leadtime: the original by its folder and digest (R8 (a)),
    a re-saved copy elsewhere by the row quotes on its page (R8 (b))."""
    import pymupdf

    name = "u46_fox_meadow_switchboard_proposal.pdf" if page is GRAYBAR_PAGE else "terrapin_lead_times_2026.pdf"
    if not (HERE / name).exists():
        pytest.skip("lead-time source PDFs not on this machine")
    monkeypatch.setattr(docs, "DATA", tmp_path)  # the fresh renamed.pdf must not be cached under data/text
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    doc = HERE / name
    if copy == "resaved":
        with pymupdf.open(doc) as pdf:
            pdf.save(tmp_path / "renamed.pdf", garbage=4, deflate=True)
        assert docs.sha256(tmp_path / "renamed.pdf") != docs.sha256(doc)
        doc = tmp_path / "renamed.pdf"
    path = tmp_path / "ratings.json"
    p = package(doc=str(path))
    path.write_text(json.dumps([" ".join(v.cite.quote for v in p.values.values())]))
    result = published_checks(p, Cite(doc=str(doc), page=3, quote=quote), weeks)
    assert result.drivers[-1].endswith(f"({doc.name} p. 3), not a supplier quote")


# ---- R8 page fingerprints and published quotes: copies of table pages that hold no table row.
TERRAPIN = "terrapin_lead_times_2026.pdf"
NON_ROW_PAGE = 14  # Terrapin p14 "52 to 80 weeks": a summary figure, not a table row
SHORT = "52 to 80 weeks"  # under 20 characters, so only the page fingerprint can catch it


@pytest.fixture
def real_sources(tmp_path, monkeypatch):
    """The real data/leadtime index (every PDF), with every page cache kept under tmp_path."""
    if any(not (HERE / row["pdf"]).exists() for row in RAW.values()):
        pytest.skip("lead-time source PDFs not on this machine")
    monkeypatch.setattr(docs, "DATA", tmp_path)
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
    path = tmp_path / "ratings.json"
    p = package(doc=str(path))
    path.write_text(json.dumps([" ".join(v.cite.quote for v in p.values.values())]))
    return p


def test_index_fingerprints_every_page(real_sources):
    index = service._lead_index()
    pdfs = list(HERE.glob("*.pdf"))
    assert index.usable and len(index.files) == len(pdfs)
    every = [docs.norm(t) for pdf in pdfs for t in docs.load(pdf)]
    assert index.texts == [t for t in index.texts if t] and sorted(index.texts) == sorted(t for t in every if t)
    assert index.pages == {service._page_print(t) for t in every if t}


@pytest.mark.parametrize("copy", ["resaved", "padded", "retyped"])
def test_non_row_page_copy(real_sources, tmp_path, copy):
    import pymupdf

    source = HERE / TERRAPIN
    text = docs.load(source)[NON_ROW_PAGE - 1]
    assert not any(docs.on_page(r["quote"], text) for r in RAW.values())  # no row: (b) alone misses it
    assert docs.on_page(SHORT, text) and len(docs.norm(SHORT)) < 20
    page = NON_ROW_PAGE
    if copy == "resaved":
        doc = tmp_path / "copy.pdf"
        with pymupdf.open(source) as pdf:
            pdf.save(doc, garbage=4, deflate=True)
    elif copy == "padded":
        doc = tmp_path / "copy.pdf"
        doc.write_bytes(source.read_bytes() + b"\n%" + b"x" * 4096 + b"\n")
    else:
        doc = tmp_path / "copy.json"
        doc.write_text(json.dumps([text.replace("\n", " \n  ")]), encoding="utf-8")
        page = 1
    if copy != "retyped":
        assert docs.sha256(doc) not in service._lead_index().digests  # a new digest: (a) misses it too
    published_checks(real_sources, Cite(doc=str(doc), page=page, quote=SHORT), (52, 80))


@pytest.mark.parametrize("quote,caught", [
    ("switchgear lead times in 2026 run 52 to 80 weeks", True),  # printed on Terrapin p14, 20+ characters
    (SHORT, False),  # a short figure alone is not matched across pages
])
def test_published_quote_on_another_page(real_sources, tmp_path, quote, caught):
    doc = tmp_path / "supplier.json"
    doc.write_text(json.dumps([f"Supplier quotation. Medium-voltage {quote} from order, per our plant."]))
    cite = Cite(doc=str(doc), page=1, quote=quote)
    if caught:
        published_checks(real_sources, cite, (52, 80))
        return
    lead = LeadTime(weeks_min=52, weeks_max=80, cite=cite, basis="order")
    assert service.estimate_lead_time(real_sources, lead, today=TODAY).estimates[0].basis == "firm"


def test_genuine_supplier_pdf_stays_firm(real_sources, tmp_path):
    import pymupdf

    doc = tmp_path / "supplier_quote.pdf"
    quote = "Delivery is 10 to 12 weeks after receipt of order."
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((30, 60), "Quotation 4471 for one 3000 kVA pad-mount transformer.\n" + quote)
        pdf.save(doc)
    assert service._lead_index().pages  # the real index, fingerprints and all
    cite = Cite(doc=str(doc), page=1, quote=quote)
    est, = service.estimate_lead_time(real_sources, supplier(cite), today=TODAY).estimates
    assert est.basis == "firm" and est.confidence == CONFIDENCE["code_calc"] == 0.95 and est.needs == []
    assert service._check_offer(offer_for(cite)).lead_time_cite.verified
    item = DateItem(item="unit", required_on_site=SITE, lead_time_weeks_min=10, lead_time_weeks_max=12, cite=cite)
    result, = service.date_consequence([item], TODAY).results
    assert result.confidence == CONFIDENCE["code_calc"] == 0.95 and "published" not in str(result.drivers)


def test_no_lead_time_folder_skips_r8(installed, tmp_path, monkeypatch):
    """§2.5 folder absent: no effect, even for a cite R8 would fail as too large to check."""
    import pymupdf

    from interlock import api

    doc = tmp_path / "supplier.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((30, 60), "Supplier quotation for one pad-mount transformer.\nSupply in 10 to 12 weeks.")
        pdf.save(doc)
    monkeypatch.setattr(api, "MAX_UPLOAD", 1)
    index = service._lead_index()
    assert index.usable and not index.active
    cite = Cite(doc=str(doc), page=1, quote="Supply in 10 to 12 weeks.")
    item = DateItem(item="unit", required_on_site=SITE, lead_time_weeks_min=10, lead_time_weeks_max=12, cite=cite)
    plain = item.model_copy(update={"cite": None})
    run = service.date_consequence([item, plain], TODAY, [offer_for(cite)])
    result, bare = run.results
    assert result.confidence == CONFIDENCE["code_calc"] and len(result.drivers) == len(bare.drivers)
    assert "not verified" not in str(run.recovery.lines) and not run.recovery.open_items.count(service._INDEX_ERROR)
    assert service._check_offer(offer_for(cite)).lead_time_cite.verified
