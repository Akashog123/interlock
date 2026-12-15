"""Record the demo's model answers so anyone can replay it without a model or key.

    python scripts/record_demo.py [--note TEXT] [--commit SHA]   # fill (default): only misses go live
    python scripts/record_demo.py --dry-run                       # offline: report misses and unread answers
    python scripts/record_demo.py --clear                         # first recording (no RECORDING.json yet)
    python scripts/record_demo.py --clear --discard-committed-recording   # full re-record; never for a committed one

Fill (the default, K1 rev 3.2 R10) starts from the committed cache in examples/demo/recorded_cache.
A request that is already recorded replays its answer; only requests that miss go to the configured
model, which must be the model, effort and reasoning setting RECORDING.json names (they are part of
every cache key). Then:
1. an offline replay of examples/demo/project.json counts the model calls in its trace ("calls") and
   notes which answer files it read; every call must be cached, with no error and no skipped step the
   manifest names (equivalents, schedule, an offer's recovery_sub_* check), or nothing is pruned;
2. the answer files that replay did not read are pruned (by replay, never by file shape);
3. a second offline replay must again have every call cached and no error, or the pruned files go back
   (also when that replay raises); a fill does not start while runs/demo_record_pruned holds answers;
4. RECORDING.json keeps its original date and cost and gains an entry in "updates" (cost_usd null when
   the run's cost is unknown); "answers" stays the number of answer files.
--clear asks every request again, into a fresh folder (runs/demo_record_new) that replaces the cache only
after both replays pass. Unchanged requests can then come back worded differently (requirement ids shift,
findings move), so it is never used for a committed recording: with RECORDING.json present it refuses
unless --discard-committed-recording is also given.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

try:
    from scripts.replay_demo import recording_settings
except ImportError:  # run as `python scripts/record_demo.py`: scripts/ is on the path, the checkout is not
    from replay_demo import recording_settings  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "examples" / "demo" / "recorded_cache"
MANIFEST = ROOT / "examples" / "demo" / "project.json"
META = "RECORDING.json"
LIVE_OUT = "runs/demo_record"
CHECK_OUT = ROOT / "runs" / "demo_record_check"
HOLD = ROOT / "runs" / "demo_record_pruned"
STAGE = ROOT / "runs" / "demo_record_new"
LEGACY = {"updated": "date", "updated_answers": "answers", "update_cost_usd": "cost_usd", "update_note": "note"}
CLEAR_WARNING = ("WARNING: --clear records every request again into a fresh folder that replaces the cache "
                 "only if it passes. Requests that did not change can come back worded differently, which "
                 "moves requirement ids and findings. Never use it for a committed recording; fill (the "
                 "default) is the method for those.")
LIVE_CLI = "from interlock.server import cli; raise SystemExit(cli())"


@dataclass
class Replay:
    """One offline replay: model records in its trace, what went wrong, and the answer files it read."""
    calls: int
    errors: list[str] = field(default_factory=list)
    read: set[str] = field(default_factory=set)


def answer_files(cache: Path) -> set[str]:
    """Names of the recorded answers (every JSON file in the cache except the metadata)."""
    return {p.name for p in cache.glob("*.json") if p.name != META}


def migrate(meta: dict[str, Any], commit: str | None = None) -> dict[str, Any]:
    """Move the Gate 1 update fields into the first entry of "updates"; other keys keep their order."""
    meta = dict(meta)
    if any(key in meta for key in LEGACY):
        entry = {new: meta.pop(old, None) for old, new in LEGACY.items()}
        meta["updates"] = [{**entry, "commit": commit}, *meta.get("updates", [])]
    meta.setdefault("updates", [])
    return meta


@contextlib.contextmanager
def reads(cache: Path) -> Iterator[set[str]]:
    """Collect the names of the answer files read from `cache` while the block runs.
    The cache is read with Path.read_text (llm.py), so the hook sits on that call; a recorded answer
    that is read but no longer valid then misses, and the replay's trace reports that miss."""
    seen: set[str] = set()
    original = Path.read_text

    def tracked(self: Path, *args: Any, **kwargs: Any) -> str:
        text = original(self, *args, **kwargs)  # a missing answer raises here and is not counted as read
        if self.parent == cache and self.suffix == ".json" and self.name != META:
            seen.add(self.name)
        return text

    Path.read_text = tracked  # type: ignore[method-assign]
    try:
        yield seen
    finally:
        Path.read_text = original  # type: ignore[method-assign]


@contextlib.contextmanager
def environment(values: dict[str, str]) -> Iterator[None]:
    """Set environment variables for the block and restore the previous values after it."""
    saved = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def skipped_named(summary: Any, config: dict[str, Any]) -> list[str]:
    """Skipped steps for keys the manifest names. Their answers would go unread and be pruned, so each one
    is a problem: equivalents, schedule, and the recovery_sub_* checks of its offers."""
    problems = []
    for step in summary["steps"]:
        name = str(step.get("step") or "")
        if step.get("skipped") and ((name in ("equivalents", "schedule") and name in config)
                                    or (name.startswith("recovery_sub_") and config.get("offers"))):
            problems.append(f"{name}: skipped ({step['skipped']})")
    return problems


def replay(meta: dict[str, Any], cache: Path = CACHE, manifest: Path = MANIFEST, out: Path = CHECK_OUT) -> Replay:
    """Replay the manifest offline in this process, from the checkout root as `interlock run` would be."""
    sys.path.insert(0, str(ROOT / "src"))
    from interlock import service

    shutil.rmtree(out, ignore_errors=True)
    settings = {**recording_settings(cache, meta), "INTERLOCK_RUNS": str(out.parent)}
    with environment(settings), contextlib.chdir(ROOT), reads(cache) as seen:
        summary = service.run_project(manifest, out)
    trace = out / "trace.jsonl"
    records = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if trace.is_file() else []
    models = [r for r in records if r.get("kind") == "model"]
    tools = {r.get("run_id"): r.get("tool") for r in records if r.get("kind") == "tool"}
    errors = [f"run: {summary['error']}"] if summary["error"] else []
    errors += [f"{s['step']}: {s['error']}" for s in summary["steps"] if s.get("error")]
    errors += skipped_named(summary, json.loads(manifest.read_text(encoding="utf-8")))
    errors += [f"{tools.get(r.get('call_id'), 'model call')} (prompt {str(r.get('prompt_hash'))[:12]}): "
               f"{r.get('error') or 'not answered from the cache'}"
               for r in models if r.get("error") or not r.get("cached")]
    return Replay(len(models), errors, set(seen))


def live(meta: dict[str, Any], cache: Path = CACHE) -> tuple[int, float | None, float, str]:
    """Run the demo with the configured model, answering from `cache` first; return code, cost (None when
    unknown), seconds, tail. Only requests the cache does not hold reach the model; their valid answers are
    added to the cache. The checkout's own CLI runs under this interpreter, never an `interlock` on PATH."""
    path = os.pathsep.join(p for p in (str(ROOT / "src"), os.environ.get("PYTHONPATH")) if p)
    env = {**os.environ, **recording_settings(cache, meta), "INTERLOCK_OFFLINE": "0", "PYTHONPATH": path}
    shutil.rmtree(ROOT / LIVE_OUT, ignore_errors=True)
    run = subprocess.run([sys.executable, "-c", LIVE_CLI, "run", "examples/demo/project.json", "--out", LIVE_OUT],
                         cwd=ROOT, env=env, check=False, capture_output=True, text=True)
    if run.returncode:
        return run.returncode, 0.0, 0.0, run.stdout[-2000:] + run.stderr[-2000:]
    summary = json.loads((ROOT / LIVE_OUT / "summary.json").read_text(encoding="utf-8"))
    cost = float(summary["cost_usd"]) if summary.get("cost_known", True) else None
    return 0, cost, float(summary["seconds"]), ""


def configured() -> dict[str, str] | None:
    """The configured model identity, or None when no model or key is set."""
    sys.path.insert(0, str(ROOT / "src"))
    from interlock.llm import LLM

    with contextlib.chdir(ROOT):  # LLM reads .env from the working folder
        model = LLM()
    if not model.model or not model.api_key:
        return None
    return {"provider": model.provider, "model": model.model, "effort": model.effort,
            "reasoning_effort": model.reasoning or ""}


def identity(meta: dict[str, Any]) -> dict[str, str]:
    """The parts of a recording's metadata that go into every cache key."""
    return {"provider": meta["provider"], "model": meta["model"], "effort": meta["effort"],
            "reasoning_effort": meta.get("reasoning_effort") or ""}


def head() -> str | None:
    """The commit the requests were built from; "-dirty" when tracked files differ from it."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=ROOT, check=False).returncode
    except (OSError, subprocess.CalledProcessError):
        return None
    return sha + ("-dirty" if dirty else "") if sha else None


def held(hold: Path) -> bool:
    """True when `hold` still holds answers an earlier fill pruned and did not put back or discard."""
    return hold.is_dir() and any(hold.iterdir())


def prune(cache: Path, keep: set[str], hold: Path) -> list[str]:
    """Move every answer file not in `keep` from the cache to `hold`, so a failed check can put it back.
    A `hold` that still holds answers is never emptied: they may be the only copy."""
    if held(hold):
        raise FileExistsError(f"{hold} is not empty")
    names = sorted(answer_files(cache) - keep)
    if names:
        hold.mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.move(cache / name, hold / name)
    return names


def restore(hold: Path, cache: Path, names: list[str]) -> None:
    for name in names:
        shutil.move(hold / name, cache / name)


def swap(stage: Path, cache: Path) -> None:
    """Put a finished recording in place of the cache. The old cache moves aside first and is removed only
    after the new one is in place; if the move fails, it goes back."""
    old = cache.with_name(cache.name + ".old")
    if old.exists():
        raise FileExistsError(f"{old} exists")
    if cache.exists():
        cache.rename(old)
    try:
        shutil.move(stage, cache)
    except BaseException:
        if old.exists():
            shutil.rmtree(cache, ignore_errors=True)
            old.rename(cache)
        raise
    shutil.rmtree(old, ignore_errors=True)


def write_meta(cache: Path, meta: dict[str, Any]) -> None:
    (cache / META).write_text(json.dumps(meta, indent=1), encoding="utf-8")


def dry_run(cache: Path = CACHE, check: Callable[..., Replay] = replay) -> int:
    """Replay offline and report, changing nothing: 0 when every call is cached and every answer is read."""
    meta = json.loads((cache / META).read_text(encoding="utf-8"))
    result = check(meta, cache)
    unread = sorted(answer_files(cache) - result.read)
    print(f"Offline replay: {result.calls} model calls, {len(result.errors)} problems; "
          f"{len(answer_files(cache))} answer files, {len(unread)} not read.", flush=True)
    for error in result.errors:
        print(f"  would go live or fail: {error}", flush=True)
    for name in unread:
        print(f"  not read (pruned after a fill if still unread): {name}", flush=True)
    return 0 if not result.errors and not unread else 1


def main(argv: list[str] | None = None, *, run_live: Callable[..., tuple[int, float | None, float, str]] = live,
         check: Callable[..., Replay] = replay, cache: Path = CACHE, hold: Path = HOLD, stage: Path = STAGE) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--clear", action="store_true",
                      help="record every request again into a fresh folder (a first recording only)")
    mode.add_argument("--dry-run", action="store_true", help="replay offline and report; change nothing")
    parser.add_argument("--discard-committed-recording", action="store_true",
                        help="with --clear: replace a recording that has RECORDING.json (never a committed one)")
    parser.add_argument("--note", help="the update's note in RECORDING.json (default: counts)")
    parser.add_argument("--commit", help="the commit the fill was recorded on (default: HEAD, -dirty if changed)")
    args = parser.parse_args(argv)
    if args.discard_committed_recording and not args.clear:
        parser.error("--discard-committed-recording only goes with --clear")
    if args.dry_run:
        return dry_run(cache, check)

    if held(hold):
        print(f"{hold} still holds answers pruned by a fill that did not finish. Move them back into {cache} "
              "(or delete them once you know they are not needed) before recording again.")
        return 2
    if cache.with_name(cache.name + ".old").exists():
        print(f"{cache.with_name(cache.name + '.old')} is left from a --clear that did not finish; put it back as "
              f"{cache} or delete it before recording again.")
        return 2
    if args.clear and (cache / META).is_file() and not args.discard_committed_recording:
        print(f"--clear would replace the recording in {cache}, which has {META}. Fill (the default) is the method "
              "for a committed recording; to re-record it anyway, add --discard-committed-recording.")
        return 2
    model = configured()
    if model is None:
        print("No model configured. Set INTERLOCK_PROVIDER, INTERLOCK_MODEL and INTERLOCK_API_KEY first.")
        return 2
    commit = args.commit or head()
    if args.clear:
        print(CLEAR_WARNING, flush=True)
        shutil.rmtree(stage, ignore_errors=True)  # a fresh folder of this script's own; the cache is untouched
        stage.mkdir(parents=True)
        work = stage
        meta: dict[str, Any] = {**{k: v for k, v in model.items() if v}, "date": date.today().isoformat()}
    else:
        if not (cache / META).is_file():
            print(f"No recording to fill: {cache / META} is missing. A first recording needs --clear.")
            return 2
        work = cache
        meta = migrate(json.loads((cache / META).read_text(encoding="utf-8")))
        if identity(meta) != model:
            print(f"The configured model {model} is not the recording's {identity(meta)}. A fill must use the "
                  "recording's provider, model, effort and reasoning setting: they are part of every cache key.")
            return 2
    before = answer_files(work)
    code, cost, seconds, tail = run_live(meta, work)
    if code:
        print(tail, flush=True)
        return code

    first = check(meta, work)
    if first.errors:
        print(f"The offline replay after recording has {len(first.errors)} problems; nothing pruned and "
              f"{META} not updated:\n  " + "\n  ".join(first.errors), flush=True)
        return 3
    pruned = prune(work, first.read, hold)
    passed = False
    try:
        second = check(meta, work)
        passed = not second.errors and second.calls == first.calls and second.read == answer_files(work)
    finally:
        if not passed:  # a mismatch, or the replay raised: the pruned answers go back either way
            restore(hold, work, pruned)
    if not passed:
        print(f"The replay after pruning {len(pruned)} unread answers did not match the first one "
              f"({second.calls} calls against {first.calls}, problems: {second.errors}); the answers were put "
              f"back and {META} was not updated.", flush=True)
        return 3
    shutil.rmtree(hold, ignore_errors=True)

    after = answer_files(work)
    filled = len(after - before)
    meta["answers"], meta["calls"] = len(after), second.calls
    if args.clear:
        meta.update({"cost_usd": cost, "seconds": seconds, "updates": []})
    elif filled or pruned:
        meta["updates"].append({
            "date": date.today().isoformat(), "answers": filled, "cost_usd": cost,
            "note": args.note or (f"{filled} answers recorded live; {len(pruned)} answers no request read were "
                                  f"pruned; the other {len(after) - filled} replayed unchanged."),
            "commit": commit})
    else:
        print("Every request was already recorded and every answer was read: nothing to fill.", flush=True)
    meta = {**{k: meta[k] for k in meta if k != "updates"}, "updates": meta["updates"]}
    write_meta(work, meta)
    if args.clear:
        swap(work, cache)
    print(json.dumps(meta, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
