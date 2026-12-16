"""Control test for find_equivalents on the labelled practice sets (K1 §1.6).

Live (model calls; needs a configured model and data/raw):
    uv run python eval/discovery_control.py --sets ats_osu ups_wpg vre_gen bed_s0110 --out eval/evidence/discovery_control_<tag>
Baseline only (no model call; scores the saved 0bf2ac3-era runs with the same rules):
    uv run python eval/discovery_control.py --baseline

Frozen in code before the first run: the seven sheets to reject, the control sheet, strict matching and
the scoring below. Never edit labels, thresholds or these lists after a run. These are practice sets, and
no real sheet can be `supported` here: the sets declare no links. The baseline falsely rejects the control
on R065 (K1 P3); it is published as is.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from interlock import config, discovery, service, trace
from interlock.manifest import route_requirements
from interlock.schema import LibraryEntry, OpenRow, SubmittalResult

if __package__:
    from .scorecard import labels, requirement_matches
else:
    from scorecard import labels, requirement_matches

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "eval" / "gold"
EVIDENCE = ROOT / "eval" / "evidence"

# ---- frozen before the first run (K1 §1.6; the reviewer confirmed the counts) ----
REJECT = {  # sheet id -> gold deviations on it
    "cummins_nas6613_bseries_bypass": 5,
    "generac_psts_1600_5000a_ct": 1,
    "liebert_nx_10-30kva_sl25220": 2,
    "liebert_apm2_sl71300": 4,
    "atlascopco_qas70_reference_us": 4,
    "generac_mdg75df4_specsheet": 7,
    "cws_750_3p_12470_480y": 3,
}
CONTROL = "cummins_otpc_s1270"  # 0 gold deviations (51 missing, 21 complies, 32 unclear)
STRICT = True
SETS = ("ats_osu", "ups_wpg", "vre_gen", "bed_s0110")
BASELINE = {"ats_osu": "ats_osu_final", "ups_wpg": "ups_wpg_blind_final", "vre_gen": "vre_gen_final",
            "bed_s0110": "bed_s0110_final"}
REJECT_OUTCOMES = ("HIT", "WRONG_REASON", "MISS", "INCOMPLETE", "NOT_SCORED")
CONTROL_OUTCOMES = ("NOT_REJECTED", "FALSELY_REJECTED", "INCOMPLETE", "NOT_SCORED")


def frozen_check(gold_root: Path = GOLD) -> list[str]:
    """Problems that stop a run: the labels no longer give the frozen counts."""
    counts: Counter[str] = Counter()
    sheets: set[str] = set()
    for name in SETS:
        for row in labels(gold_root / name, "findings"):
            sheets.add(row["doc"])
            if row["verdict"] == "deviates":
                counts[row["doc"]] += 1
    problems = [f"{sheet}: gold has {counts[sheet]} deviations, frozen {n}" for sheet, n in REJECT.items()
                if counts[sheet] != n]
    if counts[CONTROL]:
        problems.append(f"{CONTROL}: the control has {counts[CONTROL]} gold deviations, frozen 0")
    missing = sorted((set(REJECT) | {CONTROL}) - sheets)
    if missing:
        problems.append(f"not labelled in these sets: {', '.join(missing)}")
    packages: Counter[str] = Counter()
    for name in SETS:
        project = json.loads((gold_root / name / "project.json").read_text(encoding="utf-8"))
        packages.update(p["submittal"] for p in project["packages"])
    problems += [f"{sheet}: a package in {packages[sheet]} places across the sets, frozen once"
                 for sheet in [*REJECT, CONTROL] if packages[sheet] > 1]
    return problems


def mapping(gold_requirements: list[dict], predicted: list[dict], spec_doc: str) -> dict[str, list[str]] | None:
    """Predicted requirement id -> gold ids, strict pairs (as scorecard.py:445-448). None when predicted
    ids repeat: the verdict mapping is ambiguous and the set is NOT_SCORED (as scorecard.py:450-452)."""
    if len({p["id"] for p in predicted}) != len(predicted):
        return None
    pairs: dict[str, list[str]] = {}
    for i, j in requirement_matches(gold_requirements, predicted, spec_doc, strict=STRICT):
        pairs.setdefault(predicted[j]["id"], []).append(gold_requirements[i]["id"])
    return pairs


def gold_deviations(gold_findings: list[dict], sheet: str) -> set[str]:
    return {row["requirement"] for row in gold_findings if row["doc"] == sheet and row["verdict"] == "deviates"}


def _decides(row: dict) -> bool:
    """discovery's own deciding predicate, on a returned finding row."""
    try:
        parsed = OpenRow.model_validate(row)
    except ValueError:
        return False
    return parsed.kind == "finding" and discovery.decides(parsed.state, parsed.confidence, parsed.cite)


def qualifying_row(candidate: dict, document: str, pairs: dict[str, list[str]], deviating: set[str]) -> dict | None:
    """The first returned row that names a labelled deviation on this sheet, with the candidate's own
    verified quote and page, at or above the hand-off threshold. `document` is the exact document the
    candidate was read from: the bare id of a saved run, or the resolved, hash-checked PDF of a live run."""
    for row in candidate.get("rows", []):
        cite = row.get("cite") or {}
        if (_decides(row) and cite.get("page") and cite.get("doc") == document
                and deviating & set(pairs.get(row.get("ref", ""), []))):
            return row
    return None


def outcome(candidate: dict | None, sheet: str, pairs: dict[str, list[str]] | None,
            deviating: set[str], document: str | None = None, failure: str | None = None) -> tuple[str, dict | None]:
    """Score one sheet. Reject sheets: HIT, then INCOMPLETE, then WRONG_REASON, then MISS. The control is
    NOT_REJECTED only when it was checked in full. `failure`: the extraction or the discovery call failed."""
    if pairs is None and failure is None:
        return "NOT_SCORED", None
    if candidate is None:
        return "INCOMPLETE", None
    rejected = candidate.get("state") == "falls_short"
    incomplete = bool(failure) or (candidate.get("unchecked_rows") or 0) > 0 or bool(candidate.get("error"))
    if sheet == CONTROL:
        if rejected:
            return "FALSELY_REJECTED", _deciding(candidate)
        return ("INCOMPLETE", None) if incomplete else ("NOT_REJECTED", None)
    row = qualifying_row(candidate, document or sheet, pairs or {}, deviating) if rejected else None
    if row is not None:
        return "HIT", row
    if incomplete:
        return "INCOMPLETE", None
    if rejected:
        return "WRONG_REASON", _deciding(candidate)
    return "MISS", None


def _deciding(candidate: dict) -> dict | None:
    """The row that rejected it: the first deviation that decides (verified, at or above the hand-off
    threshold, as discovery decides), else the first INVESTIGATE screen."""
    rows = candidate.get("rows", [])
    return next((r for r in rows if _decides(r)),
                next((r for r in rows if r.get("kind") == "screen" and r.get("state") == "INVESTIGATE"), None))


def score_set(name: str, extract: dict | None, candidates: dict[str, dict], gold_root: Path = GOLD, *,
              documents: dict[str, str] | None = None, error: str | None = None) -> list[dict]:
    """One line per frozen sheet of the set: sheet, outcome, the row that decided it.

    documents: sheet -> the exact document a live candidate was read from; saved runs cite the bare id.
    error: the discovery call failed. A missing or failed extraction, or a failed call, never gives a pass."""
    project = json.loads((gold_root / name / "project.json").read_text(encoding="utf-8"))
    gold_requirements = labels(gold_root / name, "requirements")
    gold_findings = labels(gold_root / name, "findings")
    failure = error
    pairs: dict[str, list[str]] | None = {}
    if extract is None or extract.get("error"):
        failure = failure or "requirement extraction missing or failed"
    else:
        pairs = mapping(gold_requirements, extract.get("requirements", []), project["spec"]["doc"])
    sheets = [p["submittal"] for p in project["packages"] if p["submittal"] in REJECT or p["submittal"] == CONTROL]
    if len(set(sheets)) != len(sheets):
        raise ValueError(f"{name}: a frozen sheet is listed more than once")
    rows = []
    for sheet in sheets:
        state, row = outcome(candidates.get(sheet), sheet, pairs, gold_deviations(gold_findings, sheet),
                             (documents or {}).get(sheet, sheet), failure)
        rows.append({"set": name, "sheet": sheet, "control": sheet == CONTROL, "outcome": state,
                     "row": None if row is None else {k: row.get(k) for k in ("ref", "state", "reason", "confidence", "cite")}})
    return rows


def check_rows(rows: list[dict]) -> None:
    """Each frozen sheet is scored at most once, and only frozen sheets are scored: no count can pass 7."""
    seen = Counter(r["sheet"] for r in rows)
    repeated = sorted(sheet for sheet, n in seen.items() if n > 1)
    if repeated:
        raise ValueError(f"scored more than once: {', '.join(repeated)}")
    unknown = sorted(sheet for sheet in seen if sheet not in REJECT and sheet != CONTROL)
    if unknown:
        raise ValueError(f"not a frozen sheet: {', '.join(unknown)}")
    if any(r["control"] != (r["sheet"] == CONTROL) for r in rows):
        raise ValueError(f"only {CONTROL} is the control")


def headline(rows: list[dict]) -> list[str]:
    """'k of 7 ...' and the control on its own row. Counted by unique sheet id (check_rows)."""
    check_rows(rows)
    counts = Counter(r["outcome"] for r in rows if not r["control"])
    line = (f"{counts['HIT']} of {len(REJECT)} rejected with a labelled row named; {counts['WRONG_REASON']} rejected "
            f"for an unlabelled reason; {counts['MISS']} not rejected; {counts['INCOMPLETE']} incomplete.")
    unseen = len(REJECT) - len({r["sheet"] for r in rows if not r["control"]})
    if counts["NOT_SCORED"] or unseen:
        line += f" {counts['NOT_SCORED'] + unseen} not scored."
    control = next((r for r in rows if r["control"]), None)
    if control is None:
        second = "Control: not scored (not in the sets run)."
    else:
        row = control["row"]
        named = "" if row is None else f", with the row that rejected it: {row['ref']} {row['state']} ({row['reason']})"
        second = f"Control ({CONTROL}): {control['outcome']}{named}."
    return [line, second]


def candidate_from_saved(sheet: str, saved: dict) -> dict:
    """The same decision on a saved check_submittal output (no links, so no screen)."""
    checked = SubmittalResult.model_validate(saved)
    entry = LibraryEntry(id=sheet, doc=sheet, type="other", sample=False, sha256="0" * 64)
    ids = [f.requirement_id for f in checked.findings]
    return discovery.evaluate(entry, checked, None, ids, "target", [], set(), "").model_dump(mode="json")


def baseline(evidence_root: Path = EVIDENCE, gold_root: Path = GOLD) -> dict:
    """Score the saved runs. summary.json carries no date, so the file time is printed, marked as such."""
    rows, notes = [], []
    for name in SETS:
        folder = evidence_root / BASELINE[name]
        summary = folder / "summary.json"
        if not summary.exists():
            notes.append(f"{name}: {folder.name} not on this machine; not scored")
            continue
        stamp = json.loads(summary.read_text(encoding="utf-8")).get("date")
        notes.append(f"{name}: {folder.name}, summary.json date "
                     + (str(stamp) if stamp else "not recorded (file time "
                        + datetime.fromtimestamp(summary.stat().st_mtime, UTC).date().isoformat()
                        + ", a checkout time, not a run time)"))
        extract_path = folder / "extract.json"
        extract = json.loads(extract_path.read_text(encoding="utf-8")) if extract_path.exists() else None
        candidates = {}
        for path in folder.glob("submittal_*.json"):
            sheet = path.stem.removeprefix("submittal_")
            candidates[sheet] = candidate_from_saved(sheet, json.loads(path.read_text(encoding="utf-8")))
        rows += score_set(name, extract, candidates, gold_root)
    return {"rows": rows, "notes": notes, "headline": headline(rows)}


def _git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=30, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _library(folder: Path, sheets: list[str], kind: str) -> Path:
    """A temporary library of the set's sheets, as bare ids read from data/raw."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = [{"id": sheet, "doc": sheet, "type": kind, "sample": False,
             "sha256": hashlib.sha256((config.data_dir() / "raw" / f"{sheet}.pdf").read_bytes()).hexdigest()}
            for sheet in sheets]
    (folder / "library.json").write_text(json.dumps({"library": f"control_{folder.parent.name}", "candidates": rows},
                                                    indent=2), encoding="utf-8")
    return folder


def run_set(name: str, out: Path) -> tuple[list[dict], list[dict]]:
    """Live: extract, route as run_project does, one find_equivalents call with no links. Model records."""
    project = json.loads((GOLD / name / "project.json").read_text(encoding="utf-8"))
    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    trace_file = folder / "trace.jsonl"
    trace_file.unlink(missing_ok=True)
    token = trace.sink.set(trace_file)
    try:
        spec = project["spec"]
        extracted = service.extract(spec["doc"], spec.get("first_page"), spec.get("last_page"))
        (folder / "extract.json").write_text(extracted.model_dump_json(indent=2, by_alias=True), encoding="utf-8")
        packages = project["packages"]
        if len({(p["type"], p["spec_section"]) for p in packages}) != 1:
            raise SystemExit(f"{name}: packages differ in type or section; this harness checks one package")
        candidates: dict[str, dict] = {}
        documents: dict[str, str] = {}
        error = None
        if extracted.error is None:
            routed, _ = route_requirements(extracted.requirements, {p["name"]: p["spec_section"] for p in packages})
            target = packages[0]
            library = _library(folder / "library", [p["submittal"] for p in packages], target["type"])
            # The document each candidate is read from, as find_equivalents resolves and hash-checks it.
            documents = {e.id: str(discovery.candidate_pdf(library, e)) for e in discovery.load_library(library)}
            result = service.find_equivalents(routed[target["name"]], str(library), target["name"], target["type"])
            (folder / "equivalents.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
            candidates = {c.id: c.model_dump(mode="json") for c in result.candidates}
            error = result.error
    finally:
        trace.sink.reset(token)
    records = [json.loads(line) for line in trace_file.read_text(encoding="utf-8").splitlines()
               if line.strip()] if trace_file.exists() else []
    models = [r for r in records if r.get("kind") == "model"]
    return score_set(name, None if extracted.error else extracted.model_dump(mode="json"), candidates,
                     documents=documents, error=error), models


def markdown(live: dict | None, base: dict, meta: dict) -> str:
    lines = ["# Discovery control test (K1 section 1.6)", "",
             "Practice sets only; no real sheet can be supported here (no links declared).", ""]
    for title, block in (("Run", live), ("Baseline (saved runs, same scoring)", base)):
        if block is None:
            continue
        lines += [f"## {title}", "", *block["headline"], "", "| Set | Sheet | Outcome | Row |", "|---|---|---|---|"]
        for r in block["rows"]:
            row = r["row"]
            shown = "" if row is None else f"{row['ref']} {row['state']}: {row['reason']}".replace("|", "/")
            lines.append(f"| {r['set']} | {r['sheet']}{' (control)' if r['control'] else ''} | {r['outcome']} | {shown} |")
        lines += ["", *block.get("notes", []), ""]
    lines += ["## Run facts", "", *(f"- {k}: {v}" for k, v in meta.items()), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sets", nargs="+", default=list(SETS), choices=SETS)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--baseline", action="store_true", help="score the saved runs only; no model call")
    args = parser.parse_args(argv)
    repeated = sorted(name for name, n in Counter(args.sets).items() if n > 1)
    if repeated:
        parser.error(f"repeated set: {', '.join(repeated)}")
    problems = frozen_check()
    if problems:
        print("frozen lists no longer match the labels; not run:\n" + "\n".join(problems))
        return 2
    base = baseline()
    meta: dict[str, object] = {"git sha": _git_sha(), "strict matching": STRICT}
    live = None
    if not args.baseline:
        if args.out is None:
            parser.error("--out is required for a live run")
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=True)
        config.allow([str(out)])  # the temporary libraries live under the output folder
        rows, models = [], []
        for name in args.sets:
            set_rows, set_models = run_set(name, out)
            rows += set_rows
            models += set_models
        live = {"rows": rows, "headline": headline(rows)}
        meta.update({"model ids": sorted({str(m.get("model")) for m in models}) or ["none"],
                     "fresh calls": sum(not m.get("cached") and not m.get("error") for m in models),
                     "cache hits": sum(bool(m.get("cached")) for m in models),
                     "failed calls": sum(bool(m.get("error")) for m in models)})
        (out / "report.json").write_text(json.dumps({"run": live, "baseline": base, "meta": meta}, indent=2),
                                         encoding="utf-8")
        (out / "report.md").write_text(markdown(live, base, meta), encoding="utf-8")
    print(markdown(live, base, meta))
    return 0


if __name__ == "__main__":
    sys.exit(main())
