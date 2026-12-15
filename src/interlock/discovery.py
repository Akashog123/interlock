"""Equivalent candidates from a document library, decided in code one candidate at a time (K1 §1).

Pure code: no model client is imported here (tests/test_no_llm_import.py). The service reads each
candidate with check_submittal and check_interfaces; this module loads and resolves the library and
turns one candidate's own findings and screens into a state, its open rows and the reasons it is not
supported. A candidate is never compared with, or merged into, another candidate.
"""
from __future__ import annotations

import json
import stat
from collections import Counter
from pathlib import Path, PureWindowsPath

from pydantic import ValidationError

from interlock import config, docs, recovery
from interlock.paths import PACKAGE_NAME, InputError, input_roots, inside
from interlock.paths import folder as manifest_folder
from interlock.schema import (
    CONFIDENCE,
    NEEDS_HUMAN_BELOW,
    Cite,
    EquivalentCandidate,
    EquivalentState,
    Finding,
    InterfaceResult,
    InterfaceRun,
    LibraryEntry,
    Link,
    OpenRow,
    RecoveryOffer,
    SubmittalResult,
)

MAX_CANDIDATES = 12                       # r1 §4: about 56 s and USD 0.02 per candidate
MAX_LIBRARY_PDF = 100 * 1024 * 1024       # as api.MAX_UPLOAD (api.py:75)
MAX_LIBRARY_JSON = 1_000_000              # as paths.MAX_SIDE_FILE (K1 §3.5)
SAMPLE_MARK = "SAMPLE - not a real product"
MAX_ROWS = 25                             # as review.MAX_ITEMS: rows shown beyond the deciding ones
STATE_ORDER = {"supported": 0, "needs_human": 1, "falls_short": 2}
CHANGED = "file changed since the library was built"
NOT_A_CANDIDATE = "document is the incumbent's submittal, a revision of it, or the spec"
NO_INCUMBENT = ("incumbent not named: exclude_docs must list the incumbent's submittal and its revisions, "
                "so the incumbent cannot be offered as its own equivalent (the list is trusted: any listed document "
                "that is not the spec or a spec revision is taken as the incumbent)")
SPEC_SHARE = 0.5                          # a named document repeating this share of the spec's sentences is a spec revision


def _verified(cite: Cite | None) -> bool:
    return bool(cite and cite.verified and cite.doc.strip() and cite.quote.strip())


def _outside() -> InputError:
    return InputError("file outside allowed folders")


def _relative(text: str) -> Path | None:
    """A plain relative path with no drive, root or parent step, else None."""
    if PureWindowsPath(text).anchor or docs.foreign_absolute(text):
        return None
    path = docs.doc_path(text)
    if path.is_absolute() or path.anchor or not path.parts or any(part in (".", "..") for part in path.parts):
        return None
    return path


def resolve_dir(path: str | Path) -> Path:
    """The library folder, inside the configured roots or the manifest's folder.

    Same rule and texts as paths.resolve_dir (K1 §3.5, A3b); this copy goes when A3b lands on this branch."""
    if not isinstance(path, (str, Path)) or not str(path).strip():
        raise InputError("folder not found")
    # A UNC or device path is refused before anything opens it (resolving one on Windows contacts the host).
    if docs.foreign_absolute(path) or PureWindowsPath(str(path)).drive.startswith(("\\\\", "//")):
        raise _outside()
    candidate = docs.doc_path(path)
    if candidate.drive and not candidate.is_absolute():  # "C:lib" is relative to another drive's folder
        raise _outside()
    current = manifest_folder.get()
    try:
        resolved = (candidate if candidate.is_absolute() else (current or Path.cwd()) / candidate).resolve()
    except (OSError, ValueError):
        raise InputError("folder not found") from None
    if not inside(resolved, input_roots() + ([current] if current else [])):
        raise _outside()
    if not resolved.is_dir():
        raise InputError("folder not found")
    return resolved


def resolve_file(path: Path, suffixes: tuple[str, ...], max_bytes: int, within: Path) -> Path:
    """A regular file strictly beneath one folder after links are resolved, checked before it is read.

    Same texts as paths.resolve_file(..., within=) (K1 §3.5, A3b); this copy goes when A3b lands."""
    try:
        root = within.resolve()
        resolved = path.resolve()
    except (OSError, ValueError):
        raise InputError("file not found") from None
    if resolved == root or not resolved.is_relative_to(root):
        raise _outside()
    if path.suffix.lower() not in suffixes or resolved.suffix.lower() not in suffixes:
        raise InputError("file must be " + " or ".join(suffixes))
    try:
        info = resolved.stat()
    except (OSError, ValueError):
        raise InputError("file not found") from None
    if not stat.S_ISREG(info.st_mode):
        raise InputError("file not found")
    if info.st_size > max_bytes:
        raise InputError(f"file is larger than {max_bytes} bytes")
    return resolved


def load_library(folder: Path) -> list[LibraryEntry]:
    """Read library.json in a resolved folder. Any malformed entry refuses the whole library."""
    path = resolve_file(folder / "library.json", (".json",), MAX_LIBRARY_JSON, folder)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, ValueError):
        raise InputError("library.json is not UTF-8 JSON") from None
    rows = data.get("candidates") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise InputError("library.json needs a 'candidates' list")
    entries: list[LibraryEntry] = []
    seen: set[str] = set()
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise InputError(f"library entry {number} must be an object")
        try:
            entry = LibraryEntry.model_validate(row)
        except ValidationError as exc:
            fields = ", ".join(sorted({str(error["loc"][0]) for error in exc.errors() if error["loc"]}))
            raise InputError(f"library entry {number}: missing or invalid {fields or 'fields'}") from None
        if not PACKAGE_NAME.fullmatch(entry.id) or entry.id in (".", ".."):
            raise InputError(f"library entry {number}: bad id")
        if entry.id in seen:
            raise InputError(f"library entry {number}: id {entry.id} is repeated")
        seen.add(entry.id)
        if len(entry.sha256) != 64 or any(c not in "0123456789abcdef" for c in entry.sha256):
            raise InputError(f"library entry {entry.id}: sha256 must be 64 lowercase hex characters")
        if entry.doc.lower().endswith(".pdf"):
            if _relative(entry.doc) is None:
                raise InputError(f"library entry {entry.id}: doc must be a relative path inside the library folder")
        elif not PACKAGE_NAME.fullmatch(entry.doc) or entry.doc in (".", ".."):
            raise InputError(f"library entry {entry.id}: doc must be a .pdf path or a bare document id")
        entries.append(entry)
    return entries


def candidate_pdf(folder: Path, entry: LibraryEntry) -> Path:
    """The PDF to evaluate: beneath the library folder, or data/raw/<id>.pdf for a bare id (K1 §1.5).
    A bare id fails closed, with a plain reason, on a machine that does not hold data/raw."""
    if entry.doc.lower().endswith(".pdf"):
        relative = _relative(entry.doc)
        if relative is None:
            raise _outside()
        return resolve_file(folder / relative, (".pdf",), MAX_LIBRARY_PDF, folder)
    raw = (config.data_dir() / "raw").resolve()
    try:
        return resolve_file(raw / f"{entry.doc}.pdf", (".pdf",), MAX_LIBRARY_PDF, raw)
    except InputError as exc:
        if str(exc) != "file not found":
            raise
        raise InputError(f"{entry.doc}.pdf is not on this machine: real-library sheets are read from data/raw, "
                         "which is not committed") from None


def key(screen: InterfaceResult) -> str:
    """The shared screen key, 'rule:from->to' (recovery.py:54-55)."""
    return f"{screen.rule}:{screen.from_package}->{screen.to_package}"


def applicable(results: list[InterfaceResult], target: str, links: list[Link]) -> list[InterfaceResult]:
    """Screens whose pair is a declared link and where the target is one end or one of the inputs
    (parallel-source fault duty is named after the first source, interfaces.py:158,569-573)."""
    declared = {(link.from_package, link.to_package) for link in links}
    return [r for r in results if (r.from_package, r.to_package) in declared
            and (target in (r.from_package, r.to_package) or any(i.package == target for i in r.inputs))]


def unlinked(results: list[InterfaceResult], links: list[Link]) -> list[str]:
    """One line per screened pair that is not a declared link; these never block a candidate."""
    declared = {(link.from_package, link.to_package) for link in links}
    lines = [f"{r.from_package} -> {r.to_package}: no link declared, not screened"
             for r in results if (r.from_package, r.to_package) not in declared]
    return list(dict.fromkeys(lines))


def gate(finding_ids: list[str], screen_keys: list[str], findings: list[Finding],
         screens: list[InterfaceResult]) -> str:
    """recovery.substitute_gate (K1 §1.1). A3a extracts it at Gate 1; until that is merged here, the same
    rule and text come from recovery._substitute through an offer that carries only the two lists."""
    extracted = getattr(recovery, "substitute_gate", None)
    if callable(extracted):
        return str(extracted(finding_ids, screen_keys, findings, screens))
    offer = RecoveryOffer(item="candidate", kind="substitute", party="supplier", lead_time_weeks_min=0,
                          lead_time_weeks_max=0, lead_time_cite=Cite(doc="candidate", page=1, quote="candidate"),
                          substitute_findings=list(finding_ids), substitute_screens=list(screen_keys))
    return recovery._substitute(offer, findings, screens)


def _open(finding: Finding) -> bool:
    return (finding.verdict != "complies" or finding.confidence < NEEDS_HUMAN_BELOW
            or not _verified(finding.evidence))


def decides(state: str, confidence: float | None, cite: Cite | None) -> bool:
    """A deviation that rejects a candidate on its own: verified quote, at or above the hand-off threshold
    (K1 §1.4 precedence 2). The control harness uses the same predicate on returned rows."""
    return state == "deviates" and (confidence or 0) >= NEEDS_HUMAN_BELOW and _verified(cite)


def _deciding(finding: Finding) -> bool:
    return decides(finding.verdict, finding.confidence, finding.evidence)


def _finding_row(finding: Finding) -> OpenRow:
    ev = finding.evidence
    cite = None if ev is None else Cite(doc=ev.doc, page=ev.page, quote=ev.quote, verified=ev.verified)
    return OpenRow(kind="finding", ref=finding.requirement_id, state=finding.verdict, reason=finding.reason,
                   confidence=finding.confidence, cite=cite)


def _screen_row(screen: InterfaceResult, target: str) -> OpenRow:
    own = next((i.cite for i in screen.inputs if i.package == target), None)
    reason = "; ".join(screen.needs) or screen.calc or screen.action
    return OpenRow(kind="screen", ref=key(screen), state=screen.state, reason=reason,
                   confidence=screen.confidence, cite=own)


def unchecked_rows(checked: SubmittalResult) -> int:
    """Rows the reading did not complete (submittal.py:892, :1040)."""
    return (sum(f.reason.startswith("not checked:") for f in checked.findings)
            + any(note.startswith("package not checked:") for note in checked.needs_human))


def incumbent_docs(manifest: dict, package: str) -> list[str]:
    """The documents a manifest names for the incumbent: the package's submittal, its revisions, and the
    spec and its revisions. Pass them as exclude_docs (run_project, K1 §3.8), relative to the manifest folder."""
    found: list[object] = []
    spec = manifest.get("spec")
    if isinstance(spec, dict):
        found.append(spec.get("doc"))
    packages = manifest.get("packages")
    for item in packages if isinstance(packages, list) else []:
        if isinstance(item, dict) and item.get("name") == package:
            found.append(item.get("submittal"))
    changes = manifest.get("changes")
    for change in changes if isinstance(changes, list) else []:
        if isinstance(change, dict) and change.get("package") in (None, "", package):
            found += [change.get("old"), change.get("new")]
    return list(dict.fromkeys(doc for doc in found if isinstance(doc, str) and doc.strip()))


def spec_revision(pages: list[str], spec_pages: list[str]) -> bool:
    """A document that repeats at least SPEC_SHARE of the spec's sentences: a spec revision, never the incumbent.

    Measured on the spec's own sentences, not the package's requirement quotes: a submittal prints those
    (the demo t1 submittals hold 35-36 of 38), while it repeats under half of the whole spec (rev0 27 of 58
    sentences, spec rev1 57 of 58). A spec with no text layer gives no sentences and never matches."""
    spec = {docs.norm(s) for _, s in docs.sentences(spec_pages)}
    own = {docs.norm(s) for _, s in docs.sentences(pages)}
    return bool(spec) and len(spec & own) >= SPEC_SHARE * len(spec)


def unchecked(entry: LibraryEntry, doc: str, reason: str, page1: str = "") -> EquivalentCandidate:
    """A candidate that was not read: its file is missing, refused or changed. Never supported."""
    return EquivalentCandidate(id=entry.id, doc=docs.doc_name(doc), manufacturer=entry.manufacturer,
                               model=entry.model, sample=entry.sample or SAMPLE_MARK in page1,
                               state="needs_human", open_rows=0, blockers=[reason],
                               confidence=CONFIDENCE["award_needs_human"], error=reason)


def evaluate(entry: LibraryEntry, checked: SubmittalResult, interfaces: InterfaceRun | None,
             requirement_ids: list[str], target: str, links: list[Link], connected_names: set[str],
             page1: str, *, incumbent_named: bool = False) -> EquivalentCandidate:
    """Decide one candidate from its own check and its own screens only (K1 §1.4).

    incumbent_named: the caller listed the incumbent's own documents, and this candidate was compared
    with them. Without it the candidate is never supported: the incumbent could be offered as itself."""
    screens = applicable(interfaces.results, target, links) if interfaces is not None else []
    findings = checked.findings
    open_findings = [f for f in findings if _open(f)]
    open_screens = [s for s in screens if s.state != "PASS"]
    first = [_finding_row(f) for f in findings if f.verdict == "deviates"] + [_screen_row(s, target) for s in open_screens]
    rest = [_finding_row(f) for f in open_findings if f.verdict != "deviates"]
    rows = first + rest[:max(0, MAX_ROWS - len(first))]
    open_count = len(open_findings) + len(open_screens)
    skipped_rows = unchecked_rows(checked)
    keys = [key(s) for s in screens]
    reason = gate(requirement_ids, keys, findings, screens)

    blockers: list[str] = []
    if open_count:
        blockers.append(f"open rows: {open_count}")
    counts = Counter(f.requirement_id for f in findings)
    wanted = set(requirement_ids)
    missing = [rid for rid in requirement_ids if not counts[rid]]
    repeated = sorted(rid for rid, n in counts.items() if n > 1)
    extra = sorted(rid for rid in counts if rid not in wanted)
    if missing or repeated or extra or len(wanted) != len(requirement_ids):
        detail = "; ".join(part for part in (
            f"no finding for {', '.join(missing[:10])}" if missing else "",
            f"more than one finding for {', '.join(repeated[:10])}" if repeated else "",
            f"findings for unknown ids {', '.join(extra[:10])}" if extra else "",
            "requirement ids repeat" if len(wanted) != len(requirement_ids) else "") if part)
        blockers.append(f"findings do not cover every requirement exactly once ({detail})")
    if checked.error is not None:
        blockers.append(f"the check failed: {checked.error}")
    if checked.package is None:
        blockers.append("no package record: the candidate's ratings were not read")
    if checked.needs_human:
        blockers.append(f"notes for a person: {len(checked.needs_human)} (see warnings)")
    if skipped_rows:
        blockers.append(f"rows not checked: {skipped_rows}")
    named = [link for link in links if target in (link.from_package, link.to_package)]
    if not named:
        blockers.append(f"no declared link names {target}: nothing to screen it against")
    ends = [f"{link.from_package} -> {link.to_package}" for link in named
            if (link.to_package if link.from_package == target else link.from_package) not in connected_names]
    if ends:
        blockers.append(f"linked package not among the connected packages: {'; '.join(ends)}")
    if interfaces is not None and interfaces.error is not None:
        blockers.append(f"the interface screen failed: {interfaces.error}")
    if not incumbent_named:
        blockers.append(NO_INCUMBENT)
    if not screens:
        blockers.append("no applicable interface screen")
    elif any(s.state != "PASS" or s.needs for s in screens):
        blockers.append("applicable screens not all PASS with nothing needed: "
                        + ", ".join(key(s) for s in screens if s.state != "PASS" or s.needs))

    deciding = [f.confidence for f in findings if _deciding(f)] + [
        s.confidence for s in screens if s.state == "INVESTIGATE"]
    error = checked.error  # kept on the candidate: a check that failed after reading is never a clean pass
    state: EquivalentState
    if not findings:
        state, confidence = "needs_human", CONFIDENCE["award_needs_human"]
        error = checked.error or "the check returned no findings"
    elif deciding:
        state, confidence = "falls_short", max(deciding)
    elif not reason and not blockers:
        state, confidence = "supported", min([f.confidence for f in findings] + [s.confidence for s in screens])
    else:
        state, confidence = "needs_human", CONFIDENCE["award_needs_human"]
    return EquivalentCandidate(
        id=entry.id, doc=docs.doc_name(checked.doc), manufacturer=entry.manufacturer, model=entry.model,
        sample=entry.sample or SAMPLE_MARK in page1, state=state, open_rows=open_count,
        unchecked_rows=skipped_rows, rows=rows, gate=reason, blockers=blockers,
        warnings=[*checked.needs_human, *(need for s in screens for need in s.needs)],
        package=checked.package, screens=screens, confidence=confidence, error=error)


def rank(candidates: list[EquivalentCandidate]) -> list[EquivalentCandidate]:
    """supported, needs_human, falls_short; then fewer open rows; then id. 1 = best."""
    ordered = sorted(candidates, key=lambda c: (STATE_ORDER[c.state], c.open_rows, c.id))
    return [c.model_copy(update={"rank": n}) for n, c in enumerate(ordered, 1)]
