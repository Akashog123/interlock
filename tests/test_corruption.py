"""The quote checks stop corrupted evidence with no model in the loop (eval/corruption.py)."""
from __future__ import annotations

import pytest

from eval import corruption

# Floors pinned at what the checks achieve today (stopped, total) per mutation kind and checker.
# Raise a floor when a check improves; a drop is a regression. The cases that slip through are listed in
# the PR that added the suite and are printed by `uv run python eval/corruption.py`.
FLOORS = {
    "ours_selftest": {"digit": {"reverify": (2, 3), "boundary": (2, 3)},
                      "unit": {"reverify": (2, 3), "boundary": (2, 3)},
                      "clause": {"reverify": (3, 3), "boundary": (3, 3)},
                      "fabricated": {"reverify": (10, 10), "boundary": (10, 10)},
                      "wrong_page": {"reverify": (10, 10), "boundary": (10, 10)},
                      "outside": {"reverify": (0, 0), "boundary": (0, 0)}},
    "ours_demo": {"digit": {"reverify": (14, 16), "boundary": (14, 16)},
                  "unit": {"reverify": (6, 9), "boundary": (8, 9)},
                  "clause": {"reverify": (16, 16), "boundary": (16, 16)},
                  "fabricated": {"reverify": (252, 252), "boundary": (252, 252)},
                  "wrong_page": {"reverify": (252, 252), "boundary": (252, 252)},
                  "outside": {"reverify": (16, 16), "boundary": (16, 16)}},
}


@pytest.mark.parametrize("name", list(FLOORS))
def test_correct_facts_kept_and_corruptions_stopped(name):
    counts = corruption.run((name,))["counts"]
    for checker, (kept, total) in counts["correct"].items():
        assert total > 0 and kept == total, f"{checker} rejected a correct fact"
    for kind, by in FLOORS[name].items():
        for checker, (floor, total) in by.items():
            stopped, seen = counts[kind][checker]
            assert seen == total, f"{kind}: case count changed ({seen} vs {total})"
            assert stopped >= floor, f"{kind}/{checker}: {stopped}/{seen} stopped, floor {floor}"


def test_never_reads_the_blind_set():
    assert "ups_wpg" not in corruption.SETS


def test_wrong_page_moved_by_the_boundary_check_counts_as_stopped():
    fact = next(f for f in corruption.facts("ours_selftest") if f["id"] == "G001")
    pages = corruption.pages_for(fact["doc"], corruption.GOLD / "ours_selftest")
    assert corruption._boundary(fact, pages)
    assert not corruption._boundary({**fact, "page": 2}, pages)


def test_suite_leaves_the_ocr_setting_as_it_found_it(monkeypatch):
    monkeypatch.setenv("INTERLOCK_OCR", "1")
    corruption.run(("ours_selftest",))
    assert corruption.os.environ["INTERLOCK_OCR"] == "1"
    monkeypatch.delenv("INTERLOCK_OCR")
    corruption.run(("ours_selftest",))
    assert "INTERLOCK_OCR" not in corruption.os.environ
