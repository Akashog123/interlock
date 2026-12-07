"""Corrupt correct cited facts on purpose and count how many the quote checks stop, with no model in the loop.

Facts come from the labelled synthetic sets only (ours_demo, ours_selftest). Each correct fact is checked
as is ("correct kept"), then once per mutation kind:

- digit: the value with one digit moved by 1 (3000 -> 3001)
- unit: the unit swapped (A <-> kA, V <-> kV, kVA <-> MVA, Hz -> kHz, % -> no unit)
- clause: a numeric fact's quote replaced by another clause from the same page that does not print the value
- fabricated: words added to the quote that are not on the page
- wrong_page: the right quote saved against another page
- outside: the value replaced by another number printed on the same page but not in the quote

Two checkers run on every case: the independent re-check (`eval/reverify.py`, `verify_citation`) and the
service boundary check (`evidence.check_cite`, which `inputs.verify_cite` calls on every caller-supplied
cite). The boundary check moves a quote found on exactly one other page to that page instead of
rejecting it; that counts as stopped, because the saved wrong page does not survive.

    uv run python eval/corruption.py [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

from interlock import docs, evidence
from interlock.reverify import pages_for, verify_citation
from interlock.schema import Cite

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "eval" / "gold"
SETS = ("ours_demo", "ours_selftest")  # never the blind set
KINDS = ("digit", "unit", "clause", "fabricated", "wrong_page", "outside")
CHECKERS = ("reverify", "boundary")
UNIT_SWAP = {"A": "kA", "kA": "A", "V": "kV", "kV": "V", "kVA": "MVA", "MVA": "kVA", "Hz": "kHz", "%": None}
FABRICATED = " and is guaranteed for the life of the equipment"
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.]|\.\d)")


def _doc(doc: str, gold: Path) -> str:
    """A set-local page list (ours_*.json) when there is one, else the demo PDF the set was built from."""
    return doc if (gold / f"{doc}.json").is_file() else str(ROOT / "examples" / "demo" / f"{doc}.pdf")


def facts(name: str) -> Iterator[dict]:
    """Cited facts from a labelled set: requirements (with value and unit) and findings with a quote."""
    gold = GOLD / name
    spec = json.loads((gold / "set.json").read_text(encoding="utf-8")).get("spec", {}).get("doc", "ours_spec")
    for line in (gold / "requirements.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        yield {"id": row["id"], "doc": _doc(row.get("doc") or spec, gold), "page": row["page"], "quote": row["quote"],
               **{key: row[key] for key in ("kind", "value", "value_max", "unit") if row.get(key) is not None}}
    for line in (gold / "findings.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("quote") and row.get("page"):
            yield {"id": f"{row['requirement']}@{row['doc']}", "doc": _doc(row["doc"], gold), "page": row["page"],
                   "quote": row["quote"], "kind": "words"}


def _bump(value: str) -> str:
    """Move the last digit by one: 3000 -> 3001, 5.9 -> 5.8."""
    i = max(i for i, c in enumerate(value) if c.isdigit())
    digit = int(value[i])
    return value[:i] + str(digit + 1 if digit < 9 else digit - 1) + value[i + 1:]


def mutations(fact: dict, pages: list[str]) -> Iterator[tuple[str, dict]]:
    """Every corrupted copy of one correct fact that its mutation kind applies to."""
    numeric = "value" in fact and fact.get("kind") != "words"
    page = pages[fact["page"] - 1]
    if numeric:
        yield "digit", {**fact, "value": _bump(fact["value"])}
        if fact.get("unit") in UNIT_SWAP:
            swapped = {**fact, "unit": UNIT_SWAP[fact["unit"]]}
            yield "unit", swapped if swapped["unit"] is not None else {k: v for k, v in swapped.items() if k != "unit"}
        shown = {docs.norm(fact["value"]), *(docs.norm(m) for m in _NUMBER.findall(fact["quote"]))}
        others = [text for _, text in docs.sentences([page]) if docs.norm(text) != docs.norm(fact["quote"])
                  and not shown & {docs.norm(m) for m in _NUMBER.findall(text)} and len(text) <= 300]
        if others:
            yield "clause", {**fact, "quote": others[0]}
        outside = [m for m in _NUMBER.findall(page) if m not in _NUMBER.findall(fact["quote"])]
        if outside:
            yield "outside", {**fact, "value": outside[0]}
    fake = fact["quote"].rstrip(".") + FABRICATED
    if not any(docs.on_page(fake, text) for text in pages):
        yield "fabricated", {**fact, "quote": fake}
    away = [n for n, text in enumerate(pages, 1) if n != fact["page"] and text.strip()
            and not docs.on_page(fact["quote"], text)]
    if away:
        yield "wrong_page", {**fact, "page": away[0]}


def _reverify(fact: dict, gold: Path) -> bool:
    """True when the independent re-check accepts the fact as saved."""
    raw = {key: fact[key] for key in ("doc", "page", "quote") if key in fact}
    return verify_citation({**raw, **{k: fact[k] for k in ("value", "value_max", "unit") if k in fact}},
                           {"kind": fact.get("kind", "numeric")}, gold) is None


def _boundary(fact: dict, pages: list[str]) -> bool:
    """True when the service boundary check accepts the fact on its saved page."""
    cite = Cite(doc=fact["doc"], page=fact["page"], quote=fact["quote"])
    value = fact.get("value") if fact.get("kind") != "words" else None
    check = evidence.check_cite(cite, pages, value, fact.get("unit") if value is not None else None)
    return check.ok and check.page == fact["page"]


def run(sets: tuple[str, ...] = SETS) -> dict:
    """Counts per mutation kind and checker, plus every corrupted case a checker accepted."""
    previous = os.environ.get("INTERLOCK_OCR")
    os.environ["INTERLOCK_OCR"] = "0"  # OCR text never verifies a quote; keep the suite engine-independent
    try:
        return _run(sets)
    finally:
        if previous is None:
            os.environ.pop("INTERLOCK_OCR", None)
        else:
            os.environ["INTERLOCK_OCR"] = previous


def _run(sets: tuple[str, ...]) -> dict:
    counts = {kind: {checker: [0, 0] for checker in CHECKERS} for kind in ("correct", *KINDS)}
    accepted: list[dict] = []
    for name in sets:
        gold = GOLD / name
        for fact in facts(name):
            pages = pages_for(fact["doc"], gold)
            cases = [("correct", fact), *mutations(fact, pages)]
            for kind, case in cases:
                for checker, ok in (("reverify", _reverify(case, gold)), ("boundary", _boundary(case, pages))):
                    good = ok if kind == "correct" else not ok
                    counts[kind][checker][0] += good
                    counts[kind][checker][1] += 1
                    if not good:
                        accepted.append({"set": name, "fact": fact["id"], "kind": kind, "checker": checker,
                                         "case": {**case, "doc": docs.doc_name(case["doc"])}})
    return {"sets": list(sets), "counts": counts, "slipped": accepted}


def table(report: dict) -> str:
    """One Markdown table: correct facts kept, corrupted facts stopped, per checker."""
    lines = ["| Case | Independent re-check | Boundary check |", "|---|---|---|"]
    for kind, by in report["counts"].items():
        label = "correct kept" if kind == "correct" else f"{kind}: corrupted stopped"
        lines.append(f"| {label} | " + " | ".join(f"{n}/{total}" for n, total in by.values()) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    report = run()
    print(f"Sets: {', '.join(report['sets'])}\n")
    print(table(report))
    for case in report["slipped"]:
        print(f"- {case['set']} {case['fact']} {case['kind']} passed {case['checker']}: {case['case']}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
