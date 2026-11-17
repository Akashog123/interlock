"""Download the public test documents listed in data/sources.json and check them.

    python scripts/fetch_data.py            # fetch what is missing, verify hashes, extract text
    python scripts/fetch_data.py --check    # verify only, download nothing

The PDFs are public documents owned by their publishers. They are not stored in
this repository; this script fetches them from the original URLs and refuses any
file whose SHA-256 differs from the one recorded when we labelled it.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "data" / "sources.json"
RAW = ROOT / "data" / "raw"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url: str, dest: Path) -> None:
    tmp = dest.with_suffix(".part")
    req = urllib.request.Request(url, headers={"User-Agent": "interlock-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=600) as r, tmp.open("wb") as f:
        while block := r.read(1 << 20):
            f.write(block)
    tmp.replace(dest)


def main(check_only: bool) -> int:
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    RAW.mkdir(parents=True, exist_ok=True)
    bad = 0
    for s in sources:
        dest = RAW / f"{s['id']}.pdf"
        if not dest.exists() and not check_only:
            print(f"fetching {s['id']} ...", flush=True)
            try:
                fetch(s["url"], dest)
            except OSError as exc:
                print(f"  FAILED: {exc}")
                bad += 1
                continue
        if not dest.exists():
            print(f"MISSING  {s['id']}")
            bad += 1
            continue
        got = sha256(dest)
        if got != s["sha256"]:
            print(f"CHANGED  {s['id']}: sha256 {got[:12]} != recorded {s['sha256'][:12]} (publisher changed the file; labels may not match)")
            bad += 1
            continue
        if not check_only:
            sys.path.insert(0, str(ROOT / "src"))
            from interlock import docs  # noqa: PLC0415 - only needed after a download

            pages = docs.load(dest)
            print(f"ok       {s['id']}: {len(pages)} pages, {len(docs.empty_pages(pages))} without text")
        else:
            print(f"ok       {s['id']}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv))
