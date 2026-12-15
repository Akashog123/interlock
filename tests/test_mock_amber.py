"""Exercise the bundled recording over real MCP stdio."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "examples" / "demo" / "project.json"


@pytest.mark.parametrize("explicit_cache", [False, True])
def test_mock_amber_replays_demo_without_model_credentials(tmp_path: Path, explicit_cache: bool) -> None:
    keys = {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"}
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("INTERLOCK_") and key not in keys}
    env["PYTHONIOENCODING"] = "utf-8"
    if explicit_cache:
        cache = MANIFEST.parent / "recorded_cache"
        metadata = json.loads((cache / "RECORDING.json").read_text(encoding="utf-8"))
        env.update(INTERLOCK_CACHE=str(cache), INTERLOCK_OFFLINE="1", INTERLOCK_PROVIDER=metadata["provider"],
                   INTERLOCK_MODEL=metadata["model"],
                   INTERLOCK_EFFORT=metadata["effort"])
    else:
        env["INTERLOCK_REASONING_EFFORT"] = "high"

    result = subprocess.run([sys.executable, str(ROOT / "mock_amber.py"), str(MANIFEST)],
                            cwd=tmp_path, env=env, capture_output=True, encoding="utf-8",
                            timeout=90, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    used_fallback = "Offline demo: model answers are replayed from the shipped recording" in result.stdout
    assert used_fallback is not explicit_cache
    assert "level_bids: award " in result.stdout
    assert "date_consequence:" in result.stdout
    assert not (tmp_path / "logs" / "llm.jsonl").exists()
