"""Documents: PDF to page text, normalising, sentence splitting, running headers.

No AI model is called here. Every tool reads documents through `load`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path, PureWindowsPath

DATA = Path(os.environ.get("INTERLOCK_DATA", "data"))
EMPTY_PAGE_CHARS = 50  # fewer characters than this = scanned or blank page


def doc_path(path: str | Path, windows: bool = os.name == "nt") -> Path:
    """Read saved Windows separators as directories on non-Windows servers."""
    return Path(path if windows else str(path).replace("\\", "/"))


def doc_name(path: str | Path) -> str:
    """Name a document independently of the platform that saved its path."""
    return PureWindowsPath(path).name


def doc_stem(path: str | Path) -> str:
    """Identify a document independently of the platform that saved its path."""
    return PureWindowsPath(path).stem


def foreign_absolute(path: str | Path, windows: bool = os.name == "nt") -> bool:
    """Reject Windows drive and UNC paths that a non-Windows host cannot resolve."""
    return not windows and bool(PureWindowsPath(path).drive)


def dehyphen(s: str) -> str:
    """Rejoin a word broken at a line end: 'trans-' + newline + 'former' -> 'transformer'."""
    return re.sub(r"(\w)-[ \t]*\n\s*([a-z])", r"\1\2", s)


def norm(s: str, *, lower: bool = True) -> str:
    """Unify typography and whitespace; optionally keep case for printed SI prefixes."""
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace(" ", " ").replace("ﬁ", "fi").replace("ﬂ", "fl")
    s = re.sub(r"[‐-―−]", "-", s)
    s = dehyphen(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s.lower() if lower else s


def negated(text: str, start: int) -> bool:
    """Check the clause before an offset in norm(text), preserving raw line boundaries."""
    first = 0
    for boundary in re.finditer(r"\.\s|[;:\r\n]", text):
        end = len(norm(text[:boundary.end()]))
        if end > start:
            break
        first = end
    clause = norm(text)[first:start]
    clause = re.sub(
        r"\b(?:not (?:be )?(?:less than|more than|to exceed|exceeding|exceed|greater than|lower than|"
        r"below|above|over|under)|no (?:less than|more than|greater than|lower than))\b",
        "", clause,
    )
    return bool(re.search(r"\b(?:not|no|without|never|except|excluding)\b|n't\b", clause))


def sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(doc: str | Path) -> list[str]:
    """Page texts for a doc id or a PDF/JSON path. Caches PDF text in data/text."""
    p = doc_path(doc)
    if p.suffix.lower() == ".json":
        return json.loads(p.read_text(encoding="utf-8"))
    if p.suffix.lower() != ".pdf":
        cached = DATA / "text" / f"{p.name}.pages.json"
        if cached.exists():
            return json.loads(cached.read_text(encoding="utf-8"))
        p = DATA / "raw" / f"{p.name}.pdf"
    if not p.exists():
        raise FileNotFoundError(f"no document {doc!r} (looked for {p})")
    cached = DATA / "text" / f"{p.stem}.{sha256(p)[:16]}.pages.json"
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    import pymupdf

    with pymupdf.open(p) as pdf:
        pages = [pg.get_text() for pg in pdf]
    cached.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cached.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(pages, stream, ensure_ascii=False)
        try:
            os.replace(temporary, cached)
        except PermissionError:
            # Windows can deny simultaneous replacements after another writer publishes.
            if not cached.is_file():
                raise
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return pages


def empty_pages(pages: list[str]) -> list[int]:
    """1-based numbers of pages with no usable text layer."""
    return [n for n, t in enumerate(pages, 1) if len(t.strip()) < EMPTY_PAGE_CHARS]


def _line_key(line: str) -> str:
    return re.sub(r"\d+", "#", norm(line))


def running_keys(pages: list[str], min_pages: int = 3) -> set[str]:
    """Headers/footers: short lines that recur (digits masked) on min_pages or more pages.
    PDF text order does not keep them at the page edge, so position is not used."""
    count: dict[str, int] = {}
    for p in pages:
        for k in {_line_key(l) for l in p.splitlines() if 3 < len(l.strip()) < 100}:
            count[k] = count.get(k, 0) + 1
    # ponytail: fixed floor of 3 pages, tuned on one document pair
    return {k for k, n in count.items() if n >= min_pages}


def strip_running(pages: list[str], keys: set[str]) -> list[str]:
    return ["\n".join(l for l in p.splitlines() if _line_key(l) not in keys) for p in pages]


_SPLIT = re.compile(
    r"(?<=[.;])\s+(?=[A-Z0-9\[(])"  # sentence end
    r"|(?<=:)[ \t]*\n\s*(?=[A-Z0-9\[(])"  # "the following:" at a line end; a colon mid-line is a label, not an end
    r"|\n\s*(?=(?:[A-Z]\.|\d+\.|[a-z]\.|\(\w\)|[-•▪])\s)"  # list item on a new line
    r"|\n\s*(?=[A-Z][\w/()%,&-]*(?: [\w/()%,&-]+){0,5}:\s)"  # a "Label: value" row on a new line (tables, data sheets)
    r"|\x1e\s*"  # end of a "Label: value" row (marked by _mark_rows)
)
_ROW = re.compile(r"(?m)^([ \t]*[A-Z][\w/()%,&-]*(?: [\w/()%,&-]+){0,5}:[ \t]+\S[^\n]*?)[ \t]*$")


def _mark_rows(page: str) -> str:
    """Mark where each "Label: value" line ends, so the row is one unit even when prose follows.
    Also end a short heading line ("Exceptions to specification") before the capitalised line
    under it, so a heading is not glued to the first sentence of its block."""
    page = _ROW.sub(lambda m: m.group(1) + "\x1e", page)
    lines = page.split("\n")
    for i, line in enumerate(lines[:-1]):
        text, nxt = line.strip(), next((x.strip() for x in lines[i + 1:] if x.strip()), "")
        # ponytail: <= 6 words and no closing punctuation = heading; tune if prose wraps that short
        if (text and not text.endswith(("\x1e", ".", ";", ":", ",")) and len(text.split()) <= 6
                and text[0].isupper() and nxt[:1].isupper()):
            lines[i] = line + "\x1e"
    return "\n".join(lines)


def sentences(pages: list[str], min_len: int = 20) -> list[tuple[int, str]]:
    """[(page, sentence)] over the whole document, so a sentence that straddles a
    page break is one sentence. Also splits at list items ("A. ", "1. ", "(a) ", bullets)."""
    text, starts = "", []
    for n, p in enumerate(pages, 1):
        starts.append((len(text), n))
        text += _mark_rows(dehyphen(p.rstrip())) + "\n"
    out, pos = [], 0
    for m in _SPLIT.finditer(text):
        out.append((pos, text[pos:m.start()]))
        pos = m.end()
    out.append((pos, text[pos:]))

    def page_of(offset: int) -> int:
        return max(n for start, n in starts if start <= offset)

    res = []
    marker = ""  # a bare list marker ("A.", "1.", "1.2", "(a)") belongs to the text after it
    for o, s in out:
        lead = len(s) - len(s.lstrip())
        s = re.sub(r"\s+", " ", s).strip()
        if _MARKER.fullmatch(s):
            marker = f"{marker} {s}".strip()
            continue
        if marker and s:
            s, marker = f"{marker} {s}", ""
        if len(s) >= min_len:
            res.append((page_of(o + lead), s))
    return res


_MARKER = re.compile(r"(?:\(?[A-Za-z]{1,2}[.)]|\(?\d{1,3}[.)]|\d+(?:\.\d+)+|PART \d+)")


def on_page(quote: str, page_text: str) -> bool:
    q = norm(quote)
    return bool(q) and q in norm(page_text)


if __name__ == "__main__":
    pg = ["Spec 26 12 19 - 1\nThe transformer shall be rated 500 kVA. Imped-\nance shall be 5.75 %.\nA. Provide a nameplate.",
          "Spec 26 12 19 - 2\nB. Windings shall be copper and the\n", "Spec 26 12 19 - 3\ntemperature rise 80 C. End of section here."]
    keys = running_keys(pg)
    body = strip_running(pg, keys)
    s = sentences(body)
    assert any("impedance shall be 5.75" in norm(x) for _, x in s), s
    assert (1, "A. Provide a nameplate.") in s, s  # marker kept with its text, not a unit of its own
    assert [x for _, x in sentences(["1.2 GENERAL\nA. The unit shall be rated 500 kVA.\nB.\n1."], min_len=1)] == \
        ["1.2 GENERAL", "A. The unit shall be rated 500 kVA."], "trailing markers dropped"
    assert any(p == 2 and "temperature rise 80 c" in norm(x) for p, x in s), s  # straddles page break
    assert on_page("Impedance shall be 5.75 %", pg[0]) and not on_page("rated 750 kVA", pg[0])
    assert empty_pages(["", "x" * 60]) == [1]
    sheet = [("Supplier A data sheet\nCapacity Rating: 3000 kVA\nPrimary Voltage: 13.8 kV delta\nImpedance: 6.50 percent\n"
             "Core and coil warranty shall be 5 years minimum.\nGuaranteed minimum impedance 6.25 percent\nLead time: 30 to 38 weeks")]
    rows = [x for _, x in sentences(sheet, min_len=1)]
    assert rows == ["Supplier A data sheet", "Capacity Rating: 3000 kVA", "Primary Voltage: 13.8 kV delta",
                    "Impedance: 6.50 percent", "Core and coil warranty shall be 5 years minimum.",
                    "Guaranteed minimum impedance 6.25 percent", "Lead time: 30 to 38 weeks"], rows  # a label keeps its value
    assert [x for _, x in sentences(["Provide the following:\nA. Nameplate.\nB. Lifting lugs."], min_len=1)] == \
        ["Provide the following:", "A. Nameplate.", "B. Lifting lugs."]
    print("docs self-check ok")
