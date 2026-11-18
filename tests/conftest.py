"""Shared scratch directories that inherit the workspace Windows permissions."""
import shutil
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    """Avoid pytest's mode-0700 directories, unreadable under restricted Windows ACLs.
    The folder sits under the gitignored .cache/ and is removed after its test."""
    path = Path(__file__).resolve().parents[1] / ".cache" / "pytest" / uuid4().hex
    path.mkdir(parents=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)
