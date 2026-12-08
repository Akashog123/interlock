"""Change-check edge cases: layout, value and wording changes, and stale findings."""
from collections import Counter
from pathlib import Path

import pytest

from interlock import changes
from interlock.changes import (
    addendum_like,
    affected_rules,
    changed_values,
    diff_versions,
    link_findings,
    repoint,
    same_document,
)
from interlock.docs import load, norm, on_page
from interlock.interfaces import RULE_INPUTS as INTERFACE_INPUTS
from interlock.schema import CONFIDENCE, Change, Cite, PackageRecord, PackageValue

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parents[1]


def test_identical_and_running_header_changes():
    old = [f"OUR ORIGINAL SPEC\nPage {n}\nThe equipment in room {n} shall have a nameplate."
           for n in range(1, 4)]
    # Keep body sentences long enough not to be treated as running lines.
    old = [p + " Additional installation information for this location is provided in the equipment schedule."
           for p in old]
    new = [p.replace("ORIGINAL", "REVISED").replace(f"Page {n}", f"Page {n + 1}")
           for n, p in enumerate(old, 1)]
    assert diff_versions(old, old) == []
    assert diff_versions(old, new) == []
    assert same_document(old, new)


def test_prototype_port_and_schema_alias():
    old, new = load(FIXTURES / "ours_change_old.json"), load(FIXTURES / "ours_change_new.json")
    changes = link_findings(diff_versions(old, new), [
        {"id": "freight", "page": 1, "quote": "Freight charges are to be quoted separately"},
        {"id": "rating", "page": 1, "quote": "shall be rated 500 kVA"},
    ])
    assert sorted((c.class_, c.type) for c in changes) == [
        ("layout", "modified"), ("value", "modified"), ("wording", "modified"),
    ]
    freight = next(c for c in changes if c.class_ == "wording")
    assert freight.requirement
    assert freight.old.page == 1 and freight.new.page == 1
    assert "quoted separately" in freight.removed_words
    assert "included" in freight.added_words
    assert freight.affected_findings == ["freight"]
    assert not any("rating" in c.affected_findings for c in changes)
    assert all(isinstance(c, Change) and "class" in c.model_dump(by_alias=True) for c in changes)


def test_moved_clause_repoints_without_substance_change():
    clause = "The supplier shall provide copper windings."
    other = "Installation requirements remain as specified."
    old, new = [clause, other], [other, clause]
    assert diff_versions(old, new) == []
    result = repoint([{"id": "F1", "page": 1, "quote": clause}], old, new)[0]
    assert result.status == "moved" and result.new_page == 2


def test_sentence_edit_is_stale_with_both_source_quotes():
    old = ["The supplier shall provide copper windings."]
    new = ["The supplier shall provide aluminum windings."]
    changes = diff_versions(old, new)
    assert len(changes) == 1
    assert changes[0].type == "modified" and changes[0].class_ == "wording"
    assert on_page(changes[0].old.text, old[0]) and on_page(changes[0].new.text, new[0])
    result = repoint([{"id": "F1", "page": 1, "quote": old[0]}], old, new)[0]
    assert result.status == "stale" and result.new_page == 1


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("edited", [False, True])
def test_split_merge_is_one_edit_or_no_change(reverse, edited):
    old = ["The vendor shall provide copper windings and deliver the equipment to the site."]
    new = ["The vendor shall provide copper windings. And deliver the equipment to the site."]
    if edited:
        new = [new[0].replace("copper", "aluminum")]
    if reverse:
        old, new = new, old
    changes = diff_versions(old, new)
    if edited:
        assert len(changes) == 1 and changes[0].type == "modified"
        assert changes[0].class_ == "wording"
        assert changes[0].confidence == CONFIDENCE["code_calc"]
        assert "deliver the equipment" in changes[0].old.text
        assert "deliver the equipment" in changes[0].new.text
    else:
        assert changes == []


def test_adjacent_edits_remain_separate():
    old = ["The supplier shall provide copper windings. Freight charges are to be quoted separately on the bid form."]
    new = ["The supplier shall provide aluminum windings. Freight charges are to be included on the bid form."]
    changes = diff_versions(old, new)
    assert len(changes) == 2
    assert all(c.type == "modified" for c in changes)


def test_table_cell_value_and_stale_finding():
    old, new = ["Capacity Rating: 500 kVA"], ["Capacity Rating: 750 kVA"]
    changes = link_findings(diff_versions(old, new), [{"id": "R1", "page": 1, "quote": old[0]}])
    assert len(changes) == 1 and changes[0].class_ == "value"
    assert changes[0].old.text == old[0] and changes[0].new.text == new[0]
    assert changes[0].removed_words == "500" and changes[0].added_words == "750"
    assert changes[0].affected_findings == ["R1"]
    assert repoint([{"id": "R1", "page": 1, "quote": old[0]}], old, new)[0].status == "stale"


def test_unrelated_documents_are_refused_by_guard():
    old = ["The transformer shall use copper windings and a sealed oil tank."]
    new = ["Fresh apples, bananas, cherries and pears are available at the market."]
    assert not same_document(old, new)  # Caller returns needs_human: not versions of the same document.


@pytest.mark.parametrize("matches, expected", [(2, False), (3, True), (4, True)])
def test_same_document_thirty_percent_boundary(matches, expected):
    old = [" ".join(f"{chr(65 + i)}" * 30 + "." for i in range(10))]
    new = [" ".join(f"{chr(65 + i)}" * 30 + "." for i in range(matches))]
    assert same_document(old, new) is expected


def test_same_document_close_match():
    assert same_document(["The transformer shall be rated 500 kVA."],
                         ["The transformer shall be rated 750 kVA."])


def test_same_document_similarity_boundary():
    assert same_document(["AAAAAABBBB"], ["AAAAAACCCC"])
    assert not same_document(["AAAAABBBBB"], ["AAAAACCCCC"])


@pytest.mark.parametrize("old, new", [([], []), ([""], [""]), (["Text."], []), ([], ["Text."])])
def test_empty_documents_have_no_identity(old, new):
    assert not same_document(old, new)
    assert isinstance(diff_versions(old, new), list)


def test_repoint_exact_priority_nearest_tie_and_normalization():
    quote = "The transformer shall use copper windings."
    old = ["", "", quote]
    item = [{"id": "R1", "page": 3, "quote": quote}]
    # Same page wins even when the quote occurs elsewhere too.
    assert repoint(item, old, [quote, "", quote])[0].status == "unchanged"
    result = repoint(item, old, [quote, quote, "", quote])[0]
    assert result.status == "moved" and result.new_page == 2
    result = repoint(item, old, [quote, "", "", quote])[0]
    assert result.status == "moved" and result.new_page == 4
    normalized = "The trans-\nformer shall use copper\u00a0windings."
    result = repoint(item, old, [normalized])[0]
    assert result.status == "moved" and result.new_page == 1


def test_repoint_stale_on_other_page_and_removed():
    quote = "The supplier shall provide copper windings."
    items = [{"id": "R1", "page": 1, "quote": quote}]
    result = repoint(items, [quote], ["Fresh fruit.", quote.replace("copper", "aluminum")])[0]
    assert result.status == "stale" and result.new_page == 2
    result = repoint(items, [quote], ["Fresh fruit."])[0]
    assert result.status == "removed" and result.new_page is None


@pytest.mark.parametrize("page, quote", [(0, "Capacity"), (2, "Capacity"), (1, ""), (1, "Invented")])
def test_repoint_does_not_upgrade_invalid_old_reference(page, quote):
    result = repoint([{"id": "R1", "page": page, "quote": quote}],
                     ["Capacity Rating: 500 kVA"], ["Invented Capacity Rating: 500 kVA"])[0]
    assert result.status == "removed" and result.new_page is None


def test_link_findings_page_scope_layout_and_repeated_calls():
    old = ["The supplier shall provide copper windings."]
    changes = diff_versions(old, [old[0].replace("copper", "aluminum")])
    items = [{"id": f"F{p}", "page": p, "quote": "provide copper windings"} for p in (1, 2, 3)]
    assert link_findings(changes, items)[0].affected_findings == ["F1", "F2"]
    assert link_findings(changes, [])[0].affected_findings == []
    layout = diff_versions(["Drawing 509.50-E-103 applies to all work."],
                           ["Drawing 509.50- E-103 applies to all work."])
    assert link_findings(layout, [{"id": "F1", "page": 1, "quote": "Drawing"}])[0].affected_findings == []


def test_added_removed_and_occurrence_counts():
    old = ["The supplier shall supply copper windings."]
    removed = diff_versions(old, [])
    added = diff_versions([], old)
    assert len(removed) == len(added) == 1
    assert removed[0].type == "removed" and removed[0].new is None
    assert added[0].type == "added" and added[0].old is None
    assert removed[0].requirement and added[0].requirement
    duplicate = diff_versions([old[0] + " " + old[0]], old)
    assert len(duplicate) == 1 and duplicate[0].type == "removed"


@pytest.mark.parametrize("old, new", [
    (["Capacity Rating: 500 kVA"], ["Capacity Rating: 750 kVA"]),
    (["Provide copper windings."], ["Provide aluminum windings."]),
    (["Drawing 509.50-E-103 applies."], ["Drawing 509.50- E-103 applies."]),
    ([], ["Provide copper windings."]),
    (["Provide copper windings."], []),
])
def test_clean_changes_have_code_confidence(old, new):
    changes = diff_versions(old, new)
    assert changes and all(c.confidence == CONFIDENCE["code_calc"] for c in changes)


def test_unpaired_replacement_changes_need_review():
    changes = diff_versions(["AAAAAAAAAAAAAAAAAAAA."], ["ZZZZZZZZZZZZZZZZZZZZ."])
    assert {c.type for c in changes} == {"added", "removed"}
    assert all(c.confidence == 0.60 for c in changes)


@pytest.mark.parametrize("quote, new, status, policy", [
    ("Capacity Rating: 500 kVA", ["Capacity Rating: 500 kVA"], "unchanged", "code_calc"),
    ("Capacity Rating: 500 kVA", ["", "Capacity Rating: 500 kVA"], "moved", "code_calc"),
    ("Capacity Rating: 500 kVA", ["Fresh fruit."], "removed", "code_calc"),
    ("Capacity Rating: 500 kVA", ["Capacity Rating: 750 kVA"], "stale", "code_calc"),
    ("Capacity Rating: 500 kVA", ["Capacity Rating: 0.5 MVA"], "stale", None),
    ("Specified Capacity Rating: 500 kVA", ["Nominal Capacity Rating: 500 kVA"], "stale", None),
])
def test_repoint_confidence_tracks_code_compared_values(quote, new, status, policy):
    point = repoint([{"id": "R1", "page": 1, "quote": quote}], [quote], new)[0]
    assert point.status == status
    assert point.confidence == (CONFIDENCE[policy] if policy else 0.60)


def test_wording_stale_repoint_has_review_confidence():
    quote = "The supplier shall provide copper windings."
    point = repoint([{"id": "R1", "page": 1, "quote": quote}], [quote],
                    [quote.replace("copper", "aluminum")])[0]
    assert point.status == "stale" and point.confidence == 0.60


@pytest.mark.parametrize("reverse", [False, True])
def test_stripped_running_line_does_not_hide_an_addition_or_removal(reverse):
    old = ["The original equipment details remain unchanged."]
    new = [old[0] + " The vendor shall attend a new project meeting\nRUNNING LABEL\nat the equipment delivery site.",
           "RUNNING LABEL\nSecond added project requirement is listed here.",
           "RUNNING LABEL\nThird added project requirement is listed here."]
    if reverse:
        old, new = new, old
    changes = diff_versions(old, new)
    assert any("new project meeting" in (c.old.text if reverse else c.new.text)
               for c in changes if c.type == ("removed" if reverse else "added"))


def record(values):
    return PackageRecord(package="source", type="transformer", doc="ours", values=values)


def quantity(number, unit="%", page=1):
    return PackageValue(value=number, unit=unit,
                        cite=Cite(doc="ours", page=page, quote=f"{number} {unit}", verified=True))


def test_changed_values_includes_units_appearance_and_disappearance():
    old = record({"changed": quantity(5.75), "unit": quantity(5), "gone": quantity(1),
                  "became_missing": quantity(2), "missing": None, "cite_only": quantity(3)})
    new = record({"changed": quantity(5.5), "unit": quantity(5, "kVA"), "added": quantity(4),
                  "became_missing": None, "missing": None, "cite_only": quantity(3, page=2)})
    assert changed_values(old, new) == {"changed", "unit", "gone", "added", "became_missing"}
    assert changed_values(record({}), record({"missing": None})) == {"missing"}
    assert changed_values(old, old) == set()


RULE_INPUTS = {
    "fault_duty": {"from": {"kva", "secondary_v", "impedance_pct", "impedance_min_pct"},
                   "to": {"sccr_ka", "series_rated"}},
    "voltage_match": {"from": {"secondary_v", "phases", "hz"}, "to": {"voltage_v", "phases", "hz"}},
    "secondary_protection": {"from": {"kva", "secondary_v"}, "to": {"main_breaker_a"}},
}


def test_impedance_change_reruns_fault_duty_only():
    old = record({"impedance_pct": quantity(5.75), "secondary_v": quantity(480, "V")})
    new = record({"impedance_pct": quantity(5.5), "secondary_v": quantity(480, "V")})
    keys = [(rule, "source", "board") for rule in RULE_INPUTS]
    rerun, untouched = affected_rules({"source": changed_values(old, new)}, RULE_INPUTS, keys)
    assert rerun == ["fault_duty:source->board"]
    assert untouched == ["voltage_match:source->board", "secondary_protection:source->board"]


@pytest.mark.parametrize("kind,name,unit,rule", [
    ("switchboard", "gfp", "bool", "ground_fault"), ("ats", "wcr_ka", "kA", "generator_ats"),
])
def test_new_rating_changes_rerun_only_affected_rule(kind, name, unit, rule):
    old = PackageRecord(package="board", type=kind, doc="ours", values={name: quantity(1, unit)})
    new = old.model_copy(deep=True)
    new.values[name].value = 0 if name == "gfp" else 5
    keys = [(check, "source", "board") for check in INTERFACE_INPUTS]
    rerun, untouched = affected_rules({"board": changed_values(old, new)}, INTERFACE_INPUTS, keys)
    assert rerun == [f"{rule}:source->board"]
    assert len(untouched) == len(keys) - 1


def test_affected_rules_respects_package_and_direction():
    keys = [("fault_duty", "source", "board"), ("fault_duty", "other", "board")]
    assert affected_rules({"board": {"sccr_ka"}}, RULE_INPUTS, keys) == (
        ["fault_duty:source->board", "fault_duty:other->board"], [])
    assert affected_rules({"board": {"impedance_pct"}, "unlinked": {"kva"}}, RULE_INPUTS, keys) == (
        [], ["fault_duty:source->board", "fault_duty:other->board"])
    assert affected_rules({}, RULE_INPUTS, keys)[0] == []
    assert affected_rules({}, {}, [("unknown", "source", "board")]) == (["unknown:source->board"], [])
    assert affected_rules({}, RULE_INPUTS, []) == ([], [])


@pytest.mark.parametrize("phrase", ["is hereby", "change", "replace", "delete", "revise"])
def test_instruction_addendum_is_flagged_for_human(phrase):
    assert addendum_like([f"ADDENDUM: {phrase} the specified impedance from 5.75% to 5.5%."])


def test_addendum_page_limit_and_words():
    assert addendum_like(["Addendum: replace the equipment."] + [""] * 13)
    assert not addendum_like(["Addendum: replace the equipment."] + [""] * 14)
    assert not addendum_like(["Replace the equipment."])
    assert not addendum_like(["Addendum with reference information only."])
    assert not addendum_like(["Addendum: unchanged equipment."])
    assert not addendum_like([])


def test_real_rfq_reissue():
    paths = [ROOT / "data" / "text" / f"{name}.pages.json"
             for name in ("ebmud_rfq_2406", "ebmud_rfq_2406a")]
    if not all(path.exists() for path in paths):
        pytest.skip("Real RFQ text pair is not available")
    old, new = (load(path) for path in paths)
    assert same_document(old, new)
    changes = diff_versions(old, new)
    print("Real RFQ counts by class:", dict(sorted(Counter(c.class_ for c in changes).items())))
    freight = [c for c in changes if c.old and c.new
               and "quoted separately" in norm(c.old.text) and "included" in norm(c.new.text)]
    assert freight and all(c.class_ == "wording" for c in freight)
    assert any(c.old and c.new and c.class_ == "value" and "bid" in norm(c.old.text)
               and "may" in norm(c.old.text) and "june" in norm(c.new.text) for c in changes)
    meetings = " ".join(norm(c.new.text) for c in changes if c.new and c.new.page == 5)
    assert "five meetings" in meetings
    for title in ("project kick-off", "draft shop drawing review", "shop drawing comment discussion",
                  "construction update", "additional one hour meeting as needed"):
        assert title in meetings


def test_a_change_to_the_second_parallel_source_reruns_the_combined_screen():
    # The combined screen is keyed by the first source, but reads the second too.
    keys = [("fault_duty", "t1", "board")]
    sources = {"fault_duty:t1->board": {"t1", "t2", "board"}}
    assert affected_rules({"t2": {"kva"}}, RULE_INPUTS, keys, sources)[0] == ["fault_duty:t1->board"]
    assert affected_rules({"t2": {"kva"}}, RULE_INPUTS, keys)[0] == []  # what the old call missed


@pytest.mark.parametrize(("old", "new", "expected"), [
    ("Impedance 5.75 percent.", "Impedance 57.5 percent.", "value"),
    ("Offset -5 percent.", "Offset 5 percent.", "value"),
    ("Pages 3-5 apply.", "Pages 3 - 5 apply.", "layout"),
    ("Rated 480 V,  3 phase.", "Rated 480 V, 3 phase.", "layout"),
])
def test_moved_decimal_point_or_sign_is_never_layout(old: str, new: str, expected: str) -> None:
    """Layout changes skip finding links, so a moved decimal point or a dropped sign must not be one."""
    assert changes._classify(old, new) == expected
