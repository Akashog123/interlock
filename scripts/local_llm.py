"""Run Ollama with everything inside this repository's .local-llm/ folder.

    uv run python scripts/local_llm.py serve            # starts the server on 127.0.0.1:11434 (Ctrl+C to stop)
    uv run python scripts/local_llm.py pull qwen3.5:9b  # any other ollama command, against that server

Binary, models, keys (~/.ollama), temp files and the server log all stay under .local-llm/, so deleting
that one folder removes every trace. The binary is looked up in .local-llm/ollama/, then on PATH.
Then point Interlock at it (see README, "Private deployment"):
    INTERLOCK_PROVIDER=openai INTERLOCK_BASE_URL=http://127.0.0.1:11434/v1 INTERLOCK_MODEL=qwen3.5:9b INTERLOCK_API_KEY=ollama
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parents[1] / ".local-llm"
CONTEXT = os.environ.get("OLLAMA_CONTEXT_LENGTH", "32768")  # largest recorded Interlock call is ~11k tokens


def binary() -> str:
    for name in ("ollama.exe", "ollama"):
        local = HOME / "ollama" / name
        if local.is_file():
            return str(local)
    found = shutil.which("ollama")
    if not found:
        sys.exit(f"ollama not found in {HOME / 'ollama'} or on PATH")
    return found


def environment() -> dict[str, str]:
    folders = {name: HOME / name for name in ("models", "home", "tmp", "logs")}
    for path in folders.values():
        path.mkdir(parents=True, exist_ok=True)
    home = str(folders["home"])
    return os.environ | {
        "OLLAMA_MODELS": str(folders["models"]),
        "OLLAMA_HOST": "127.0.0.1:11434",  # local only, never on the network
        "OLLAMA_CONTEXT_LENGTH": CONTEXT,  # Ollama's default is 4k on cards under 24 GB, too short
        "OLLAMA_FLASH_ATTENTION": "1",
        "OLLAMA_KV_CACHE_TYPE": "q8_0",  # halves context memory, per Ollama's docs
        "HOME": home, "USERPROFILE": home,  # keys and history in ~/.ollama land here
        "TMP": str(folders["tmp"]), "TEMP": str(folders["tmp"]), "TMPDIR": str(folders["tmp"]),
    }


def main(args: list[str]) -> int:
    if not args:
        print(__doc__)
        return 2
    env = environment()
    if args[0] == "serve":
        log = HOME / "logs" / "server.log"
        print(f"Ollama serving on http://127.0.0.1:11434, models in {env['OLLAMA_MODELS']}, log {log}")
        with log.open("a", encoding="utf-8") as out:
            return subprocess.call([binary(), "serve"], env=env, stdout=out, stderr=subprocess.STDOUT)
    return subprocess.call([binary(), *args], env=env)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
