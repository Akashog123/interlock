"""Shared document loading, page matching and normalization; DATA stays patchable.

Documents: PDF to page text, normalising, sentence splitting, running headers.

No AI model is called here. Every tool reads documents through `load`.
"""
from __future__ import annotations

import functools
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path, PureWindowsPath

from interlock import config as settings_config

DATA = settings_config.data_dir()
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


def _collapse_space(text: str, break_mark: str | None) -> str:
    """Collapse whitespace the way `norm` always has.

    A line break is one space. When `break_mark` is set, that space is the mark so a
    caller can see the line boundary. The default path is the plain collapse.
    """
    if break_mark is None:
        return re.sub(r"\s+", " ", text).strip()

    def repl(match: re.Match[str]) -> str:
        # CR, LF, form feed, vertical tab, NEL, line separator, paragraph separator.
        return break_mark if re.search(r"[\r\n\f\v\x85\u2028\u2029]", match.group(0)) else " "

    return re.sub(r"\s+", repl, text).strip(" \t\f\v" + break_mark)


def norm(s: str, *, lower: bool = True, break_mark: str | None = None) -> str:
    """Unify typography and whitespace; optionally keep case for printed SI prefixes.

    Other callers leave `break_mark` unset. Set it only to tell a former line break
    from an ordinary space; the words of the result stay the same.
    """
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace(" ", " ").replace("ﬁ", "fi").replace("ﬂ", "fl")
    s = re.sub(r"[‐-―−]", "-", s)
    s = dehyphen(s)
    s = _collapse_space(s, break_mark)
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


def _pdf_for(doc: str | Path) -> Path | None:
    """The PDF behind a doc id or path, or None when its text comes from a JSON page list."""
    p = doc_path(doc)
    if p.suffix.lower() == ".json":
        return None
    if p.suffix.lower() != ".pdf":
        if (DATA / "text" / f"{p.name}.pages.json").exists():
            return None
        p = DATA / "raw" / f"{p.name}.pdf"
    return p


def _write_json(path: Path, value: object) -> None:
    """Publish a cache file whole (temporary file, then rename), so concurrent loads stay safe."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False)
        try:
            os.replace(temporary, path)
        except PermissionError:
            # Windows can deny simultaneous replacements after another writer publishes.
            if not path.is_file():
                raise
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@functools.cache
def _tessdata(prefix: str | None) -> bool:
    """Whether the OCR engine has its English language file. Looked up once per TESSDATA_PREFIX value,
    because without the variable PyMuPDF asks an installed tesseract for its languages."""
    import pymupdf

    try:
        return bool(pymupdf.get_tessdata())
    except Exception:  # noqa: BLE001 - no engine means no OCR, the same as today
        return False


def ocr_enabled() -> bool:
    """OCR runs unless INTERLOCK_OCR=0, and only when the engine is installed."""
    return (settings_config.settings().get("INTERLOCK_OCR", "1") != "0"
            and _tessdata(os.environ.get("TESSDATA_PREFIX")))


def ocr_dpi(width: float, height: float) -> int:
    """Read at 300 dpi, lower for a large sheet so one page stays near 25 megapixels. 0 when even 72 dpi
    would pass that (a sheet over about 69 x 69 in): the page is not read and stays without text."""
    dpi = min(300, int(72 * math.sqrt(25e6 / max(width * height * 1.0, 1.0))))
    return dpi if dpi >= 72 else 0


def _ocr_limit() -> int:
    try:
        return max(0, int(settings_config.settings().get("INTERLOCK_OCR_MAX_PAGES", "60")))
    except ValueError:
        return 60


@functools.lru_cache(maxsize=256)
def _digest(path: str, mtime: float, size: int) -> str:
    return sha256(path)


def _ocr_path(pdf: Path) -> Path:
    # "ocr1" names the method and the page limit is part of the key, so raising the limit reads the pages a
    # smaller one skipped; the text-only cache stays valid for OCR-off runs.
    stat = pdf.stat()
    digest = _digest(str(pdf.resolve()), stat.st_mtime, stat.st_size)[:16]
    return DATA / "text" / f"{pdf.stem}.{digest}.ocr1-{_ocr_limit()}.json"


def _read_ocr(pdf: Path, pages: list[str]) -> dict:
    """OCR the pages that have an image and almost no text; every other page is left as printed.
    Limit: INTERLOCK_OCR_MAX_PAGES pages per document (default 60); later ones stay without text."""
    import pymupdf

    out = list(pages)
    words: dict[str, list] = {}
    dpis: dict[str, int] = {}
    with pymupdf.open(pdf) as document:
        for number in empty_pages(pages):
            if len(dpis) >= _ocr_limit():
                break
            page = document[number - 1]
            if not page.get_images():
                continue
            dpi = ocr_dpi(page.rect.width, page.rect.height)
            if not dpi:
                continue
            dpis[str(number)] = dpi
            textpage = page.get_textpage_ocr(full=True, dpi=dpi, language="eng")
            found = [[*w[:4], w[4]] for w in page.get_text("words", textpage=textpage)]
            if found:
                out[number - 1] = pages[number - 1] + "\n" + page.get_text(textpage=textpage)
                words[str(number)] = found
    return {"engine": "mupdf-tesseract", "dpi": dpis, "pages": out, "words": words}


def _ocr_record(pdf: Path, pages: list[str]) -> dict:
    cached = _ocr_path(pdf)
    if cached.exists():
        return json.loads(cached.read_text(encoding="utf-8"))
    record = _read_ocr(pdf, pages)
    if record["dpi"]:  # nothing to read (blank pages without an image): no file, the text stays as printed
        _write_json(cached, record)
    return record


def load(doc: str | Path, *, ocr: bool | None = None) -> list[str]:
    """Page texts for a doc id or a PDF/JSON path. Caches PDF text in data/text.
    With OCR on (default: ocr_enabled()), pages that are only an image are read by OCR."""
    p = _pdf_for(doc)
    if p is None:
        named = doc_path(doc)
        text = named if named.suffix.lower() == ".json" else DATA / "text" / f"{named.name}.pages.json"
        return json.loads(text.read_text(encoding="utf-8"))
    if not p.exists():
        raise FileNotFoundError(f"no document {doc!r} (looked for {p})")
    cached = DATA / "text" / f"{p.stem}.{sha256(p)[:16]}.pages.json"
    if cached.exists():
        pages = json.loads(cached.read_text(encoding="utf-8"))
    else:
        import pymupdf

        with pymupdf.open(p) as pdf:
            pages = [pg.get_text() for pg in pdf]
        _write_json(cached, pages)
    if not empty_pages(pages) or not (ocr_enabled() if ocr is None else ocr):
        return pages  # a PDF with a text layer on every page is never OCR'd
    return _ocr_record(p, pages)["pages"]


@functools.lru_cache(maxsize=64)
def _ocr_words(path: str, mtime: float) -> dict[int, list[list]]:
    words = json.loads(Path(path).read_text(encoding="utf-8"))["words"]
    return {int(n): w for n, w in words.items()}


def ocr_pages(doc: str | Path) -> dict[int, list[list]]:
    """{page: [[x0, y0, x1, y1, word], ...]} for the pages of a PDF whose text came from OCR.
    Empty for JSON page lists, documents never OCR'd, and whenever OCR is off."""
    try:
        pdf = _pdf_for(doc)
        if pdf is None or not pdf.is_file() or not ocr_enabled():
            return {}
        record = _ocr_path(pdf)
        return _ocr_words(str(record), record.stat().st_mtime) if record.is_file() else {}
    except (OSError, ValueError, KeyError):
        return {}


def empty_pages(pages: list[str]) -> list[int]:
    """1-based numbers of pages with no usable text layer."""
    return [n for n, t in enumerate(pages, 1) if len(t.strip()) < EMPTY_PAGE_CHARS]


def _line_key(line: str) -> str:
    return re.sub(r"\d+", "#", norm(line))


_CONTENT = re.compile(r"\b(?:shall|must|required|minimum|maximum|not less than|not more than)\b"
                      r"|\b(?:ul|ieee|nema|ansi|iec|astm|nfpa|csa|nec|icea|neta)\s*[a-z]?\s*\d")


def _carries_content(line: str) -> bool:
    """A line that states something checkable: an obligation, a standard, or a number with a unit.
    "SCCR: 65 kA" repeated on three pages is three ratings, not a page header."""
    from interlock import units  # units imports docs; a lazy import avoids the cycle

    text = norm(line)
    if _CONTENT.search(text):
        return True
    return any(q.unit is not None and (q.value is not None or q.low is not None) for q in units.parse(line))


def running_keys(pages: list[str], min_pages: int = 3, share: float = 0.5) -> set[str]:
    """Headers/footers: short lines that recur (digits masked) on at least min_pages pages and at
    least `share` of all pages, and that state nothing checkable. PDF text order does not keep them
    at the page edge, so position is not used; content is the guard instead (see _carries_content)."""
    count: dict[str, int] = {}
    for p in pages:
        for k in {_line_key(l) for l in p.splitlines() if 3 < len(l.strip()) < 100 and not _carries_content(l)}:
            count[k] = count.get(k, 0) + 1
    floor = max(min_pages, math.ceil(share * len(pages)))
    return {k for k, n in count.items() if n >= floor}


def running_lines(pages: list[str], keys: set[str]) -> list[tuple[int, str, int]]:
    """One (first page, example line, pages it was on) per removed header, so removal is visible."""
    found: dict[str, tuple[int, str, set[int]]] = {}
    for number, page in enumerate(pages, 1):
        for line in page.splitlines():
            key = _line_key(line)
            if key in keys:
                found.setdefault(key, (number, line.strip(), set()))[2].add(number)
    return [(first, example, len(on)) for first, example, on in found.values()]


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
        # Limit: <= 6 words and no closing punctuation = heading; tune if prose wraps that short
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
        if MARKER.fullmatch(s):
            marker = f"{marker} {s}".strip()
            continue
        if marker and s:
            s, marker = f"{marker} {s}", ""
        if len(s) >= min_len:
            res.append((page_of(o + lead), s))
    return res


MARKER = re.compile(r"(?:\(?[A-Za-z]{1,2}[.)]|\(?\d{1,3}[.)]|\d+(?:\.\d+)+|PART \d+)")


def quote_spans(quote: str, page_text: str) -> list[int]:
    """Start offsets in norm(page_text) where the quote occurs as whole tokens. A quote cropped out
    of a longer word or number does not count: "5.75 %" is not on a page that prints "15.75 %" or
    "-5.75 %", and "65 kA" is not in "165 kA" or in the range "25-65 kA"."""
    q, text = norm(quote), norm(page_text)
    if not q:
        return []
    starts = []
    for found in re.finditer(re.escape(q), text):
        before = text[found.start() - 1] if found.start() else ""
        after = text[found.end():found.end() + 2]
        if q[0].isalnum() and before.isalnum():
            continue  # starts inside a word or number
        if (q[0].isdigit() or q[0] == ".") and before and before in ".,-+":
            continue  # a sign, decimal point or range dash belongs to this number
        if q[-1].isalnum() and after[:1].isalnum():
            continue  # ends inside a word or number
        if q[-1].isdigit() and after[:1] in (".", ",") and after[1:2].isdigit():
            continue  # "5" is not "5.75" and "4" is not "4,000"
        starts.append(found.start())
    return starts


def on_page(quote: str, page_text: str) -> bool:
    return bool(quote_spans(quote, page_text))


def line_starts(page_text: str) -> list[int]:
    """Offset in norm(page_text) where each raw line begins, so a match can be tied to its line."""
    lines = page_text.split("\n")
    # norm() collapses each line break to one space; the "x" marks where the next line's text starts.
    return [0] + [len(norm("\n".join(lines[:i]) + "\nx")) - 1 for i in range(1, len(lines))]


# Compatibility for existing callers and tests.
_MARKER = MARKER
