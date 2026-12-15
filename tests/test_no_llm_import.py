"""Each deterministic tool must import without loading a model client."""
import subprocess
import sys

import pytest

FORBIDDEN = ("interlock.llm", "interlock.providers", "openai", "anthropic", "google.genai")


@pytest.mark.parametrize("module", [
    "leveling", "interfaces", "dates", "units", "recovery", "evidence", "changes", "reverify", "lead_time",
    "discovery",
])
def test_no_llm_import(module):
    output = subprocess.check_output(
        [sys.executable, "-c", f"import interlock.{module}, sys; print(*sys.modules, sep='\\n')"],
        text=True,
        timeout=60,
    )
    loaded = [name for name in output.splitlines()
              if any(name == root or name.startswith(root + ".") for root in FORBIDDEN)]
    assert not loaded
