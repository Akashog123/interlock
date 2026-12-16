"""Refresh the UI's reference run from the latest demo replay.

    uv run python scripts/replay_demo.py && uv run python scripts/refresh_fixture.py

Copies every runs/demo_replay/*.json step into ui/fixtures/demo_run (equivalents.json, schedule.json,
recovery_sub_*, and the rest) with this machine's folder removed from every path, and writes
ui/fixtures/demo_run/open_items.json and owners.json from interlock.review. The UI check (npm run check)
compares derive.reviewItems against the same files, so the Python and browser definitions of "needs a
person" and who owns each item cannot drift apart unnoticed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "runs" / "demo_replay"
TARGET = ROOT / "ui" / "fixtures" / "demo_run"


def main() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from interlock import review

    files = sorted(SOURCE.glob("*.json"))
    if not (SOURCE / "summary.json").is_file():
        print(f"No replay in {SOURCE}; run scripts/replay_demo.py first.")
        return 2
    prefix = json.dumps(str(ROOT) + ("\\" if "\\" in str(ROOT) else "/"))[1:-1]  # the folder as JSON escapes it
    steps = {}
    for path in files:
        text = path.read_text(encoding="utf-8").replace(prefix, "")
        steps[path.stem] = json.loads(text)
        (TARGET / path.name).write_text(text, encoding="utf-8")
    steps.pop("summary", None)
    items = review.review_items(steps)
    keys = sorted(item["key"] for item in items)
    # Same map tests/test_review.py and derive.test.ts compare against the shared file.
    owners = {item["key"]: item["owner"] for item in items}
    (TARGET / "open_items.json").write_text(json.dumps(keys, indent=1) + "\n", encoding="utf-8")
    (TARGET / "owners.json").write_text(json.dumps(owners, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    copied = sorted(path.name for path in files)
    print(f"{len(files)} files copied to {TARGET.relative_to(ROOT)}; {len(keys)} review items in open_items.json")
    print("copied:", ", ".join(copied))
    return 0


if __name__ == "__main__":
    sys.exit(main())
