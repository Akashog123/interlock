"""Content-addressed page caches and shared clause negation rules."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from threading import Barrier

import pymupdf
import pytest
from test_service import tmp_path as scratch_path

from interlock import docs

tmp_path = scratch_path


@pytest.mark.parametrize("windows", [False, True])
def test_doc_path_separators(windows: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    saved = r"examples\demo\x.pdf"
    expected = saved if windows else "examples/demo/x.pdf"
    assert docs.doc_path(saved, windows=windows) == Path(expected)
    # Windows Path itself accepts backslashes, so also check with POSIX parsing.
    monkeypatch.setattr(docs, "Path", PurePosixPath)
    assert str(docs.doc_path(saved, windows=windows)) == expected


@pytest.mark.parametrize("path", [r"examples\demo\ours_bid_c.pdf", "examples/demo/ours_bid_c.pdf", "ours_bid_c"])
def test_document_identity(path: str) -> None:
    assert docs.doc_stem(path) == "ours_bid_c"
    assert docs.doc_name(path) == ("ours_bid_c" if path == "ours_bid_c" else "ours_bid_c.pdf")


@pytest.mark.parametrize("windows", [False, True])
@pytest.mark.parametrize("path", ["C:/x.pdf", r"C:\x.pdf", r"\\server\share\x.pdf", "//server/share/x.pdf"])
def test_foreign_absolute(path: str, windows: bool) -> None:
    assert docs.foreign_absolute(path, windows=windows) is (not windows)


@pytest.mark.parametrize("windows", [False, True])
def test_relative_path_is_not_foreign(windows: bool) -> None:
    assert not docs.foreign_absolute("examples/x.pdf", windows=windows)


def test_load_saved_backslashes_on_non_windows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(docs.doc_path, "__defaults__", (False,))
    path = tmp_path / "examples" / "ours_pages.json"
    path.parent.mkdir()
    path.write_text('["OURS page text"]', encoding="utf-8")
    assert docs.load(r"examples\ours_pages.json") == ["OURS page text"]


def pdf(path: Path, text: str) -> None:
    """Write a synthetic PDF with a real text layer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        document.save(path)


@pytest.mark.parametrize("reverse", [False, True])
def test_same_filename_different_bytes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reverse: bool) -> None:
    monkeypatch.setattr(docs, "DATA", tmp_path)
    paths = [tmp_path / folder / "spec.pdf" for folder in ("first", "second")]
    for path, text in zip(paths, ("Impedance 5.75 percent", "Impedance 8.00 percent")):
        pdf(path, text)
    for path in reversed(paths) if reverse else paths:
        assert docs.load(path) == ["Impedance " + ("5.75" if path == paths[0] else "8.00") + " percent\n"]
        cached = tmp_path / "text" / f"spec.{docs.sha256(path)[:16]}.pages.json"
        assert json.loads(cached.read_text(encoding="utf-8")) == docs.load(path)
    assert len(list((tmp_path / "text").glob("*.pages.json"))) == 2


def test_replaced_bytes_ignore_old_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(docs, "DATA", tmp_path)
    path = tmp_path / "spec.pdf"
    pdf(path, "Original rating 42 kA")
    assert "42" in docs.load(path)[0]
    path.unlink()
    pdf(path, "Replacement rating 65 kA")
    assert "65" in docs.load(path)[0]


def test_bare_id_keeps_lookup_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(docs, "DATA", tmp_path)
    pdf(tmp_path / "raw" / "ours.pdf", "Raw document text")
    assert docs.load("ours") == ["Raw document text\n"]
    legacy = tmp_path / "text" / "ours.pages.json"
    legacy.write_text('["Legacy document text"]', encoding="utf-8")
    assert docs.load("ours") == ["Legacy document text"]
    assert docs.load(tmp_path / "raw" / "ours.pdf") == ["Raw document text\n"]


def test_concurrent_cache_writes_are_atomic(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(docs, "DATA", tmp_path)
    path = tmp_path / "spec.pdf"
    pdf(path, "Concurrent document text")
    replace = docs.os.replace
    barrier = Barrier(3)

    def publish(source: Path, target: Path) -> None:
        assert source.parent == target.parent
        assert json.loads(source.read_text(encoding="utf-8")) == ["Concurrent document text\n"]
        assert not target.exists()
        barrier.wait(timeout=5)
        replace(source, target)

    monkeypatch.setattr(docs.os, "replace", publish)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(docs.load, [path] * 3))
    assert results == [["Concurrent document text\n"]] * 3
    assert docs.load(path) == results[0]
    assert not list((tmp_path / "text").glob("*.tmp"))


def test_cache_write_error_cleans_temporary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(docs, "DATA", tmp_path)
    path = tmp_path / "spec.pdf"
    pdf(path, "Document text")

    def interrupted(source: Path, target: Path) -> None:
        raise OSError("interrupted publication")

    monkeypatch.setattr(docs.os, "replace", interrupted)
    with pytest.raises(OSError, match="interrupted publication"):
        docs.load(path)
    assert not list((tmp_path / "text").iterdir())


def test_another_writer_published_during_replace(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(docs, "DATA", tmp_path)
    path = tmp_path / "spec.pdf"
    pdf(path, "Concurrent document text")
    replace = docs.os.replace

    def published(source: Path, target: Path) -> None:
        replace(source, target)
        raise PermissionError("another writer published")

    monkeypatch.setattr(docs.os, "replace", published)
    assert docs.load(path) == ["Concurrent document text\n"]
    assert docs.load(path) == ["Concurrent document text\n"]
    assert not list((tmp_path / "text").glob("*.tmp"))


@pytest.mark.parametrize("cue", ["not", "no", "without", "never", "except", "excluding", "isn't", "isn’t"])
def test_negation_cues(cue: str) -> None:
    text = f"The unit {cue} rated 65 kA"
    assert docs.negated(text, docs.norm(text).index("65"))


@pytest.mark.parametrize("comparison", [
    "not less than", "not more than", "not to exceed", "not exceeding", "not exceed", "not greater than",
    "not lower than", "not below", "not above", "not over", "not under", "no less than",
    "no more than", "no greater than", "no lower than", "not be less than",
])
def test_comparison_is_not_negation(comparison: str) -> None:
    text = f"Rated {comparison} 65 kA"
    assert not docs.negated(text, docs.norm(text).index("65"))


@pytest.mark.parametrize("boundary", [". ", ";", ":", "\n", "\r\n"])
def test_clause_boundary_stops_negation(boundary: str) -> None:
    text = f"Not the previous rating{boundary}Rated 65 kA"
    assert not docs.negated(text, docs.norm(text).index("65"))


def test_comparison_does_not_hide_another_negation() -> None:
    text = "Not rated not less than 65 kA"
    assert docs.negated(text, docs.norm(text).index("65"))
