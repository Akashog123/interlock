"""Record the demo's model answers so anyone can replay it without a model or key.

    python scripts/record_demo.py

Needs a configured model (.env or environment). Clears examples/demo/recorded_cache, runs the
demo live with that folder as the answer cache, and writes RECORDING.json with the model
identity, date, cost and time. Re-record after changing prompts or extraction.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "examples" / "demo" / "recorded_cache"


def main() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from interlock.llm import LLM

    model = LLM()
    if not model.model or not model.api_key:
        print("No model configured. Set INTERLOCK_PROVIDER, INTERLOCK_MODEL and INTERLOCK_API_KEY first.")
        return 2
    shutil.rmtree(CACHE, ignore_errors=True)
    CACHE.mkdir(parents=True)
    env = {**os.environ, "INTERLOCK_CACHE": str(CACHE.relative_to(ROOT)), "INTERLOCK_OFFLINE": "0", "INTERLOCK_OCR": "0"}
    out = ROOT / "runs" / "demo_record"
    shutil.rmtree(out, ignore_errors=True)
    run = subprocess.run(["interlock", "run", "examples/demo/project.json", "--out", "runs/demo_record"],
                         cwd=ROOT, env=env, check=False, capture_output=True, text=True)
    if run.returncode:
        print(run.stdout[-2000:], run.stderr[-2000:])
        return run.returncode
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    meta = {"provider": model.provider, "model": model.model, "effort": model.effort,
            "date": date.today().isoformat(), "cost_usd": summary["cost_usd"], "seconds": summary["seconds"],
            "answers": len(list(CACHE.glob("*.json")))}
    (CACHE / "RECORDING.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(json.dumps(meta, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
