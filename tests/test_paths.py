"""Shared path boundaries retain distinct package and run name limits."""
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
