"""Replay the bundled demo and print its offline scorecard.

The model identity used for the recording (provider, model, effort) is read from
examples/demo/recorded_cache/RECORDING.json, because recorded answers are keyed on it.
Requests contain no machine paths, so the recording replays in any checkout or container.
A replay that needed an answer the recording does not have fails: fill the recording with
scripts/record_demo.py (only the missing answers go live) after changing prompts, extraction or documents.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = "examples/demo/recorded_cache"


def recording_settings(cache: str | Path, metadata: dict) -> dict[str, str]:
    """Set the offline cache, the model identity used in its keys, and OCR off: the recording
    was made from text layers only, so reading scanned pages would change what the model is sent."""
    return {"INTERLOCK_OFFLINE": "1", "INTERLOCK_CACHE": str(cache), "INTERLOCK_OCR": "0",
            "INTERLOCK_PROVIDER": metadata["provider"], "INTERLOCK_MODEL": metadata["model"],
            "INTERLOCK_EFFORT": metadata["effort"],
            "INTERLOCK_REASONING_EFFORT": metadata.get("reasoning_effort") or ""}


def banner(meta: dict) -> str:
    """Name the model, the first recording and every later fill (K1 R10: never a single date)."""
    updates = meta.get("updates") or []
    fills = ", with later fills listed in RECORDING.json" if updates else ""
    cost = meta.get("cost_usd")
    spent = f"cost USD {cost:.3f}" if cost is not None else "had an unknown cost"  # null: cost_known was false
    lines = [(f"Recording: {meta['provider']} / {meta['model']} (effort {meta['effort']}), recorded {meta['date']}"
              f"{fills}; the first recording {spent} in {meta['seconds']:.0f} s.")]
    lines += [f"  fill {u['date']}: {u['answers']} answers, "
              + (f"USD {u['cost_usd']:.3f}." if u.get("cost_usd") is not None else "cost unknown.") for u in updates]
    return "\n".join(lines)


def main() -> int:
    """Require the recording, run without model requests, then return the scorecard status."""
    print(
        "Offline demo: model answers are replayed from a recording made with the "
        "configured model. New documents need a model.",
        flush=True,
    )
    if not (ROOT / CACHE).is_dir():
        print(
            f"Recorded cache folder is missing: {CACHE}.\n"
            "To record it, configure a model and run the demo once with "
            f"INTERLOCK_CACHE={CACHE} and INTERLOCK_OFFLINE unset:\n"
            "interlock run examples/demo/project.json --out runs/demo\n"
            "Replay with the same provider, model and effort settings.",
            flush=True,
        )
        return 2
    meta_path = ROOT / CACHE / "RECORDING.json"
    if not meta_path.is_file():
        print(f"{meta_path.name} is missing in {CACHE}; re-record with scripts/record_demo.py.", flush=True)
        return 2
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    print(banner(meta), flush=True)
    env = {**os.environ, **recording_settings(CACHE, meta),
           # The installed CLI needs the repository-only grader for the per-run scorecard.
           "PYTHONPATH": str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    # Each replay starts from an empty folder (like record_demo), so no earlier output or proof is mixed in.
    shutil.rmtree(ROOT / "runs" / "demo_replay", ignore_errors=True)
    try:
        result = subprocess.run(
            ["interlock", "run", "examples/demo/project.json", "--out", "runs/demo_replay"],
            cwd=ROOT, env=env, check=False,
        )
        if result.returncode:
            print(f"Demo run exited {result.returncode}; scorecard was not run.", flush=True)
            return result.returncode
        stale = []
        for f in sorted((ROOT / "runs" / "demo_replay").glob("*.json")):
            text = f.read_text(encoding="utf-8")
            if "no model configured" in text or "offline cache miss" in text:
                stale.append(f.name)
        if stale:
            print("The recording is stale: these steps needed answers it does not have: "
                  + ", ".join(stale) + ". Fill the recording with scripts/record_demo.py.", flush=True)
            return 3
        return subprocess.run(
            [sys.executable, "eval/scorecard.py", "--gold", "eval/gold/ours_demo",
             "--pred", "runs/demo_replay"],
            cwd=ROOT, env=env, check=False,
        ).returncode
    except OSError:
        print("Could not launch demo or scorecard; install the project and activate its environment.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
