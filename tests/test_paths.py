"""Shared path boundaries retain distinct package and run name limits."""
import os
import re
from pathlib import Path

import pytest
from test_service import tmp_path as tmp_path  # noqa: PLC0414

from interlock import paths, service


@pytest.mark.parametrize("name", ["..", ".", "a/b", "a" * 81])
def test_child_dir_rejects_bad_names(tmp_path, name):
    with pytest.raises(paths.InputError):
        paths.child_dir(tmp_path.resolve(), name)


def test_name_limits_and_single_context(tmp_path):
    assert paths.child_dir(tmp_path.resolve(), "a" * 80).name == "a" * 80
    assert paths.PACKAGE_NAME.fullmatch("a" * 40)
    assert not paths.PACKAGE_NAME.fullmatch("a" * 41)
    assert service._folder is paths.folder


# --- Side files (K1 §3.5) ---------------------------------------------------------------------------------------

def side_folder(tmp_path):
    folder = (tmp_path / "project").resolve()
    folder.mkdir()
    (folder / "plan.csv").write_text("activity,need_by,item\n", encoding="utf-8")
    (tmp_path / "outside.csv").write_text("activity,need_by,item\n", encoding="utf-8")
    return folder


def test_resolve_file_inside_one_folder(tmp_path):
    folder = side_folder(tmp_path)
    assert paths.resolve_file("plan.csv", (".csv",), within=folder) == folder / "plan.csv"
    assert paths.resolve_file(folder / "plan.csv", (".csv",), within=folder) == folder / "plan.csv"
    assert paths.resolve_file("./plan.csv", (".csv",), within=folder) == folder / "plan.csv"


@pytest.mark.parametrize("path,reason", [
    ("../outside.csv", "file outside allowed folders"),
    ("sub/../plan.csv", "file outside allowed folders"),      # any '..' is refused, even one that stays inside
    ("..\\outside.csv", "file outside allowed folders"),
    (".", "file outside allowed folders"),
    ("C:/Windows/win.ini", "file outside allowed folders"),
    ("C:plan.csv", "file outside allowed folders"),
    (r"\\server\share\plan.csv", "file outside allowed folders"),
    ("plan.txt", "file must be .csv"),
    ("missing.csv", "file not found"),
    ("nul\x00.csv", "file not found"),
    ("", "file not found"),
])
def test_resolve_file_refusals(tmp_path, path, reason):
    folder = side_folder(tmp_path)
    (folder / "plan.txt").write_text("x", encoding="utf-8")
    with pytest.raises(paths.InputError, match=f"^{re.escape(reason)}$"):
        paths.resolve_file(path, (".csv",), within=folder)


def test_resolve_file_absolute_outside_and_folder_itself(tmp_path):
    folder = side_folder(tmp_path)
    with pytest.raises(paths.InputError, match="outside"):
        paths.resolve_file(tmp_path / "outside.csv", (".csv",), within=folder)
    with pytest.raises(paths.InputError, match="outside"):
        paths.resolve_file(folder, (".csv",), within=folder)  # strictly beneath, never the folder itself


def test_resolve_file_needs_a_regular_file_within_the_size_limit(tmp_path):
    folder = side_folder(tmp_path)
    (folder / "dir.csv").mkdir()
    with pytest.raises(paths.InputError, match="^file not found$"):
        paths.resolve_file("dir.csv", (".csv",), within=folder)
    (folder / "big.csv").write_bytes(b"x" * 101)
    with pytest.raises(paths.InputError, match="^file is larger than 100 bytes$"):
        paths.resolve_file("big.csv", (".csv",), max_bytes=100, within=folder)
    assert paths.resolve_file("big.csv", (".csv",), max_bytes=101, within=folder).name == "big.csv"


def test_resolve_file_refuses_a_link_out_of_the_folder(tmp_path):
    folder = side_folder(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "plan.csv").write_text("x", encoding="utf-8")
    link = folder / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("cannot create a directory link here")
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    try:
        assert (link / "plan.csv").is_file()
        with pytest.raises(paths.InputError, match="outside"):
            paths.resolve_file("linked/plan.csv", (".csv",), within=folder)
    finally:
        os.rmdir(link) if os.name == "nt" else link.unlink()


def test_resolve_file_refuses_a_file_link_out_of_the_folder(tmp_path):
    folder = side_folder(tmp_path)
    try:
        (folder / "link.csv").symlink_to(tmp_path / "outside.csv")
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks need a privilege here; the junction test covers links")
    with pytest.raises(paths.InputError, match="outside"):
        paths.resolve_file("link.csv", (".csv",), within=folder)


def test_resolve_file_without_within_uses_the_allowed_and_manifest_roots(tmp_path, monkeypatch):
    folder = side_folder(tmp_path)
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", "")
    with pytest.raises(paths.InputError, match="outside"):
        paths.resolve_file(folder / "plan.csv", (".csv",))
    token = paths.folder.set(folder)
    try:
        assert paths.resolve_file("plan.csv", (".csv",)) == folder / "plan.csv"
        with pytest.raises(paths.InputError, match="outside"):
            paths.resolve_file("../outside.csv", (".csv",))
    finally:
        paths.folder.reset(token)


def test_resolve_dir(tmp_path, monkeypatch):
    folder = side_folder(tmp_path)
    monkeypatch.setenv("INTERLOCK_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(folder))
    assert paths.resolve_dir(folder) == folder
    with pytest.raises(paths.InputError, match="^folder not found$"):
        paths.resolve_dir(folder / "missing")
    with pytest.raises(paths.InputError, match="^folder not found$"):
        paths.resolve_dir(folder / "plan.csv")
    with pytest.raises(paths.InputError, match="outside"):
        paths.resolve_dir(tmp_path)


@pytest.mark.parametrize("path", [r"\\127.0.0.1\share\plan.csv", "//127.0.0.1/share/plan.csv", r"\\?\C:\plan.csv",
                                  r"\\.\pipe\plan.csv", r"\\?\UNC\127.0.0.1\share\plan.csv", r"\\.\C:\plan.csv"])
def test_unc_and_device_paths_are_refused_before_anything_resolves_them(tmp_path, monkeypatch, path):
    """On Windows, resolving \\\\host\\share opens it: an SMB connection (and an NTLM hash) would leave first."""
    folder = side_folder(tmp_path)
    monkeypatch.setenv("INTERLOCK_ALLOWED_DIRS", str(folder))

    def no_resolve(self, strict=False):
        pytest.fail(f"resolve() reached {self}")

    monkeypatch.setattr(Path, "resolve", no_resolve)
    for call in (lambda: paths.resolve_file(path, (".csv",), within=folder),
                 lambda: paths.resolve_file(path, (".csv",)),
                 lambda: paths.resolve_dir(path)):
        with pytest.raises(paths.InputError, match="^file outside allowed folders$"):
            call()


def test_an_absolute_path_outside_within_is_refused_before_it_is_resolved(tmp_path, monkeypatch):
    folder = side_folder(tmp_path)
    resolve = Path.resolve
    seen: list[Path] = []

    def spy(self, strict=False):
        seen.append(self)
        return resolve(self, strict)

    monkeypatch.setattr(Path, "resolve", spy)
    for path in (tmp_path / "outside.csv", str(tmp_path / "outside.csv"), "/elsewhere.csv", "\\elsewhere.csv"):
        seen.clear()
        with pytest.raises(paths.InputError, match="^file outside allowed folders$"):
            paths.resolve_file(path, (".csv",), within=folder)
        assert seen == [folder]  # only the trusted folder itself was resolved
    seen.clear()
    assert paths.resolve_file(folder / "plan.csv", (".csv",), within=folder) == folder / "plan.csv"
    assert seen == [folder, folder / "plan.csv"]
