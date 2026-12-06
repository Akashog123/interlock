"""Judge-facing before/after table from saved evidence."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval import judge_card, reverify

GOLD = Path(__file__).resolve().parents[1] / "eval" / "gold" / "ours_selftest"


def save(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path, Path]:
    import shutil

    gold = tmp_path / "gold"
    shutil.copytree(GOLD, gold)
    first = tmp_path / "first"
    shutil.copytree(GOLD / "predictions", first)
    after = tmp_path / "after"
    shutil.copytree(GOLD / "predictions", after)
    return gold, first, after


def test_judge_card_two_columns(pair: tuple[Path, Path, Path], tmp_path: Path, capsys) -> None:
    gold, first, after = pair
    output = json.loads((first / "submittal_ours_supplier.json").read_text(encoding="utf-8"))
    output["findings"][1]["verdict"] = "needs_human"
    save(after / "submittal_ours_supplier.json", output)
    dest = tmp_path / "card.json"
    assert judge_card.main(["--gold", str(gold), "--first", str(first), "--after", str(after),
                            "--json", str(dest)]) == 0
    data = reverify.read_json(dest)
    assert data["first"]["compliant_cleared"] == pytest.approx(1.0)
    assert data["after"]["compliant_cleared"] == pytest.approx(2 / 3)
    out = capsys.readouterr().out
    assert "First run" in out and "Post-fix" in out
    row = next(line for line in out.splitlines() if line.startswith("| Verdict accuracy"))
    assert all(" / " in cell for cell in row.split("|")[2:4])  # default and strict on both sides
