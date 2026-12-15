"""record_demo.py fills, prunes by replay and appends updates; no test here reaches a model or the network.
The live run and the offline replay are stubbed, except in the prune test, which uses the real cache
code with a fake client (test_providers)."""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pytest
from test_service import tmp_path as scratch_path

from scripts import record_demo, replay_demo
from scripts.record_demo import Replay, answer_files

tmp_path = scratch_path
IDENTITY = {"provider": "openai", "model": "m", "effort": "medium", "reasoning_effort": ""}
TODAY = date.today().isoformat()


def recording(root: Path, **extra: object) -> Path:
    """A committed-looking cache: metadata plus two answers, one of which no request reads any more."""
    cache = root / "cache"
    cache.mkdir()
    meta = {"provider": "openai", "model": "m", "effort": "medium", "date": "2026-12-07", "cost_usd": 0.15,
            "seconds": 10.0, "answers": 2, "calls": 2, **extra}
    (cache / "RECORDING.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (cache / "kept.json").write_text('{"text": "kept"}', encoding="utf-8")
    (cache / "stale.json").write_text('{"text": "stale"}', encoding="utf-8")
    return cache


def needing(*names: str, calls: int = 3):
    """A replay stub: it reads the needed answers that exist and reports a miss for each one that does not."""
    needed = set(names)

    def check(meta: dict, cache: Path) -> Replay:
        have = answer_files(cache)
        return Replay(calls, [f"miss {n}" for n in sorted(needed - have)], needed & have)
    return check


def filling(*names: str, cost: float = 0.02):
    """A live-run stub that answers the given misses; it records what the cache held when it started."""
    seen: list[set[str]] = []

    def run(meta: dict, cache: Path) -> tuple[int, float, float, str]:
        seen.append(answer_files(cache))
        for name in names:
            (cache / name).write_text('{"text": "new"}', encoding="utf-8")
        return 0, cost, 5.0, ""
    run.seen = seen  # type: ignore[attr-defined]
    return run


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(record_demo, "configured", lambda: dict(IDENTITY))
    monkeypatch.setattr(record_demo, "head", lambda: "abc1234")


def meta_of(cache: Path) -> dict:
    return json.loads((cache / "RECORDING.json").read_text(encoding="utf-8"))


def test_committed_recording_keeps_its_first_date_and_lists_the_gate1_fill():
    meta = meta_of(record_demo.CACHE)
    assert not set(record_demo.LEGACY) & set(meta)
    assert (meta["date"], meta["cost_usd"]) == ("2026-12-07", 0.151786)
    first = meta["updates"][0]
    assert set(first) == {"date", "answers", "cost_usd", "note", "commit"}
    assert (first["date"], first["answers"], first["cost_usd"]) == ("2026-12-15", 6, 0.022979)
    assert first["note"].startswith("The 6 package-ratings answers were re-recorded live")
    assert all(set(u) == set(first) for u in meta["updates"])
    # Pruned by replay: every answer file is read at least once, so calls >= answers.
    assert meta["answers"] == len(answer_files(record_demo.CACHE)) and meta["calls"] >= meta["answers"]


def test_migrate_moves_gate1_fields_into_the_first_update_once():
    legacy = {"provider": "openai", "date": "2026-12-07", "cost_usd": 0.15, "updated": "2026-12-15",
              "updated_answers": 6, "update_cost_usd": 0.02, "update_note": "six"}
    meta = record_demo.migrate(legacy, commit="c9fb233")
    assert meta == {"provider": "openai", "date": "2026-12-07", "cost_usd": 0.15, "updates": [
        {"date": "2026-12-15", "answers": 6, "cost_usd": 0.02, "note": "six", "commit": "c9fb233"}]}
    assert record_demo.migrate(meta) == meta
    assert record_demo.migrate({"date": "x"}) == {"date": "x", "updates": []}


def test_fill_is_the_default_starts_from_the_cache_and_prunes_what_the_replay_does_not_read(tmp_path, model):
    cache = recording(tmp_path)
    live = filling("new.json")
    assert record_demo.main([], run_live=live, check=needing("kept.json", "new.json"), cache=cache,
                            hold=tmp_path / "hold") == 0
    assert live.seen == [{"kept.json", "stale.json"}]  # nothing was cleared before the live run
    assert answer_files(cache) == {"kept.json", "new.json"}
    assert (cache / "kept.json").read_text(encoding="utf-8") == '{"text": "kept"}'
    assert not (tmp_path / "hold").exists()
    meta = meta_of(cache)
    assert (meta["date"], meta["cost_usd"], meta["seconds"]) == ("2026-12-07", 0.15, 10.0)
    assert (meta["answers"], meta["calls"]) == (2, 3)
    assert meta["updates"] == [{"date": TODAY, "answers": 1, "cost_usd": 0.02, "commit": "abc1234", "note":
                                "1 answers recorded live; 1 answers no request read were pruned; "
                                "the other 1 replayed unchanged."}]
    assert list(meta)[-1] == "updates"


def test_fill_migrates_gate1_fields_and_appends_after_them(tmp_path, model):
    cache = recording(tmp_path, updated="2026-12-15", updated_answers=6, update_cost_usd=0.02, update_note="six")
    assert record_demo.main(["--note", "MSB-1 ground-fault line", "--commit", "def5678"], run_live=filling("new.json"),
                            check=needing("kept.json", "new.json"), cache=cache, hold=tmp_path / "hold") == 0
    updates = meta_of(cache)["updates"]
    assert [u["date"] for u in updates] == ["2026-12-15", TODAY]
    assert updates[0]["note"] == "six" and updates[0]["commit"] is None
    assert (updates[1]["note"], updates[1]["commit"]) == ("MSB-1 ground-fault line", "def5678")
    assert not set(record_demo.LEGACY) & set(meta_of(cache))


def test_a_replay_that_still_misses_prunes_nothing_and_keeps_the_metadata(tmp_path, model, capsys):
    cache = recording(tmp_path)
    before = (cache / "RECORDING.json").read_bytes()
    assert record_demo.main([], run_live=filling("new.json"), check=needing("kept.json", "new.json", "lost.json"),
                            cache=cache, hold=tmp_path / "hold") == 3
    assert answer_files(cache) == {"kept.json", "stale.json", "new.json"}
    assert (cache / "RECORDING.json").read_bytes() == before
    assert "miss lost.json" in capsys.readouterr().out


def test_a_failed_check_after_pruning_puts_the_answers_back(tmp_path, model):
    cache = recording(tmp_path)
    before = (cache / "RECORDING.json").read_bytes()
    replies = iter([Replay(3, [], {"kept.json", "new.json"}), Replay(3, ["offline cache miss"], {"kept.json"})])
    assert record_demo.main([], run_live=filling("new.json"), check=lambda meta, cache: next(replies),
                            cache=cache, hold=tmp_path / "hold") == 3
    assert answer_files(cache) == {"kept.json", "stale.json", "new.json"}
    assert (cache / "stale.json").read_text(encoding="utf-8") == '{"text": "stale"}'
    assert (cache / "RECORDING.json").read_bytes() == before


def test_a_check_with_a_different_call_count_also_restores(tmp_path, model):
    cache = recording(tmp_path)
    replies = iter([Replay(3, [], {"kept.json"}), Replay(2, [], {"kept.json"})])
    assert record_demo.main([], run_live=filling(), check=lambda meta, cache: next(replies), cache=cache,
                            hold=tmp_path / "hold") == 3
    assert answer_files(cache) == {"kept.json", "stale.json"}


def test_a_second_check_that_raises_still_puts_the_answers_back(tmp_path, model):
    cache = recording(tmp_path)
    before = (cache / "RECORDING.json").read_bytes()
    replies = iter([Replay(3, [], {"kept.json", "new.json"}), None])

    def check(meta: dict, cache: Path) -> Replay:
        reply = next(replies)
        if reply is None:
            raise RuntimeError("replay crashed")
        return reply
    with pytest.raises(RuntimeError):
        record_demo.main([], run_live=filling("new.json"), check=check, cache=cache, hold=tmp_path / "hold")
    assert answer_files(cache) == {"kept.json", "stale.json", "new.json"}
    assert (cache / "RECORDING.json").read_bytes() == before
    assert not record_demo.held(tmp_path / "hold")


def test_a_fill_does_not_start_while_the_hold_folder_holds_answers(tmp_path, model, capsys):
    cache = recording(tmp_path)
    hold = tmp_path / "hold"
    hold.mkdir()
    (hold / "orphan.json").write_text('{"text": "only copy"}', encoding="utf-8")
    live = filling("new.json")
    for argv in ([], ["--clear", "--discard-committed-recording"]):
        assert record_demo.main(argv, run_live=live, check=needing("kept.json"), cache=cache, hold=hold,
                                stage=tmp_path / "stage") == 2
    assert live.seen == [] and "still holds answers" in capsys.readouterr().out
    with pytest.raises(FileExistsError):
        record_demo.prune(cache, {"kept.json"}, hold)
    assert (hold / "orphan.json").is_file() and answer_files(cache) == {"kept.json", "stale.json"}


def test_skipped_steps_count_only_for_keys_the_manifest_names():
    summary = {"steps": [{"step": "equivalents", "tool": "find_equivalents", "skipped": "no requirements"},
                         {"step": "schedule", "tool": "run_project", "skipped": "unreadable"},
                         {"step": "recovery_sub_1_check", "tool": "check_submittal", "skipped": "identity"},
                         {"step": "routing", "tool": "run_project", "skipped": "no routing"},
                         {"step": "level", "tool": "level_bids", "error": "x"}]}
    named = {"equivalents": {"package": "t1"}, "schedule": "s.csv", "offers": [{"item": "t1"}]}
    assert record_demo.skipped_named(summary, named) == [
        "equivalents: skipped (no requirements)", "schedule: skipped (unreadable)",
        "recovery_sub_1_check: skipped (identity)"]
    assert record_demo.skipped_named(summary, {"schedule": "s.csv"}) == ["schedule: skipped (unreadable)"]
    assert record_demo.skipped_named(summary, {}) == []


def test_a_skipped_named_step_fails_the_fill_and_prunes_nothing(tmp_path, model, monkeypatch):
    """The real replay() with run_project stubbed: a skipped equivalents step leaves its answers unread."""
    from interlock import service

    manifest = tmp_path / "project.json"
    manifest.write_text(json.dumps({"equivalents": {"package": "t1", "library": "library"}}), encoding="utf-8")
    skipped = {"error": None, "steps": [{"step": "equivalents", "tool": "find_equivalents",
                                         "skipped": "no requirements for package t1"}]}
    monkeypatch.setattr(service, "run_project", lambda manifest, out: skipped)
    result = record_demo.replay(dict(IDENTITY), tmp_path / "cache", manifest, tmp_path / "check")
    assert result.errors == ["equivalents: skipped (no requirements for package t1)"]
    cache = recording(tmp_path)
    before = (cache / "RECORDING.json").read_bytes()
    assert record_demo.main([], run_live=filling(), cache=cache, hold=tmp_path / "hold",
                            check=lambda meta, cache: record_demo.replay(meta, cache, manifest, tmp_path / "check")) == 3
    assert answer_files(cache) == {"kept.json", "stale.json"}
    assert (cache / "RECORDING.json").read_bytes() == before


def test_an_unknown_cost_is_stored_as_null_and_the_banner_says_so(tmp_path, model):
    cache = recording(tmp_path)

    def run(meta: dict, cache: Path) -> tuple[int, float | None, float, str]:
        (cache / "new.json").write_text('{"text": "new"}', encoding="utf-8")
        return 0, None, 5.0, ""
    assert record_demo.main([], run_live=run, check=needing("kept.json", "new.json"), cache=cache,
                            hold=tmp_path / "hold") == 0
    meta = meta_of(cache)
    assert meta["updates"][-1]["cost_usd"] is None and meta["cost_usd"] == 0.15
    assert f"fill {TODAY}: 1 answers, cost unknown." in replay_demo.banner(meta)
    assert "the first recording had an unknown cost" in replay_demo.banner({**meta, "cost_usd": None})


def test_live_runs_the_checkouts_cli_under_this_interpreter_and_reports_unknown_cost(tmp_path, monkeypatch):
    """No process starts: subprocess.run is stubbed and writes the summary a run would."""
    import subprocess
    import sys

    monkeypatch.setattr(record_demo, "ROOT", tmp_path)
    seen: list[dict] = []

    def fake(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append({"argv": argv, **kwargs})
        out = tmp_path / record_demo.LIVE_OUT
        out.mkdir(parents=True)
        (out / "summary.json").write_text(json.dumps({"cost_usd": 0.0, "cost_known": known, "seconds": 2.0}),
                                          encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(record_demo.subprocess, "run", fake)
    known = False
    assert record_demo.live(dict(IDENTITY), tmp_path / "cache") == (0, None, 2.0, "")
    known = True
    assert record_demo.live(dict(IDENTITY), tmp_path / "cache") == (0, 0.0, 2.0, "")
    call = seen[0]
    assert call["argv"] == [sys.executable, "-c", record_demo.LIVE_CLI, "run", "examples/demo/project.json",
                            "--out", record_demo.LIVE_OUT]
    assert call["cwd"] == tmp_path
    env = call["env"]
    assert isinstance(env, dict) and env["INTERLOCK_OFFLINE"] == "0"
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(tmp_path / "src")
    assert "from interlock.server import cli" in record_demo.LIVE_CLI


def test_configured_reads_the_checkouts_env_file_from_any_working_folder(tmp_path, monkeypatch):
    for key in ("INTERLOCK_PROVIDER", "INTERLOCK_MODEL", "INTERLOCK_API_KEY", "INTERLOCK_EFFORT",
                "INTERLOCK_REASONING_EFFORT", "INTERLOCK_PRIVATE", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".env").write_text("INTERLOCK_PROVIDER=openai\nINTERLOCK_MODEL=from-env\nINTERLOCK_API_KEY=sk-test\n",
                               encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.setattr(record_demo, "ROOT", root)
    monkeypatch.chdir(elsewhere)
    assert record_demo.configured() == {"provider": "openai", "model": "from-env", "effort": "medium",
                                        "reasoning_effort": ""}
    assert Path.cwd() == elsewhere


def test_nothing_to_fill_adds_no_update_but_records_the_call_count(tmp_path, model, capsys):
    cache = recording(tmp_path, updates=[{"date": "2026-12-15", "answers": 6, "cost_usd": 0.02, "note": "six",
                                          "commit": "c9fb233"}])
    assert record_demo.main([], run_live=filling(cost=0.0), check=needing("kept.json", "stale.json", calls=4),
                            cache=cache, hold=tmp_path / "hold") == 0
    meta = meta_of(cache)
    assert len(meta["updates"]) == 1 and (meta["answers"], meta["calls"]) == (2, 4)
    assert "nothing to fill" in capsys.readouterr().out


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_clear_refuses_a_recording_with_metadata_unless_the_discard_flag_is_given(tmp_path, model, capsys):
    cache = recording(tmp_path)
    before = snapshot(cache)
    live = filling("new.json")
    assert record_demo.main(["--clear"], run_live=live, check=needing("new.json"), cache=cache,
                            hold=tmp_path / "hold", stage=tmp_path / "stage") == 2
    assert live.seen == [] and snapshot(cache) == before and not (tmp_path / "stage").exists()
    assert "--discard-committed-recording" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        record_demo.main(["--discard-committed-recording"], cache=cache, hold=tmp_path / "hold")


def test_clear_with_the_discard_flag_records_into_a_fresh_folder_and_swaps_it_in(tmp_path, model, capsys):
    cache = recording(tmp_path)
    live = filling("new.json", cost=0.3)
    assert record_demo.main(["--clear", "--discard-committed-recording"], run_live=live, check=needing("new.json"),
                            cache=cache, hold=tmp_path / "hold", stage=tmp_path / "stage") == 0
    assert "Never use it for a committed recording" in capsys.readouterr().out
    assert live.seen == [set()]  # the live run started from an empty, fresh folder
    assert answer_files(cache) == {"new.json"}
    assert not (tmp_path / "stage").exists() and not (tmp_path / "cache.old").exists()
    meta = meta_of(cache)
    assert meta == {"provider": "openai", "model": "m", "effort": "medium", "date": TODAY, "answers": 1,
                    "calls": 3, "cost_usd": 0.3, "seconds": 5.0, "updates": []}


def test_a_failed_clear_leaves_the_committed_cache_untouched(tmp_path, model):
    cache = recording(tmp_path)
    before = snapshot(cache)
    assert record_demo.main(["--clear", "--discard-committed-recording"], run_live=filling("new.json"),
                            check=needing("new.json", "lost.json"), cache=cache, hold=tmp_path / "hold",
                            stage=tmp_path / "stage") == 3
    assert snapshot(cache) == before

    def boom(meta: dict, cache: Path) -> Replay:
        raise RuntimeError("replay crashed")
    with pytest.raises(RuntimeError):
        record_demo.main(["--clear", "--discard-committed-recording"], run_live=filling("new.json"), check=boom,
                         cache=cache, hold=tmp_path / "hold", stage=tmp_path / "stage")
    assert snapshot(cache) == before


def test_a_first_recording_needs_only_clear(tmp_path, model):
    cache = tmp_path / "cache"
    assert record_demo.main(["--clear"], run_live=filling("new.json"), check=needing("new.json"), cache=cache,
                            hold=tmp_path / "hold", stage=tmp_path / "stage") == 0
    assert answer_files(cache) == {"new.json"} and meta_of(cache)["answers"] == 1


def test_swap_puts_the_old_cache_back_when_the_move_fails(tmp_path, monkeypatch):
    cache = recording(tmp_path)
    before = snapshot(cache)
    stage = tmp_path / "stage"
    stage.mkdir()

    def broken(src: object, dst: object) -> None:
        Path(str(dst)).mkdir()  # a partial copy, then the failure
        raise OSError("disk full")
    monkeypatch.setattr(record_demo.shutil, "move", broken)
    with pytest.raises(OSError):
        record_demo.swap(stage, cache)
    assert snapshot(cache) == before and not (tmp_path / "cache.old").exists()


def test_fill_refuses_a_model_the_recording_was_not_made_with(tmp_path, monkeypatch, capsys):
    cache = recording(tmp_path)
    before = (cache / "RECORDING.json").read_bytes()
    monkeypatch.setattr(record_demo, "configured", lambda: {**IDENTITY, "model": "other"})
    live = filling("new.json")
    assert record_demo.main([], run_live=live, check=needing(), cache=cache, hold=tmp_path / "hold") == 2
    assert live.seen == [] and (cache / "RECORDING.json").read_bytes() == before
    assert "part of every cache key" in capsys.readouterr().out


def test_no_model_or_no_recording_stops_before_any_run(tmp_path, monkeypatch, capsys):
    live = filling("new.json")
    monkeypatch.setattr(record_demo, "configured", lambda: None)
    assert record_demo.main([], run_live=live, check=needing(), cache=recording(tmp_path)) == 2
    monkeypatch.setattr(record_demo, "configured", lambda: dict(IDENTITY))
    assert record_demo.main([], run_live=live, check=needing(), cache=tmp_path / "empty") == 2
    assert live.seen == [] and "A first recording needs --clear" in capsys.readouterr().out


def test_clear_and_dry_run_cannot_be_combined():
    with pytest.raises(SystemExit):
        record_demo.main(["--clear", "--dry-run"])


def test_dry_run_reports_misses_and_unread_answers_and_changes_nothing(tmp_path, monkeypatch, capsys):
    cache = recording(tmp_path)
    before = {p.name: p.read_bytes() for p in cache.iterdir()}
    monkeypatch.setattr(record_demo, "configured", lambda: pytest.fail("a dry run needs no model"))
    assert record_demo.main(["--dry-run"], check=needing("kept.json", "new.json"), cache=cache) == 1
    out = capsys.readouterr().out
    assert "3 model calls, 1 problems; 2 answer files, 1 not read" in out
    assert "would go live or fail: miss new.json" in out and "not read (pruned after a fill if still unread): stale.json" in out
    assert {p.name: p.read_bytes() for p in cache.iterdir()} == before
    assert record_demo.main(["--dry-run"], check=needing("kept.json", "stale.json"), cache=cache) == 0


def test_prune_keeps_exactly_the_answers_an_offline_replay_reads(tmp_path, monkeypatch):
    """Real cache keys and files: a fake client records two answers, an offline replay reads one."""
    from test_providers import Proposal, client_for, response

    from interlock import llm

    monkeypatch.chdir(tmp_path)  # no .env; logs stay in the scratch folder
    cache = tmp_path / "cache"
    for key, value in {"INTERLOCK_PROVIDER": "openai", "INTERLOCK_MODEL": "m", "INTERLOCK_API_KEY": "sk-test",
                       "INTERLOCK_EFFORT": "medium", "INTERLOCK_REASONING_EFFORT": "", "INTERLOCK_PRIVATE": "0",
                       "INTERLOCK_OFFLINE": "0", "INTERLOCK_CACHE": str(cache)}.items():
        monkeypatch.setenv(key, value)
    recorder = llm.LLM(client=client_for("openai", response("openai"), response("openai", '{"value":8}')))
    assert recorder.json("system", "still asked", Proposal) == (Proposal(value=7), None)
    assert recorder.json("system", "no longer asked", Proposal) == (Proposal(value=8), None)
    assert len(answer_files(cache)) == 2

    monkeypatch.setenv("INTERLOCK_OFFLINE", "1")
    with record_demo.reads(cache) as seen:
        assert llm.LLM().json("system", "still asked", Proposal) == (Proposal(value=7), None)
    assert len(seen) == 1
    pruned = record_demo.prune(cache, seen, tmp_path / "hold")
    assert len(pruned) == 1 and answer_files(cache) == seen
    with record_demo.reads(cache) as again:
        assert llm.LLM().json("system", "still asked", Proposal) == (Proposal(value=7), None)
        assert llm.LLM().json("system", "no longer asked", Proposal) == (None, llm.OFFLINE_MISS)
    assert again == seen
    record_demo.restore(tmp_path / "hold", cache, pruned)
    assert len(answer_files(cache)) == 2


def test_replay_banner_names_the_first_recording_and_each_fill():
    text = replay_demo.banner(meta_of(record_demo.CACHE))
    assert "recorded 2026-12-07, with later fills listed in RECORDING.json" in text
    assert "fill 2026-12-15: 6 answers, USD 0.023." in text
    single = replay_demo.banner({"provider": "openai", "model": "m", "effort": "medium", "date": "2026-11-17",
                                 "cost_usd": 0.1, "seconds": 1.0, "answers": 0})
    assert single == "Recording: openai / m (effort medium), recorded 2026-11-17; the first recording cost USD 0.100 in 1 s."
