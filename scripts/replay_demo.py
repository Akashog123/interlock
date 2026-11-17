"""Replay the bundled demo and print its offline scorecard.

Keep INTERLOCK_PROVIDER, INTERLOCK_MODEL and INTERLOCK_EFFORT identical to the
recording. Cache keys include these settings and document paths: the planner
must prepare a recording for the target checkout/container location.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = "examples/demo/recorded_cache"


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
    env = {**os.environ, "INTERLOCK_OFFLINE": "1", "INTERLOCK_CACHE": CACHE}
    try:
        result = subprocess.run(
            ["interlock", "run", "examples/demo/project.json", "--out", "runs/demo_replay"],
            cwd=ROOT, env=env, check=False,
        )
        if result.returncode:
            print(f"Demo run exited {result.returncode}; scorecard was not run.", flush=True)
            return result.returncode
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
