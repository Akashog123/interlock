"""Run the worktree's Python suite with writable Windows sandbox temp folders."""
from pathlib import Path
import os
import sys

import pytest

root = Path(__file__).resolve().parents[2]
os.chdir(root)
sys.path.insert(0, str(root / "src"))
temp = root / "ui" / ".pytest-compatible"
assert temp.resolve().parent == (root / "ui").resolve()

# Python 3.12's private-directory ACL excludes the sandbox's restricted token.
# Keep pytest's disposable folders accessible to the process that created them.
original_mkdir = os.mkdir


def sandbox_mkdir(path, mode=0o777, *, dir_fd=None):
    """Use the workspace ACL instead of a user-only ACL for test temp folders."""
    return original_mkdir(path, 0o777 if os.name == "nt" and mode == 0o700 else mode,
                          dir_fd=dir_fd)


os.mkdir = sandbox_mkdir
try:
    raise SystemExit(pytest.main(["-q", "-p", "no:cacheprovider",
                                 f"--basetemp={temp}", "--tb=short"]))
finally:
    os.mkdir = original_mkdir
