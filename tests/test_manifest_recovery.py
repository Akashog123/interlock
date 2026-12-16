"""Manifest recovery with deterministic readings and real page verification."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from interlock import manifest, recovery, service
from interlock.paths import InputError
from interlock.schema import (
    Cite,
    Coverage,
    Evidence,
    ExtractResult,
    Finding,
    InterfaceInput,
    InterfaceResult,
    InterfaceRun,
    PackageRecord,
    PackageValue,
    Requirement,
    RunInfo,
    SubmittalResult,
)

CASES = json.loads((Path(__file__).parent / "fixtures/recovery/cases.json").read_text(encoding="utf-8"))
KEY = "fault_duty:T1->MSB1"
RATING = "Capacity rating 500 kVA"


def page(folder, name, text):
    path = folder / f"ours_{name}.json"
    path.write_text(json.dumps([text + f" Synthetic equipment document {name} for testing only."]), encoding="utf-8")
    return path.name


def make_config(folder, case):
    config = {"spec": {"doc": page(folder, "spec", RATING)}, "as_of": "2026-12-08",
              "dates": [], "offers": [], "packages": [], "links": []}
    for row in case.get("items", [{"item": "T1"}]):
        low, high = row.get("min", 20), row.get("max", 30)
        quote = f"Lead time {low} to {high} weeks"
        config["dates"].append({"item": row["item"], "required_on_site": "2027-06-01",
                                    "lead_time_weeks_min": low, "lead_time_weeks_max": high,
                                    "lead_time_doc": page(folder, row["item"], quote),
                                    "lead_time_page": 1, "lead_time_quote": quote})
    for n, spec in enumerate(case["offers"], 1):
        low, high = spec.get("min", 18), spec.get("max", 22)
        lead = f"Lead time {low} to {high} weeks" if spec.get("lead_cited", True) else "Lead time pending"
        offer = {"item": spec.get("item", "T1"), "kind": spec.get("kind", "expedite"),
                     "party": spec.get("party", "supplier"), "lead_time_weeks_min": low, "lead_time_weeks_max": high,
                     "lead_time_page": 1, "lead_time_quote": lead}
        if "premium" in spec:
            offer.update(premium=spec["premium"], currency=spec.get("currency", "USD"))
            if spec.get("basis", "firm") == "firm":
                offer.update(premium_page=1, premium_quote=f"Premium {offer['currency']} {offer['premium']}")
            elif spec["basis"] == "estimate":
                offer.update(approved_by="J. Rivera", approved_on="2026-12-07")
        if "valid_until" in spec:
            valid = spec["valid_until"]
            offer.update(valid_until=valid, valid_page=1,
                         valid_quote=f"Valid until {valid}" if spec.get("valid_cited", True) else "Validity pending")
        if offer["kind"] == "substitute":
            offer.update(substitute_doc=page(folder, f"sub{n}", RATING),
                         substitute_findings=spec.get("findings", []), substitute_screens=spec.get("screens", []))
        # One quote per line, as an offer letter prints them: a premium is firm only as a whole line.
        offer["doc"] = page(folder, f"offer{n}", ".\n".join(v for k, v in offer.items() if k.endswith("_quote")) + ".\n")
        config["offers"].append(offer)
    if any(o["kind"] == "substitute" for o in config["offers"]):
        for name in ("T1", "T2", "MSB1"):
            kind = "switchboard" if name == "MSB1" else "transformer"
            config["packages"].append({"name": name, "type": kind, "spec_section": "Equipment",
                                           "submittal": page(folder, f"current_{name}", RATING)})
        config["links"] = [{"from": name, "to": "MSB1"} for name in ("T1", "T2")]
    return config


def run(folder, monkeypatch, config, case, *, allowed: Path | None = None):
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(allowed or folder))
    monkeypatch.setenv("INTERLOCK_DATA", str(allowed or folder))
    spec = config["spec"]["doc"]
    reqs = [Requirement(id=rid, doc=spec, page=1, package="Equipment", quote=RATING,
                        parameter="capacity", kind="numeric", operator="=", value="500", unit="kVA")
            for rid in case.get("requirements", ["R014"])]
    monkeypatch.setattr(service, "extract", lambda *args: ExtractResult(
        doc=spec, first_page=1, last_page=1, requirements=reqs,
        coverage=Coverage(units=1, accounted=1),
        run=RunInfo(tool="extract")))

    ratings = {}
    if case.get("real_parallel"):
        # Each 2500 kVA replacement passes with a 100 kVA incumbent.
        # Together they exceed the board's screening margin even at three phase.
        for name in ("current_T1", "current_T2", "current_MSB1", "sub1", "sub2"):
            values = {"sccr_ka": (125, "kA"), "main_breaker_a": (150, "A"),
                      "voltage_v": (480, "V")} if name.endswith("MSB1") else {
                "kva": (2500 if name.startswith("sub") else 100, "kVA"),
                "secondary_v": (480, "V"), "impedance_min_pct": (5, "%")}
            values.update(phases=(3, "count"), hz=(60, "Hz"))
            quotes = {k: f"{k} rating {v} {u}" for k, (v, u) in values.items()}
            doc = page(folder, name, ". ".join(quotes.values()))
            ratings[doc] = {k: PackageValue(value=v, unit=u, cite=Cite(doc=doc, page=1, quote=quotes[k]))
                            for k, (v, u) in values.items()}

    def check(requirements, doc, package, kind):
        assert requirements == reqs
        rows = case.get("findings", {}) if "ours_sub" in doc else {r.id: ("complies", 0.95) for r in reqs}
        quote = ratings[doc]["kva"].cite.quote if ratings and "ours_sub" in doc else case.get("finding_quote", RATING)
        findings = [Finding(requirement_id=rid, doc=doc, verdict=verdict, confidence=confidence,
                            decided_by="code", reason="checked", evidence=Evidence(doc=doc, page=1, quote=quote))
                    for rid, (verdict, confidence) in rows.items()]
        record = PackageRecord(package=package, type=kind, doc=doc, values=ratings.get(doc, {}))
        failure = case.get("failure") if "ours_sub" in doc else None
        return SubmittalResult(doc=doc, package=None if failure == "missing" else record,
                               error="failed" if failure == "check" else None,
                               findings=findings, run=RunInfo(tool="check_submittal"))

    def screen(records, links, **settings):
        assert [p.package for p in records] == [p["name"] for p in config["packages"]]
        subs = tuple(p.doc for p in records if "ours_sub" in p.doc)
        states = case.get("states", {})
        state = states.get(subs, case.get("screens", {}).get(KEY, "PASS")) if subs else "PASS"
        inputs = [InterfaceInput(package=p.package, name="capacity", value=500, unit="kVA",
                                 cite=Cite(doc=p.doc, page=1, quote=RATING)) for p in records[:2]]
        results = [InterfaceResult(rule="fault_duty", from_package=records[0].package, to_package="MSB1",
                                   inputs=inputs, state=state, confidence=0.95)] if records else []
        if len(subs) == 2 and case.get("joint_only"):
            results.append(results[0].model_copy(update={"rule": "voltage_match", "state": "INVESTIGATE"}))
        error = "failed" if subs and case.get("failure") == "interfaces" else None
        return InterfaceRun(results=results, error=error, run=RunInfo(tool="check_interfaces"))

    monkeypatch.setattr(service, "check_submittal", check)
    if not ratings:
        monkeypatch.setattr(service, "check_interfaces", screen)
    path, out = folder / "manifest.json", folder / "out"
    manifest.write_manifest(path, config)
    summary = service.run_project(path, out)
    assert not summary["error"], summary
    saved = json.loads((out / "dates.json").read_text(encoding="utf-8"))
    assert not saved["error"], saved
    return saved["recovery"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_manifest_recovery_cases(tmp_path, monkeypatch, case):
    # cases.json:58 "substitute with nothing checked" and :61 "substitute names a finding that was not
    # supplied" name no incumbent findings. With no requirements the submittal is skipped, and that
    # unfinished check is an open finding on the paid pick. Give the incumbent those ids as complying;
    # the substitute still does not satisfy them, which is what the case is about.
    requirements = list(case.get("findings", {}))
    if not requirements:
        requirements = [rid for offer in case["offers"] for rid in offer.get("findings", [])]
    if not requirements and any(offer.get("kind") == "substitute" for offer in case["offers"]):
        requirements = ["R0"]
    case = {**case, "requirements": requirements}
    config = make_config(tmp_path, case)
    if config["offers"][0]["item"] == "X9":
        # The planner ignores unknown items. A manifest must declare even this unused item.
        monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(tmp_path))
        path = tmp_path / "unmatched.json"
        manifest.write_manifest(path, config)
        assert "X9" in service.run_project(path, tmp_path / "rejected")["error"]
        config["dates"].append({"item": "X9", "required_on_site": "2027-06-01",
                                    "lead_time_weeks_min": 10, "lead_time_weeks_max": 15})
    plan = run(tmp_path, monkeypatch, config, case)
    expected = case["expect"]
    price_only = bool(plan["open_items"]) and all(recovery.WHOLE_PRICE in text for text in plan["open_items"])
    state = "price_check" if price_only and plan["state"] == "needs_human" else plan["state"]
    assert (state, plan["picks"], plan["total_premium"]) == (
        expected["state"], expected["picks"], expected["total"]), plan
    if case["name"] == "substitute with nothing checked":
        assert any("not eligible" in line and "R0 was not checked" in line for line in plan["lines"]), plan["lines"]
    if case["name"] == "substitute names a finding that was not supplied":
        assert any("not eligible" in line and "R9 was not checked" in line for line in plan["lines"]), plan["lines"]


def test_clearance_does_not_hide_a_failing_substitute_screen(tmp_path, monkeypatch):
    """Held by an Engineer clearance line and a buyer estimate, the substitute screen stays visible."""
    case = {"items": [{"item": "T1"}, {"item": "G1"}],
            "offers": [{"item": "G1", "premium": 10000, "basis": "estimate"},
                       {"kind": "substitute", "premium": 5000, "findings": ["R7"], "screens": [KEY]}],
            "findings": {"R7": ("complies", 0.95)}, "screens": {KEY: "INVESTIGATE"},
            "requirements": ["R7"]}
    config = make_config(tmp_path, case)
    # G1 is declared and never checked, so the paid expedite carries the Engineer line.
    config["packages"].append({"name": "G1", "type": "generator", "spec_section": "Generator",
                                "submittal": page(tmp_path, "current_G1", RATING)})
    plan = run(tmp_path, monkeypatch, config, case)
    assert any(text.startswith("Engineer: clear ") and " on G1 before paying for the expedite" in text
               for text in plan["open_items"]), plan["open_items"]
    assert any("buyer estimate" in text for text in plan["open_items"]), plan["open_items"]
    assert any(f"{KEY} is INVESTIGATE" in text for text in plan["open_items"]), plan["open_items"]


@pytest.mark.parametrize("verdict", ["deviates", "missing", "complies"])
def test_names_nothing_with_links(tmp_path, monkeypatch, verdict):
    case = {"offers": [{"kind": "substitute", "premium": 1000}, {"premium": 10000}],
            "findings": {"R014": (verdict, 0.95)}}
    plan = run(tmp_path, monkeypatch, make_config(tmp_path, case), case)
    if verdict == "complies":
        assert plan["picks"] == ["T1: substitute offer 1"] and plan["state"] == "needs_human"
    else:
        assert plan["picks"] == ["T1: expedite offer 2"]
        assert plan["state"] == "needs_human" and [recovery.WHOLE_PRICE in t for t in plan["open_items"]] == [True]
        assert any(f"R014 is {verdict}" in line for line in plan["lines"])


def test_named_finding_does_not_hide_missing_requirement(tmp_path, monkeypatch):
    case = {"offers": [{"kind": "substitute", "findings": ["R7"], "premium": 1000}],
            "requirements": ["R7", "R014"], "findings": {"R7": ("complies", 0.95)}}
    plan = run(tmp_path, monkeypatch, make_config(tmp_path, case), case)
    assert not plan["picks"] and "R014 was not checked" in plan["lines"][0]


def test_no_requirements_cannot_pass_on_screens(tmp_path, monkeypatch):
    case = {"offers": [{"kind": "substitute", "premium": 1000, "screens": [KEY]}], "requirements": []}
    plan = run(tmp_path, monkeypatch, make_config(tmp_path, case), case)
    assert not plan["picks"] and "no compliance findings or interface screens given" in plan["lines"][0]


def test_incumbent_cannot_supply_missing_finding(tmp_path, monkeypatch):
    config = make_config(tmp_path, {"offers": [{"kind": "substitute", "findings": ["R014"], "premium": 1000}]})
    config["dates"][0].update(item="order", package="T1")
    config["offers"][0]["item"] = "order"
    plan = run(tmp_path, monkeypatch, config, {})
    assert not plan["picks"] and "R014 was not checked" in plan["lines"][0]


@pytest.mark.parametrize("parallel", [False, True])
def test_isolated_ordered_substitutes_and_joint_screen(tmp_path, monkeypatch, parallel):
    second = "T2" if parallel else "T1"
    case = {"items": [{"item": "T1"}, {"item": "T2"}] if parallel else [{"item": "T1"}],
            "offers": [{"kind": "substitute", "screens": [KEY], "premium": 10000},
                       {"kind": "substitute", "screens": [KEY], "item": second, "premium": 1000}],
            "findings": {"R014": ("complies", 0.95)},
            "real_parallel": parallel, "states": {("ours_sub2.json",): "INVESTIGATE"}}
    original = service._Project.dates

    def unchanged(project):
        def snapshot():
            return service._json([project.latest, project.checked, project.packages, project.screens])
        before = snapshot()
        original(project)
        assert before == snapshot()

    monkeypatch.setattr(service._Project, "dates", unchanged)
    plan = run(tmp_path, monkeypatch, make_config(tmp_path, case), case)
    for n in (1, 2):
        for suffix in ("check", "interfaces"):
            assert (tmp_path / "out" / f"recovery_sub_{n}_{suffix}.json").exists()
    assert (tmp_path / "out/recovery_joint_interfaces.json").exists() == parallel
    assert plan["state"] == "needs_human"
    if parallel:
        assert not plan["picks"] and plan["total_premium"] is None
        assert plan["open_items"] == [
            f"substitutes for T1 and T2 pass alone but not together: {KEY} is INVESTIGATE; compare them by hand"]
    else:
        assert plan["picks"] == ["T1: substitute offer 1"]
        assert "supplied with the offer, not decided here" in plan["open_items"][0]
        assert any(f"{KEY} is INVESTIGATE" in line for line in plan["lines"])


@pytest.mark.parametrize("change,reason", [
    ({"kind": "substitute"}, "substitute_doc"),
    ({"valid_page": 1}, "valid_quote"),
    ({"lead_time_doc": "other.json"}, "unknown field"),
    ({"item": "T1"}, "not in the schedule"),
    ({"premium": True}, "number"),
])
def test_offer_shape_and_exact_item(tmp_path, change, reason):
    config = make_config(tmp_path, CASES[0])
    config["dates"][0].update(item="order", package="T1")
    config["offers"][0]["item"] = "order"
    config["offers"][0].update(change)
    with pytest.raises(InputError, match=reason):
        manifest.validate_manifest(config)


def test_duplicate_date_items_rejected(tmp_path):
    config = make_config(tmp_path, CASES[0])
    config["dates"] *= 2
    with pytest.raises(InputError, match="duplicate"):
        manifest.validate_manifest(config)


@pytest.mark.parametrize("amount", [500, 900])
def test_damages_and_document_inventory(tmp_path, monkeypatch, amount):
    config = make_config(tmp_path, {"offers": [{"premium": 10000}, {"kind": "substitute"}]})
    quote = "Liquidated damages USD 500 per day"
    # The clause is its own line: a damages quote must be the whole clause on its page.
    config["ld_per_day"] = {"doc": page(tmp_path, "ld", quote + "\n"), "page": 1, "quote": quote,
                            "value": amount, "currency": "USD"}
    config["fx_rates"] = [{"from_ccy": "EUR", "to_ccy": "USD", "rate": 1.08, "rate_date": "2026-12-07",
                           "doc": page(tmp_path, "fx", "EUR/USD 1.08"), "page": 1, "quote": "EUR/USD 1.08"}]
    assert {"ours_ld.json", "ours_fx.json", "ours_offer1.json", "ours_offer2.json", "ours_sub2.json"} <= set(
        manifest.manifest_docs(config))
    plan = run(tmp_path, monkeypatch, config, {})
    assert any("vs liquidated damages" in line for line in plan["lines"]) == (amount == 500)
    if amount != 500:
        assert any(line.startswith("liquidated damages not compared:") for line in plan["lines"])


@pytest.mark.parametrize("finding", [False, True])
def test_forged_substitute_quotes_do_not_count(tmp_path, monkeypatch, finding):
    case = {"offers": [{"kind": "substitute", "premium": 1000,
                        "findings": ["R014"] if finding else [], "screens": [] if finding else [KEY]}],
            "findings": {"R014": ("complies", 0.95)}}
    config = make_config(tmp_path, case)
    page(tmp_path, "sub1", "No capacity stated")
    if not finding:
        case["finding_quote"] = "No capacity stated"
    plan = run(tmp_path, monkeypatch, config, case)
    assert not plan["picks"]
    assert ("without verified evidence" if finding else "INDETERMINATE") in plan["lines"][0]


def test_undeclared_screens_are_excluded(tmp_path, monkeypatch):
    case = {"offers": [{"kind": "substitute", "screens": [KEY], "premium": 1000}],
            "findings": {"R014": ("complies", 0.95)}}
    config = make_config(tmp_path, case)
    config["links"] = config["links"][1:]
    plan = run(tmp_path, monkeypatch, config, case)
    assert not plan["picks"] and "was not screened" in plan["lines"][0]


@pytest.mark.parametrize("failure", ["check", "missing", "interfaces"])
def test_failed_substitute_steps_discard_evidence(tmp_path, monkeypatch, failure):
    case = {"offers": [{"kind": "substitute", "findings": ["R014"], "premium": 1000}],
            "findings": {"R014": ("complies", 0.95)}, "failure": failure}
    plan = run(tmp_path, monkeypatch, make_config(tmp_path, case), case)
    assert not plan["picks"] and "R014 was not checked" in plan["lines"][0]


def test_joint_pass_keeps_the_selected_substitutes(tmp_path, monkeypatch):
    case = {"items": [{"item": "T1"}, {"item": "T2"}],
            "offers": [{"kind": "substitute", "screens": [KEY], "item": name, "premium": 1000}
                       for name in ("T1", "T2")], "findings": {"R014": ("complies", 0.95)}}
    plan = run(tmp_path, monkeypatch, make_config(tmp_path, case), case)
    assert (tmp_path / "out/recovery_joint_interfaces.json").exists()
    assert plan["picks"] == ["T1: substitute offer 1", "T2: substitute offer 2"]
    assert plan["total_premium"] == 2000


def test_substitute_outside_the_manifest_folder_is_ineligible(tmp_path, monkeypatch):
    case = {"offers": [{"kind": "substitute", "premium": 1000}]}
    config = make_config(tmp_path, case)
    config["offers"][0]["substitute_doc"] = str(tmp_path.parent / "outside.json")
    plan = run(tmp_path, monkeypatch, config, case)
    assert not plan["picks"]
    assert any("not eligible, document outside the manifest folder" in line for line in plan["lines"])
    assert not (tmp_path / "out/recovery_sub_1_check.json").exists()


@pytest.mark.parametrize("source", ["incumbent", "copy", "padded", "spec", "old", "new", "spec_old", "spec_new"])
def test_substitute_document_provenance(tmp_path, monkeypatch, source):
    case = {"offers": [{"kind": "substitute", "findings": ["R014"], "premium": 1000}],
            "findings": {"R014": ("complies", 0.95)}}
    config = make_config(tmp_path, case)
    incumbent = config["packages"][0]["submittal"]
    offer = config["offers"][0]
    if source in ("copy", "padded"):
        padding = b" " if source == "padded" else b""
        (tmp_path / offer["substitute_doc"]).write_bytes((tmp_path / incumbent).read_bytes() + padding)
    elif source in ("old", "new", "spec_old", "spec_new"):
        change = {"old": page(tmp_path, "old", RATING), "new": page(tmp_path, "new", RATING)}
        if not source.startswith("spec_"):
            change["package"] = "T1"
        config["changes"] = [change]
        offer["substitute_doc"] = change[source.removeprefix("spec_")]
    else:
        offer["substitute_doc"] = incumbent if source == "incumbent" else config["spec"]["doc"]
    plan = run(tmp_path, monkeypatch, config, case)
    assert not plan["picks"] and "R014 was not checked" in plan["lines"][0]
    summary = json.loads((tmp_path / "out/summary.json").read_text(encoding="utf-8"))
    assert {"step": "recovery_sub_1_check", "tool": "check_submittal",
            "skipped": "substitute document is the incumbent's submittal or the spec"} in summary["steps"]
    assert not (tmp_path / "out/recovery_sub_1_check.json").exists()


@pytest.mark.parametrize("joint", [False, True])
def test_findings_only_substitutes_require_all_screens(tmp_path, monkeypatch, joint):
    names = ["T1", "T2"] if joint else ["T1"]
    case = {"items": [{"item": name} for name in names],
            "offers": [{"kind": "substitute", "item": name, "findings": ["R014"], "premium": 1000}
                       for name in names], "findings": {"R014": ("complies", 0.95)},
            "joint_only": joint, "screens": {KEY: "PASS" if joint else "INVESTIGATE"}}
    plan = run(tmp_path, monkeypatch, make_config(tmp_path, case), case)
    assert not plan["picks"]
    key = "voltage_match:T1->MSB1" if joint else KEY
    assert any(f"{key} is INVESTIGATE" in item for item in plan["open_items"])
    assert (tmp_path / "out/recovery_joint_interfaces.json").exists() == joint


@pytest.mark.parametrize("section,field,value", [
    ("offer", "lead_time_weeks_min", float("nan")), ("offer", "lead_time_weeks_max", float("inf")),
    ("offer", "lead_time_weeks_max", -1), ("offer", "premium", -1), ("offer", "premium", float("-inf")),
    ("offer", "currency", " "), ("ld", "value", 0), ("ld", "value", -1), ("ld", "value", float("inf")),
    ("ld", "currency", " "), ("fx", "rate", float("inf")), ("fx", "from_ccy", " "),
    ("fx", "to_ccy", ""), ("manifest", "base_currency", "  "),
])
def test_invalid_recovery_fields(tmp_path, section, field, value):
    config = make_config(tmp_path, {"offers": [{"premium": 0}]})
    config["ld_per_day"] = {"value": 1, "currency": "USD", "doc": "ld.pdf", "page": 1, "quote": "USD 1"}
    config["fx_rates"] = [{"from_ccy": "EUR", "to_ccy": "USD", "rate": 1, "rate_date": "2026-12-07"}]
    rows = {"offer": config["offers"][0], "ld": config["ld_per_day"], "fx": config["fx_rates"][0],
            "manifest": config}
    rows[section][field] = value
    with pytest.raises(InputError, match=field):
        manifest.validate_manifest(config)


@pytest.mark.parametrize("field", ["substitute_doc", "substitute_findings", "substitute_screens"])
def test_non_substitute_rejects_substitute_fields(tmp_path, field):
    config = make_config(tmp_path, {"offers": [{}]})
    config["offers"][0][field] = "extra.pdf" if field == "substitute_doc" else []
    with pytest.raises(InputError, match=field):
        manifest.validate_manifest(config)
    assert "extra.pdf" not in manifest.manifest_docs(config)


def test_substitute_limit_per_manifest(tmp_path):
    config = make_config(tmp_path, {"offers": [{}] + [{"kind": "substitute"}] * 5})
    manifest.validate_manifest(config)
    config["offers"].append(config["offers"][-1])
    with pytest.raises(InputError, match="5 substitutes"):
        manifest.validate_manifest(config)


def test_joint_check_trace_inputs(monkeypatch):
    monkeypatch.setattr(service, "_call", lambda tool, inputs, empty, action: inputs)
    assert service.date_consequence([]) == {"items": [], "today": None}
    assert service.date_consequence([], joint_check=lambda numbers: "") == {
        "items": [], "today": None, "joint_check": True}


def _link_out(link: Path, target: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
                       check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("kind", ["sibling", "absolute", "junction"])
@pytest.mark.parametrize("field", ["doc", "substitute_doc", "ld"])
def test_offer_and_damages_documents_stay_in_the_manifest_folder(tmp_path, monkeypatch, kind, field):
    project, sibling = tmp_path / "project", tmp_path / "sibling"
    project.mkdir()
    sibling.mkdir()
    if kind == "junction":
        try:
            _link_out(project / "outjunction", sibling)
        except (OSError, subprocess.CalledProcessError):
            pytest.skip("cannot create a directory link here")
        escaped = "outjunction/sentinel.json"
    elif kind == "sibling":
        escaped = "../sibling/sentinel.json"
    else:
        escaped = str(sibling / "sentinel.json")
    case = {"offers": [{"premium": 10000}]}
    if field == "substitute_doc":
        case = {"offers": [{"kind": "substitute", "premium": 10000, "findings": ["R014"]}],
                "findings": {"R014": ("complies", 0.95)}}
    config = make_config(project, case)
    quote = "Liquidated damages USD 500 per day"
    config["ld_per_day"] = {"doc": page(project, "ld", quote), "page": 1, "quote": quote,
                            "value": 500, "currency": "USD"}
    (sibling / "sentinel.json").write_text(json.dumps([
        "Lead time 18 to 22 weeks. Premium USD 10000. Liquidated damages USD 500 per day. " + RATING
    ]), encoding="utf-8")
    if field == "ld":
        config["ld_per_day"]["doc"] = escaped
    else:
        config["offers"][0][field] = escaped
    import builtins
    import io
    opened: list[str] = []
    original = builtins.open

    def probe(file, *args, **kwargs):
        if isinstance(file, (str, bytes, os.PathLike)) and "sentinel" in os.fsdecode(file).lower():
            opened.append(os.fsdecode(file))
        return original(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", probe)
    monkeypatch.setattr(io, "open", probe)
    plan = run(project, monkeypatch, config, case, allowed=tmp_path)
    assert opened == []
    if field == "ld":
        assert plan["picks"]
        assert not any("vs liquidated damages" in line for line in plan["lines"])
        assert "liquidated damages not compared: document outside the manifest folder" in plan["lines"]
    else:
        assert not plan["picks"]
        assert any("not eligible, document outside the manifest folder" in line for line in plan["lines"])
        assert not (project / "out/recovery_sub_1_check.json").exists()
