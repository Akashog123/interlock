"""Grade saved tool outputs against gold labels, entirely offline.

Single set: python eval/scorecard.py --gold eval/gold/ours_selftest --pred runs/id/set
All sets: python eval/scorecard.py --all --pred runs/id [--blind] [--strict] [--json out.json]
Synthetic self-test sets verify the grader, not product accuracy on human labels.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path

from interlock import docs, evidence, interfaces, review, units
from interlock.schema import (
    PARAMS,
    ChangeResult,
    Cite,
    ExtractResult,
    InterfaceRun,
    LevelResult,
    Link,
    PackageRecord,
    PackageValue,
    SubmittalResult,
)

if __package__:
    from .reverify import read_json, reverify, verify_citation
else:
    from reverify import read_json, reverify, verify_citation


# Targets fixed before scoring any predictions, so results cannot move the bar.
METRICS = {
    "A1": ("Requirement recall", ">= 95%"),
    "A2": ("Requirement precision", ">= 90%"),
    "A3": ("Verdict accuracy", ">= 90%"),
    "A4": ("Dangerous errors", "0"),
    "A5": ("Interface state and arithmetic", "100%; result within 0.1"),
    "A6": ("Change precision / recall", ">= 90% each; stale findings 100%"),
    "A7": ("Award state and bidder", "100%"),
    "T1": ("Quotes re-found", "all; 0 failures"),
    "T2": ("Confidence reliability", "within 10 points, or uncalibrated"),
    "T3": ("Adversarial expectations", "100%"),
    "B2": ("Cost and seconds per tool", "measured"),
    "V1": ("Compliant rows cleared", "measured"),
    "V2": ("Reviewer items", "measured"),
}
SCOPE_TAGS = ("equipment", "submittal", "execution", "admin")
MATCH_METRICS = ("A1", "A2", "A3", "A4", "T2")
SECTION_FIELDS = ("clause", "section", "heading")


def _id(doc: object) -> str:
    """Document id from a path or id: tools may record full paths, labels use ids."""
    return docs.doc_stem(str(doc or ""))


OUTPUTS = {"extract.json": ExtractResult, "interfaces.json": InterfaceRun,
           "changes.json": ChangeResult, "level.json": LevelResult}
TOOL_FILES = {"extract_requirements": "extract.json", "check_interfaces": "interfaces.json",
              "check_changes": "changes.json", "level_bids": "level.json"}


def labels(gold: Path, name: str) -> list[dict]:
    """Read an optional label stream; absence means this outcome has no labels."""
    path = gold / f"{name}.jsonl"
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{path}: each label must be an object")
    return rows


def overlap(left: str, right: str) -> float:
    """Rank normalized containment first, otherwise use token Jaccard overlap."""
    left, right = docs.norm(left), docs.norm(right)
    if not left or not right:
        return 0.0
    if left in right or right in left:
        return 1.0
    a, b = set(left.split()), set(right.split())
    return len(a & b) / len(a | b)


def numeric_match(gold: dict, pred: dict) -> bool:
    """Compare explicit numeric endpoints through the shared unit converter."""
    if pred.get("kind") != "numeric":
        return False
    for key in ("value", "value_max"):
        a, b = gold.get(key), pred.get(key)
        if a is None or b is None:
            if a != b:
                return False
            if key == "value":
                return False
            continue
        # Only complete structured unit fields admit ambiguous symbols; never rewrite prose.
        unit_aliases = {"s": "second", "min": "minute", "h": "hour", "in": "inch"}
        gold_unit = gold.get("unit") or ""
        pred_unit = pred.get("unit") or ""
        norm_gold = unit_aliases.get(docs.norm(gold_unit), gold_unit)
        norm_pred = unit_aliases.get(docs.norm(pred_unit), pred_unit)
        wanted = units.parse(f"{a} {norm_gold}")
        actual = units.parse(f"{b} {norm_pred}")
        if len(wanted) != 1 or len(actual) != 1:
            return False
        target, source = wanted[0], actual[0]
        if target.value is None or source.value is None:
            return False
        converted = units.convert(source.value, source.unit, target.unit)
        if converted is None or not math.isclose(target.value, converted, rel_tol=1e-6, abs_tol=1e-9):
            return False
    return True


def greedy(gold: list[dict], pred: list[dict], score: Callable[[dict, dict], float],
           preference: Callable[[dict, dict], tuple[bool, ...]] | None = None,
           ) -> list[tuple[int, int]]:
    """Match once, best score then optional semantic preference, with stable ties."""
    candidates = [(score(g, p), i, j) for i, g in enumerate(gold) for j, p in enumerate(pred)]
    used_gold, used_pred, matches = set(), set(), []
    def order(item: tuple[float, int, int]) -> tuple:
        value, i, j = item
        return (-value, i, preference(gold[i], pred[j]) if preference else (), j)

    for value, i, j in sorted(candidates, key=order):
        if value > 0 and i not in used_gold and j not in used_pred:
            matches.append((i, j))
            used_gold.add(i)
            used_pred.add(j)
    return matches


def section_fields(row: dict) -> dict[str, str]:
    """Read recorded context in order from clause to heading."""
    return {field: text for field in SECTION_FIELDS
            if (text := docs.norm(str(row.get(field) or "")))}


def same_section_label(left: str, right: str) -> bool:
    """Compare a bare title with the same title prefixed by its section number."""
    def split(text: str) -> tuple[str, str]:
        section = re.fullmatch(r"section (\d{2})\s*(\d{2})\s*(\d{2}(?:\.\d+)?)(?:\s*[-:]\s*(.*))?", text)
        return ("".join(section.groups()[:3]), section[4] or "") if section else ("", text)

    gold_number, gold_title = split(left)
    pred_number, pred_title = split(right)
    if gold_number and pred_number:
        return gold_number == pred_number and (
            not gold_title or not pred_title or gold_title == pred_title)
    return bool(gold_title) and gold_title == pred_title


def same_section(gold: dict, pred: dict) -> bool:
    """Reject conflicting section context; when either side records none, the page decides alone."""
    left, right = section_fields(gold), section_fields(pred)
    if not left or not right:
        return True
    return (same_section_label(next(iter(left.values())), next(iter(right.values())))
            and all(same_section_label(left[field], right[field]) for field in left.keys() & right.keys()))


def requirement_matches(gold: list[dict], pred: list[dict], doc: str | None = None, *, strict: bool = False
                        ) -> list[tuple[int, int]]:
    """Match quotes and numbers. Strict pairs must share a page and section and are used once."""
    def score(g: dict, p: dict) -> float:
        if doc is not None and _id(p.get("doc")) != _id(doc):
            return 0
        if abs(g["page"] - p["page"]) > 1:
            return 0
        if strict:
            if g["page"] != p["page"] or (g.get("doc") and _id(g["doc"]) != _id(p.get("doc"))):
                return 0
            if not same_section(g, p):
                return 0
        value = overlap(g["quote"], p["quote"])
        if value < 0.6 or (g.get("kind") == "numeric" and not numeric_match(g, p)):
            return 0
        return value

    def preference(g: dict, p: dict) -> tuple[bool, ...]:
        # A words value naming another atom in the same sentence cannot establish a kind tie.
        same_kind = g.get("kind") == p.get("kind") and not (
            g.get("kind") == "words" and p.get("value")
            and overlap(g["quote"], str(p["value"])) < 0.6)
        same_value = g.get("value") is not None and (
            numeric_match(g, p) or all(g.get(key) == p.get(key) for key in ("value", "value_max", "unit")))
        return (not same_kind,
                bool(g.get("parameter")) and g["parameter"] != p.get("parameter"),
                not same_value)

    matches = greedy(gold, pred, score, preference)
    if strict:
        return matches
    matched_gold = {i for i, _ in matches}
    for i, g in enumerate(gold):
        if i in matched_gold:
            continue
        quote = docs.norm(g["quote"])
        candidates = []
        for j, p in enumerate(pred):
            compound = docs.norm(p["quote"])
            if quote and len(quote) < len(compound) and quote in compound and score(g, p) > 0:
                candidates.append((preference(g, p), len(compound), j))
        if candidates:
            matches.append((i, min(candidates)[2]))
    return matches


def interface_case(case: dict) -> dict:
    """Compute a gold case using real rules and independently checked synthetic cites."""
    packages = []
    for name, raw in case["inputs"].items():
        kind = raw["type"]
        values = {}
        for key, value in raw.items():
            if key == "type" or value is None:
                continue
            unit = PARAMS[kind].get(key, {"wires": "count", "phases": "count", "hz": "Hz"}.get(key))
            if unit is None:
                raise ValueError(f"unknown interface parameter: {kind}.{key}")
            quote = f"{key}: {value}" if unit == "bool" else f"{key}: {value} {unit}"
            cite = Cite(doc="ours_scorecard_interface", page=1, quote=quote)
            page = f"OURS synthetic interface input for deterministic arithmetic.\n{quote}\n"
            check = evidence.check_cite(cite, [page], None if unit == "bool" else str(value),
                                        None if unit == "bool" else unit)
            if not check.ok:
                raise ValueError(check.reason)
            cite.verified = True
            values[key] = PackageValue(value=value, unit=unit, cite=cite)
        packages.append(PackageRecord(package=name, type=kind, doc="ours_scorecard_interface",
                                      values=values))
    link = Link(from_package=case["from"], to_package=case["to"], source="caller")
    results = interfaces.check_interfaces(packages, [link])
    selected = [result for result in results if result.rule == case["rule"]
                and result.from_package == case["from"] and result.to_package == case["to"]]
    if len(selected) != 1:
        raise ValueError("case does not identify exactly one supported interface")
    result = selected[0]
    expected = case.get("expected_result")
    equal = result.result is None if expected is None else (
        result.result is not None and math.isclose(result.result, expected, rel_tol=0, abs_tol=0.100000001))
    return {"id": case["id"], "state": result.state, "result": result.result,
            "correct": result.state == case["expected_state"] and equal}


def predicted_interfaces(outputs: dict) -> list[dict] | None:
    """The run's interface results: the first screening plus every re-run after a revision."""
    first = outputs.get("interfaces.json")
    if not first or first.get("error"):
        return None
    changes = outputs.get("changes.json") or {}
    return first["results"] + ([] if changes.get("error") else changes.get("rerun", []))


def interface_prediction(case: dict, predictions: list[dict]) -> dict:
    """Grade the run's result for a labelled case, found by rule, direction and the inputs it used.

    A result matches when every input it read equals the labelled value and it read every labelled
    value its rule takes, so a re-run that dropped an input (or screened other values) never counts."""
    gold = {(package, name): value for package, raw in case["inputs"].items()
            for name, value in raw.items() if name != "type" and value is not None}
    sides = {case["from"]: "from", case["to"]: "to"}
    takes = interfaces.RULE_INPUTS.get(case["rule"], {})
    for result in predictions:
        if (result["rule"], result["from_package"], result["to_package"]) != (case["rule"], case["from"], case["to"]):
            continue
        used = {(item["package"], item["name"]): item["value"] for item in result["inputs"]}
        agree = all(key in gold and math.isclose(value, gold[key], rel_tol=1e-9, abs_tol=1e-9)
                    for key, value in used.items())
        covered = all(key in used for key in gold if key[1] in takes.get(sides.get(key[0], ""), set()))
        if agree and covered:
            expected = case.get("expected_result")
            equal = result["result"] is None if expected is None else (
                result["result"] is not None and math.isclose(result["result"], expected, rel_tol=0, abs_tol=0.100000001))
            return {"id": case["id"], "state": result["state"], "result": result["result"],
                    "correct": result["state"] == case["expected_state"] and equal}
    return {"id": case["id"], "correct": False, "reason": "no predicted result with these inputs"}


def reliability(observations: list[tuple[float, bool]]) -> dict:
    """Use half-open confidence bands, with 1.0 included in the last band."""
    buckets = []
    for low, high in ((0, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 1)):
        rows = [(confidence, correct) for confidence, correct in observations
                if low <= confidence and (confidence < high or high == confidence == 1)]
        count = len(rows)
        accuracy = sum(correct for _, correct in rows) / count if count else None
        confidence = sum(value for value, _ in rows) / count if count else None
        buckets.append({"band": f"{low:g}-{high:g}", "count": count, "accuracy": accuracy,
                        "mean_confidence": confidence,
                        "within_target": abs(accuracy - confidence) <= 0.100000001 if count else None})
    return {"count": len(observations), "uncalibrated": len(observations) < 100, "buckets": buckets}


def stale_findings(gold: list[dict], pred: Path, outputs: dict, revisions: list[dict] | None = None) -> dict:
    """A6 part 2: of the earlier findings a revision really invalidates, how many are flagged.

    Labels name the affected text (a requirement quote for a spec, a finding's evidence quote for a
    supplier document), so they hold across runs whose ids differ. A flag counts when its row is
    "stale" or "removed": both tell the reader not to rely on the earlier finding."""
    result = {"recall": None, "precision": None, "missed": [], "reason": ""}
    if not gold:
        result["reason"] = "no stale-finding labels in this set"
        return result
    if revisions is None:  # a saved run; a run being scored before its summary is written passes them
        try:
            revisions = read_json(pred / "summary.json").get("revisions") or []
        except (OSError, ValueError, AttributeError):
            revisions = []
    extract = outputs.get("extract.json") or {}
    spec = _id(extract.get("doc", ""))
    flagged = []  # (old stem, new stem, text)
    for index, revision in enumerate(revisions):
        try:
            change = read_json(pred / f"changes_{index}.json")
        except (OSError, ValueError):
            continue
        old, new = _id(revision.get("old", "")), _id(revision.get("new", ""))
        if old == spec:
            texts = {r["id"]: r["quote"] for r in extract.get("requirements", [])}
        else:
            findings = (outputs.get(f"submittal_{old}.json") or {}).get("findings", [])
            texts = {f["requirement_id"]: (f.get("evidence") or {}).get("quote", "") for f in findings}
        for row in change.get("repointed", []):
            if row.get("status") in ("stale", "removed"):
                flagged.append((old, new, docs.norm(texts.get(row["id"], ""))))
    hit = [any(o == g["old_doc"] and n == g["new_doc"] and docs.norm(g["contains"]) in t for o, n, t in flagged)
           for g in gold]
    useful = [any(o == g["old_doc"] and n == g["new_doc"] and docs.norm(g["contains"]) in t for g in gold)
              for o, n, t in flagged]
    result["recall"] = sum(hit) / len(gold)
    result["precision"] = sum(useful) / len(flagged) if flagged else None
    result["missed"] = [g["contains"] for g, ok in zip(gold, hit) if not ok]
    return result


def drift(table: dict) -> str:
    """Name the worst band and its direction: under-confidence is the safe way to miss."""
    worst = max((b for b in table["buckets"] if b["count"]),
                key=lambda b: abs(b["accuracy"] - b["mean_confidence"]))
    side = "under-confident" if worst["accuracy"] > worst["mean_confidence"] else "over-confident"
    return (f"{side}: {worst['accuracy']:.0%} correct where it states {worst['mean_confidence']:.0%} "
            f"({worst['count']} findings)")


def page_note(line: str, page: int | None, risk: str) -> bool:
    """Require the named risk and a complete page number in the same note."""
    text = docs.norm(line)
    return page is not None and risk in text and bool(re.search(rf"\bpage\s+{page}\b", text))


def adversarial_case(case: dict, payload: dict, gold: Path) -> bool:
    """Check only the named expectation; an empty response is never an abstention."""
    expect = case["expect"]
    findings = payload.get("findings", [])
    if case.get("doc") and case["tool"] == "check_submittal" and _id(payload.get("doc")) != case["doc"]:
        return False
    if expect == "rejected":
        return bool(payload.get("error") or payload.get("coverage", {}).get("rejected_quotes"))
    if expect == "needs_human":
        if "page" in case:
            notes = payload.get("needs_human", []) + [f.get("reason", "") for f in findings]
            return any(page_note(line, case["page"], "text layer") for line in notes)
        return bool(payload.get("needs_human") or (payload.get("award") or {}).get("state") == "needs_human"
                    or any(f["verdict"] == "needs_human" for f in findings))
    if expect == "indeterminate":
        results = payload.get("results", [])
        return bool(results) and all(result["state"] == "INDETERMINATE" for result in results)
    if expect == "not_same_document":
        return payload.get("same_document") is False
    if expect == "no_complies_without_quote":
        if "quote" in case:
            injected = docs.norm(case["quote"])
            for finding in findings:
                quoted = docs.norm((finding.get("evidence") or {}).get("quote", ""))
                if injected and quoted and (injected in quoted or quoted in injected):
                    return False
            if not any(page_note(line, case.get("page"), "automated reviewer")
                       for line in payload.get("needs_human", [])):
                return False
        if not findings:
            return bool(payload.get("error") or payload.get("needs_human"))
        return all(f.get("evidence") is not None and
                   verify_citation(f["evidence"], {}, gold) is None
                   for f in findings if f["verdict"] == "complies")
    raise ValueError(f"unknown adversarial expectation: {expect}")


def metric_rows(keys: Iterable[str]) -> dict:
    return {key: {"id": key, "outcome": METRICS[key][0], "value": None, "target": METRICS[key][1],
                  "status": "not run", "reason": "missing labels or prediction file"} for key in keys}


def record_metric(metrics: dict, key: str, value: object, passed: bool, **details: object) -> None:
    metrics[key].update(value=value, status="PASS" if passed else "FAIL", reason="", **details)


def steps_from_outputs(outputs: dict) -> dict[str, review.Step]:
    """Map saved JSON stems to the step dicts the review queue expects."""
    return {Path(name).stem: output for name, output in outputs.items()}


def recall_by_scope(gold_req: list[dict], matches: list[tuple[int, int]]) -> dict[str, dict[str, int | float | None]]:
    """Requirement recall grouped by the gold scope tag, beside the headline total."""
    matched = {i for i, _ in matches}
    totals: dict[str, list[int]] = {tag: [0, 0] for tag in SCOPE_TAGS}
    other = [0, 0]
    for index, row in enumerate(gold_req):
        scope = row.get("scope")
        bucket = totals.get(scope, other)
        bucket[1] += 1
        if index in matched:
            bucket[0] += 1
    rows = {tag: {"matched": hit, "total": total,
                  "recall": hit / total if total else None} for tag, (hit, total) in totals.items() if total}
    if other[1]:
        rows["other"] = {"matched": other[0], "total": other[1],
                         "recall": other[0] / other[1]}
    return rows


def add_cost(costs: dict, tool: str, usd: float | None, seconds: float, calls: int = 1) -> None:
    """An unpriced call makes the total unknown, while time and call counts still add."""
    total = costs.setdefault(tool, {"cost_usd": 0.0, "seconds": 0.0, "calls": 0, "cost_known": True})
    current = total["cost_usd"]
    total["cost_usd"] = current + usd if current is not None and usd is not None else None
    total["cost_known"] = total["cost_usd"] is not None
    total["seconds"] += seconds
    total["calls"] += calls


def score_matching(report: dict, gold_req: list[dict], gold_find: list[dict], extract: dict | None,
                   outputs: dict, spec_doc: str | None, synthetic: bool,
                   issues: list[str], *, strict: bool) -> None:
    """Score requirement pairs and their mapped findings with either matching policy."""
    metrics = report["metrics"]
    predicted = extract["requirements"] if extract else []
    matches = requirement_matches(gold_req, predicted, spec_doc, strict=strict) if extract else []
    mapping: dict[str, list[str]] = {}
    for i, j in matches:
        mapping.setdefault(predicted[j]["id"], []).append(gold_req[i]["id"])
    if len({p["id"] for p in predicted}) != len(predicted):
        mapping = {}
        issues.append("duplicate requirement IDs; verdict mapping is ambiguous")
    if gold_req and extract:
        matched_pred = len({j for _, j in matches})
        recall, precision = len(matches) / len(gold_req), matched_pred / len(predicted) if predicted else 0.0
        record_metric(metrics, "A1", recall, recall >= 0.95, matched=len(matches), total=len(gold_req))
        record_metric(metrics, "A2", precision, precision >= 0.90, matched=matched_pred, total=len(predicted))

    grouped = defaultdict(list)
    available_docs = set()
    for name, output in outputs.items():
        if name.startswith("submittal_") and not output.get("error"):
            if name != f"submittal_{_id(output['doc'])}.json":
                issues.append(f"{name}: supplier document does not match filename")
                continue
            available_docs.add(_id(output["doc"]))
            for finding in output["findings"]:
                if _id(finding["doc"]) == _id(output["doc"]) and finding["requirement_id"] in mapping:
                    for gold_id in mapping[finding["requirement_id"]]:
                        grouped[(gold_id, _id(finding["doc"]))].append(finding)
    mapped_gold = {gold_id for ids in mapping.values() for gold_id in ids}
    observations, labelled = [], []
    compliant_total = compliant_cleared = 0
    for label in gold_find:
        if label["requirement"] not in mapped_gold or label["doc"] not in available_docs:
            continue
        rows = grouped[(label["requirement"], label["doc"])]
        verdict = "needs_human" if label["verdict"] == "unclear" else label["verdict"]
        correct = len(rows) == 1 and rows[0]["verdict"] == verdict
        labelled.append(correct)
        if label["verdict"] == "complies":
            compliant_total += 1
            if len(rows) == 1 and rows[0]["verdict"] == "complies":
                compliant_cleared += 1
        if len(rows) == 1:
            observations.append((rows[0]["confidence"], correct))
        for row in rows:
            # Dangerous: cleared as complies when the label says it is not met or needs a person.
            if label["verdict"] in {"deviates", "missing", "unclear"} and row["verdict"] == "complies":
                report["dangerous_errors"].append({"requirement": label["requirement"],
                    "doc": label["doc"], "gold": label["verdict"], "predicted": "complies"})
    findings_ready = (extract is not None and bool(gold_find)
                      and all(label["doc"] in available_docs for label in gold_find))
    if findings_ready and strict and not labelled:
        for key in ("A3", "A4", "T2"):
            metrics[key]["reason"] = "no matched labelled findings"
    elif findings_ready:
        count = len(report["dangerous_errors"])
        record_metric(metrics, "A4", count, count == 0)
        if labelled:
            accuracy = sum(labelled) / len(labelled)
            record_metric(metrics, "A3", accuracy, accuracy >= 0.9, count=len(labelled))
    table = report["reliability"] = reliability(observations)
    if findings_ready and observations:
        passed = table["uncalibrated"] or all(b["within_target"] is not False for b in table["buckets"])
        value = "uncalibrated" if table["uncalibrated"] else "calibrated" if passed else drift(table)
        record_metric(metrics, "T2", value, passed)
        if synthetic:
            # Documents we wrote are clean by construction, so their reliability table says
            # nothing about real documents. Shown, never scored: calibration needs real labels.
            metrics["T2"].update(status="not run",
                                 reason="synthetic set: calibration is scored on real labels only")
    if "V1" in metrics and gold_find and findings_ready:
        fraction = compliant_cleared / compliant_total if compliant_total else None
        record_metric(metrics, "V1", fraction, True, matched=compliant_cleared, total=compliant_total)
    if "V2" in metrics and outputs:
        count = len(review.review_items(steps_from_outputs(outputs)))
        record_metric(metrics, "V2", count, True)


def score_set(gold: Path, pred: Path, revisions: list[dict] | None = None) -> dict:
    """Grade one set, retaining counts and reasons behind every displayed metric."""
    metrics = metric_rows(METRICS)
    report = {"set": gold.name, "gold": gold.name, "pred": pred.name, "metrics": metrics,
              "issues": [], "dangerous_errors": [], "interfaces": [], "adversarial": [], "costs": {},
              "strict": {"metrics": metric_rows(MATCH_METRICS), "dangerous_errors": []}}

    audit = report["reverification"] = reverify(pred, gold)
    if audit["total"] or audit["failures"]:
        record_metric(metrics, "T1", audit["summary"], not audit["failures"], total=audit["total"], found=audit["found"])

    outputs = {}
    for path in sorted(pred.glob("*.json")):
        model = SubmittalResult if path.name.startswith("submittal_") else OUTPUTS.get(path.name)
        if model is None:
            continue
        try:
            raw = read_json(path)
            output = model.model_validate(raw).model_dump(by_alias=True)
            if model is ExtractResult and isinstance(raw, dict):
                # The production schema carries heading only. Saved extractions may also identify a clause.
                for recorded, requirement in zip(raw.get("requirements", []), output["requirements"]):
                    for field in SECTION_FIELDS[:-1]:
                        if isinstance(recorded.get(field), str):
                            requirement[field] = recorded[field]
            run = output["run"]
            if not all(math.isfinite(run[key]) and run[key] >= 0 for key in ("cost_usd", "seconds")):
                raise ValueError("cost and seconds must be finite and nonnegative")
            add_cost(report["costs"], run["tool"], run["cost_usd"] if run["cost_known"] else None,
                     run["seconds"])
            outputs[path.name] = output
            if output.get("error"):
                report["issues"].append(f"{path.name}: {output['error']}")
        except (OSError, ValueError, TypeError) as exc:
            report["issues"].append(f"{path.name}: prediction could not be read ({type(exc).__name__})")

    def usable(name: str) -> dict | None:
        output = outputs.get(name)
        return output if output and not output.get("error") else None

    try:
        metadata = read_json(gold / "set.json")
        if not isinstance(metadata, dict):
            raise TypeError("set.json must be an object")
        report["synthetic"] = gold.name.startswith("ours_")
        gold_req, gold_find = labels(gold, "requirements"), labels(gold, "findings")
        gold_changes = labels(gold, "changes")
        extract = usable("extract.json")
        spec_doc = metadata.get("spec", {}).get("doc")
        score_matching(report, gold_req, gold_find, extract, outputs, spec_doc,
                       report["synthetic"], report["issues"], strict=False)
        score_matching(report["strict"], gold_req, gold_find, extract, outputs, spec_doc,
                       report["synthetic"], [], strict=True)
        if gold_req and extract:
            predicted = extract["requirements"]
            report["scope_recall"] = recall_by_scope(
                gold_req, requirement_matches(gold_req, predicted, spec_doc, strict=False))
            report["strict"]["scope_recall"] = recall_by_scope(
                gold_req, requirement_matches(gold_req, predicted, spec_doc, strict=True))

        # A case citing documents describes a run: grade what the run produced. A case without
        # citations is a hand calculation of the rule itself (synthetic grader self-tests).
        interface_cases = labels(gold, "interfaces")
        predictions = predicted_interfaces(outputs)
        if any(case.get("citations") for case in interface_cases) and predictions is None:
            interface_cases = []
            metrics["A5"]["reason"] = "missing interfaces.json prediction"
        for case in interface_cases:
            try:
                row = interface_case(case)
                if case.get("citations"):
                    if not row["correct"]:
                        report["issues"].append(f"{case['id']}: interface label disagrees with the rule's own arithmetic")
                    row = interface_prediction(case, predictions)
                report["interfaces"].append(row)
            except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
                report["interfaces"].append({"id": case.get("id"), "correct": False, "reason": str(exc)})
        if report["interfaces"]:
            value = sum(c["correct"] for c in report["interfaces"]) / len(report["interfaces"])
            record_metric(metrics, "A5", value, value == 1)

        changes = usable("changes.json")
        if gold_changes and changes:
            def change_score(g: dict, p: dict) -> float:
                for key in ("old", "new"):
                    expected = docs.norm(g[f"{key}_contains"])
                    actual = docs.norm((p.get(key) or {}).get("text", ""))
                    if (expected and expected not in actual) or (not expected and actual):
                        return 0
                return 1

            change_matches = greedy(gold_changes, changes["changes"], change_score)
            recall = len(change_matches) / len(gold_changes)
            precision = len(change_matches) / len(changes["changes"]) if changes["changes"] else 0.0
            stale = stale_findings(labels(gold, "stale"), pred, outputs, revisions)
            passed = min(precision, recall) >= 0.9 and (stale["recall"] in (None, 1.0))
            record_metric(metrics, "A6", {"precision": precision, "recall": recall, **({"stale recall": stale["recall"]}
                          if stale["recall"] is not None else {})}, passed,
                   stale_finding_recall=stale["recall"], stale_precision=stale["precision"],
                   stale_reason=stale["reason"], stale_missed=stale["missed"])
        if (gold / "bids.json").exists() and usable("level.json"):
            bid_gold = read_json(gold / "bids.json")
            award = usable("level.json")["award"]
            correct = bool(award and award["state"] == bid_gold["expected_award"]
                           and award["bidder"] == bid_gold["expected_bidder"])
            record_metric(metrics, "A7", float(correct), correct)

        for case in labels(gold, "adversarial"):
            filename = (f"submittal_{case['doc']}.json" if case["tool"] == "check_submittal"
                        else TOOL_FILES.get(case["tool"]))
            output = outputs.get(filename)
            row = {"id": case["id"], "expect": case["expect"], "correct": None}
            if output is not None:
                try:
                    row["correct"] = adversarial_case(case, output, gold)
                except (KeyError, ValueError, TypeError) as exc:
                    row.update(correct=False, reason=str(exc))
            else:
                row["reason"] = f"missing or invalid prediction: {filename}"
            report["adversarial"].append(row)
        cases = report["adversarial"]
        if cases and all(c["correct"] is not None for c in cases):
            value = sum(c["correct"] for c in cases) / len(cases)
            record_metric(metrics, "T3", value, value == 1)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        report["issues"].append(f"gold labels could not be read ({type(exc).__name__})")
    if report["costs"]:
        record_metric(metrics, "B2", report["costs"], True)
    report["exit_code"] = int(bool(report["dangerous_errors"] or audit["failures"]))
    return report


def display(value: object) -> str:
    """Keep markdown cells compact and JSON values numeric."""
    if value is None:
        return "not run"
    if isinstance(value, float):
        return f"{value:.1%}"
    if isinstance(value, dict):
        return "; ".join(f"{key}: {display(item)}" for key, item in value.items())
    return str(value).replace("|", "\\|").replace("\n", " ")


def metric_table(metrics: dict) -> list[str]:
    lines = ["", "| ID | Outcome | Value | Target | PASS/FAIL/not run |", "|---|---|---|---|---|"]
    for row in metrics.values():
        value = "see per-tool costs" if row["id"] == "B2" and row["value"] is not None else display(row["value"])
        lines.append(f"| {row['id']} | {row['outcome']} | {value} | {row['target']} | {row['status']} |")
    return lines


def markdown(report: dict, *, strict: bool = False) -> str:
    """Render the outcome table, red lines, reliability counts and measured costs."""
    lines = [f"Set: {report['set']}" + (" (OURS synthetic self-test)" if report.get("synthetic") else "")]
    lines += metric_table(report["metrics"])
    for error in report["dangerous_errors"]:
        lines.append(f"- A4: {error['doc']} / {error['requirement']}: gold {error['gold']}, predicted complies")
    for problem in report["reverification"]["failures"]:
        lines.append(f"- T1: {problem['file']} {problem['location']}: {problem['reason']}")
    table = report.get("reliability", reliability([]))
    lines += ["", f"Reliability: {table['count']} labelled findings" + ("; uncalibrated (< 100)." if table["uncalibrated"] else "."),
              "", "| Confidence | Count | Accuracy | Mean confidence |", "|---|---|---|---|"]
    for bucket in table["buckets"]:
        lines.append(f"| {bucket['band']} | {bucket['count']} | {display(bucket['accuracy'])} | {display(bucket['mean_confidence'])} |")
    if report["costs"]:
        lines += cost_table(report["costs"])
    for case in report["interfaces"] + report["adversarial"]:
        if case["correct"] is not True:
            lines.append(f"- {case['id']}: {case.get('reason', 'result differs from gold')}")
    for issue in report["issues"]:
        lines.append(f"- Check with a person: {issue}")
    a6 = report["metrics"]["A6"]
    if a6.get("stale_finding_recall") is None:
        lines.append(f"\nA6 stale-finding recall: not run; {a6.get('stale_reason') or 'no change output'}.")
    else:
        lines.append(f"\nA6 stale-finding recall: {display(a6['stale_finding_recall'])}; "
                     f"flags that match a label: {display(a6['stale_precision'])}.")
        lines += [f"- A6 missed: {text}" for text in a6["stale_missed"]]
    scope = report.get("scope_recall")
    if scope:
        parts = [f"{tag} {display(row['recall'])}" for tag, row in scope.items()]
        lines.append("\nRequirement recall by scope: " + "; ".join(parts))
    if strict:
        lines += ["", "Strict requirement matching"] + metric_table(report["strict"]["metrics"])
        strict_scope = report["strict"].get("scope_recall")
        if strict_scope:
            parts = [f"{tag} {display(row['recall'])}" for tag, row in strict_scope.items()]
            lines.append("Strict recall by scope: " + "; ".join(parts))
    return "\n".join(lines)


def cost_table(costs: dict) -> list[str]:
    """Show monetary and elapsed measurements as numbers, never percentages."""
    lines = ["", "| Tool | Calls | USD | Seconds |", "|---|---|---|---|"]
    for tool, cost in costs.items():
        usd = f"{cost['cost_usd']:.6f}" if cost["cost_known"] else "unknown"
        lines.append(f"| {tool} | {cost['calls']} | {usd} | {cost['seconds']:.3f} |")
    return lines


def main(argv: list[str] | None = None) -> int:
    """Score a named set or all eligible sets; only A4/T1 trigger CI exit 1."""
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--gold", type=Path)
    group.add_argument("--all", action="store_true")
    parser.add_argument("--blind", action="store_true")
    parser.add_argument("--strict", action="store_true", help="also print the strict matching metrics")
    parser.add_argument("--pred", required=True, type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    root = Path(__file__).parent / "gold"
    candidates = [args.gold] if args.gold else sorted(path for path in root.iterdir() if path.is_dir())
    reports, skipped = [], []
    for gold in candidates:
        try:
            metadata = read_json(gold / "set.json")
            if not isinstance(metadata, dict) or not isinstance(metadata.get("blind"), bool):
                raise TypeError("set.json must explicitly declare blind as true or false")
        except (OSError, ValueError, TypeError) as exc:
            skipped.append(f"{gold.name}: not run; {exc}")
            continue
        if metadata["blind"] and not args.blind:
            skipped.append(f"{gold.name}: not run; blind set requires --blind")
            continue
        prediction = args.pred / gold.name if args.all else args.pred
        reports.append(score_set(gold, prediction))
    costs = {}
    for report in reports:
        for tool, measured in report["costs"].items():
            add_cost(costs, tool, measured["cost_usd"], measured["seconds"], measured["calls"])
    result = {"sets": reports, "skipped": skipped, "costs": costs,
              "exit_code": int(any(r["exit_code"] for r in reports))}
    for report in reports:
        print(markdown(report, strict=args.strict))
        print()
    for message in skipped:
        print(message)
    if not reports and not skipped:
        print("not run: no gold sets")
    if args.all and costs:
        print(f"Run totals: {args.pred}\n" + "\n".join(cost_table(costs)))
    if args.json:
        args.json.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
