"""Deterministic document changes and the earlier checks they touch.

Callers use same_document and addendum_like before diffing, and return
needs_human for unrelated documents, empty text layers or instruction addenda.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from interlock.docs import norm, on_page, running_keys, sentences, strip_running
from interlock.schema import CONFIDENCE, Change, PackageRecord, PageText, Repoint
from interlock.units import parse_value

MODAL = re.compile(r"\b(shall|must|will|is to|are to|is required|are required|may not)\b", re.IGNORECASE)
MONTH = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b"
)


def _sentences(pages: list[str]) -> list[tuple[int, str]]:
    """Keep short table cells, joining a colon label to its value on that page."""
    result: list[tuple[int, str]] = []
    for page, text in sentences(pages, min_len=1):
        if result and result[-1][0] == page and result[-1][1].endswith(":"):
            result[-1] = (page, result[-1][1] + " " + text)
        else:
            result.append((page, text))
    return result


def _versions(
    old_pages: list[str], new_pages: list[str],
) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Strip the same running lines from both versions to avoid false changes."""
    keys = running_keys(old_pages) | running_keys(new_pages)
    return (_sentences(strip_running(old_pages, keys)),
            _sentences(strip_running(new_pages, keys)))


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _close(a: str, b: str, threshold: float = 0.6) -> bool:
    """ratio() >= threshold, after the two cheap upper bounds rule most pairs out.
    Keeps whole-document comparisons fast on 100+ page reissues."""
    m = SequenceMatcher(None, a, b, autojunk=False)
    return m.real_quick_ratio() >= threshold and m.quick_ratio() >= threshold and m.ratio() >= threshold


def same_document(old_pages: list[str], new_pages: list[str]) -> bool:
    """Require at least 30% of old sentences to have a 0.6-or-better match."""
    old, new = _versions(old_pages, new_pages)
    a, b = [norm(s) for _, s in old], [norm(s) for _, s in new]
    exact = set(b)
    matches = sum(x in exact or any(_close(x, y) for y in b) for x in a)
    return bool(a and b) and matches * 10 >= len(a) * 3


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", norm(text))


# A number with its decimal point and a sign that is not a dash between two numbers ("3-5").
_SIGNED = re.compile(r"(?:(?<![\w.])[+-])?\d+(?:[.,]\d+)*")


def _classify(old: str, new: str) -> str:
    """Retain the prototype's layout, numeric/date and wording classes. Only punctuation and spacing may
    differ in a layout change: 5.75 -> 57.5 or -5 -> 5 is a value change."""
    if _alnum(old) == _alnum(new) and _SIGNED.findall(norm(old)) == _SIGNED.findall(norm(new)):
        return "layout"
    a, b = (re.sub(r"\d", "", MONTH.sub("", norm(s))) for s in (old, new))
    return "value" if _alnum(a) == _alnum(b) else "wording"


def _change(old: PageText | None, new: PageText | None) -> Change:
    """Build schema output, preserving both source texts and changed words."""
    a, b = old.text if old else "", new.text if new else ""
    gone, came = [], []
    if old and new:
        aw, bw = a.split(), b.split()
        for tag, i1, i2, j1, j2 in SequenceMatcher(None, aw, bw, autojunk=False).get_opcodes():
            if tag != "equal":
                gone.extend(aw[i1:i2])
                came.extend(bw[j1:j2])
    return Change(
        type="modified" if old and new else "removed" if old else "added",
        class_=_classify(a, b) if old and new else "wording",
        requirement=bool(MODAL.search(a + " " + b)), old=old, new=new,
        removed_words=" ".join(gone), added_words=" ".join(came),
        confidence=CONFIDENCE["code_calc"],
    )


_LABEL = re.compile(r"([a-z][\w/()%,&-]*(?: [\w/()%,&-]+){0,5}):\s")  # on norm() text


def _pair(olds: list[int], news: list[int], a: list[str], b: list[str]) -> tuple[list[int], list[int]]:
    """Match one sentence, or a split/merge when its extra part has no better mate."""
    i = olds[0]
    best: tuple[list[int], list[int]] = ([i], [])
    score = 0.0
    # Two "Label: value" rows with the same label are one edited row, however different the values.
    label = _LABEL.match(a[i])
    if label:
        same = [j for j in news if (m := _LABEL.match(b[j])) and m.group(1) == label.group(1)]
        if len(same) == 1:
            return [i], same
    for j in news:
        value = _ratio(a[i], b[j])
        if value > score:
            score, best = value, ([i], [j])
        if j + 1 in news:
            value = _ratio(a[i], b[j] + " " + b[j + 1])
            other = max((_ratio(a[k], b[j + 1]) for k in olds if k != i), default=0)
            if value > score and value > other:
                score, best = value, ([i], [j, j + 1])
        if i + 1 in olds:
            value = _ratio(a[i] + " " + a[i + 1], b[j])
            other = max((_ratio(a[i + 1], b[k]) for k in news if k != j), default=0)
            if value > score and value > other:
                score, best = value, ([i, i + 1], [j])
    return best if score >= 0.6 else ([i], [])


def diff_versions(old_pages: list[str], new_pages: list[str]) -> list[Change]:
    """Diff sentences, coalescing splits/merges and suppressing unchanged moves."""
    old, new = _versions(old_pages, new_pages)
    a, b = [norm(s) for _, s in old], [norm(s) for _, s in new]
    changes: list[Change] = []

    def source(rows: list[tuple[int, str]], indices: list[int]) -> PageText | None:
        return (PageText(page=rows[indices[0]][0], text=" ".join(rows[k][1] for k in indices))
                if indices else None)

    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        olds, news = list(range(i1, i2)), list(range(j1, j2))
        unpaired = False
        while olds:
            oi, nj = _pair(olds, news, a, b)
            change = _change(source(old, oi), source(new, nj))
            if news and not nj:
                unpaired = True
                change.confidence = 0.60  # No clean old/new pair; below the human-review threshold.
            if not (len(oi) + len(nj) == 3 and change.class_ == "layout"):
                changes.append(change)
            for k in oi:
                olds.remove(k)
            for k in nj:
                news.remove(k)
        for j in news:
            change = _change(None, source(new, [j]))
            if unpaired:
                change.confidence = 0.60
            changes.append(change)

    text_a, text_b = norm(" ".join(old_pages)), norm(" ".join(new_pages))
    result = []
    for change in changes:
        if change.type == "removed" and change.old:
            text = norm(change.old.text)
            if text_a.count(text) > 0 and text_b.count(text) >= text_a.count(text):
                continue
        if change.type == "added" and change.new:
            text = norm(change.new.text)
            if text_b.count(text) > 0 and text_a.count(text) >= text_b.count(text):
                continue
        result.append(change)
    return result


def repoint(items: list[dict], old_pages: list[str], new_pages: list[str]) -> list[Repoint]:
    """Find old quotes again; exact evidence takes precedence over similarity."""
    result = []
    candidates = _sentences(new_pages)
    for item in items:
        page, quote = item["page"], item["quote"]
        point = Repoint(id=item["id"], old_page=page, new_page=None, status="removed",
                        confidence=CONFIDENCE["code_calc"])
        # A guessed old quote must not be upgraded into a valid reference.
        if not 1 <= page <= len(old_pages) or not on_page(quote, old_pages[page - 1]):
            result.append(point)
            continue
        hits = [p for p, text in enumerate(new_pages, 1) if on_page(quote, text)]
        if hits:
            point.new_page = min(hits, key=lambda p: (abs(p - page), p))
            point.status = "unchanged" if point.new_page == page else "moved"
        else:
            q = norm(quote)
            near = [(p, _ratio(q, norm(text)), text) for p, text in candidates if _close(q, norm(text))]
            if near:
                p, score, text = max(near, key=lambda x: (x[1], -abs(x[0] - page), -x[0]))
                if norm(quote) and score >= 0.6:
                    point.new_page, point.status = p, "stale"
                    point.confidence = 0.60  # Similarity alone does not establish a changed value.
                    before, after = parse_value(quote), parse_value(text)
                    if (_classify(quote, text) == "value" and before and after and before.dim
                            and before.unit == after.unit
                            and (before.value, before.low, before.high) != (after.value, after.low, after.high)):
                        point.confidence = CONFIDENCE["code_calc"]
        result.append(point)
    return result


def link_findings(changes: list[Change], items: list[dict]) -> list[Change]:
    """Link substantive edits to old quotes on the same or following page."""
    for change in changes:
        change.affected_findings = []
        if change.old is None or change.class_ == "layout":
            continue
        text = norm(change.old.text)
        for item in items:
            quote = norm(item["quote"])
            if (quote and 0 <= item["page"] - change.old.page <= 1
                    and (quote in text or text in quote)):
                change.affected_findings.append(item["id"])
    return changes


def changed_values(old: PackageRecord, new: PackageRecord) -> set[str]:
    """Compare values and units only; citation movement does not change a value."""
    def value(record: PackageRecord, name: str) -> tuple[float, str] | None:
        item = record.values.get(name)
        return (item.value, item.unit) if item is not None else None

    return {name for name in old.values.keys() | new.values.keys()
            if (name in old.values) != (name in new.values) or value(old, name) != value(new, name)}


def affected_rules(
    changed: dict[str, set[str]],
    rule_inputs: dict[str, dict[str, set[str]]],
    result_keys: list[tuple[str, str, str]],
    sources: dict[str, set[str]] | None = None,
) -> tuple[list[str], list[str]]:
    """Partition existing checks by changed inputs on every package they read. A check is keyed by
    its first source, but a fault screen with two transformers in parallel also reads the second:
    `sources` maps a check's key to all the source-side packages in its inputs."""
    rerun: list[str] = []
    untouched: list[str] = []
    for rule, from_package, to_package in result_keys:
        inputs = rule_inputs.get(rule)
        feeding = {from_package} | (sources or {}).get(f"{rule}:{from_package}->{to_package}", set())
        # Unknown dependency metadata cannot establish that a check is untouched.
        touched = inputs is None or bool(
            any(changed.get(name, set()) & inputs.get("from", set()) for name in feeding - {to_package})
            or changed.get(to_package, set()) & inputs.get("to", set())
        )
        (rerun if touched else untouched).append(f"{rule}:{from_package}->{to_package}")
    return rerun, untouched


def addendum_like(pages: list[str]) -> bool:
    """Flag short instruction addenda for a human rather than applying edits."""
    text = norm(" ".join(pages))
    return len(pages) < 15 and bool(re.search(r"\baddendum\b", text)) and bool(
        re.search(r"\b(is hereby|change|replace|delete|revise)\b", text)
    )
