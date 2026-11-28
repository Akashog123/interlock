"""Configuration paths remain dynamic for CLI and test environment changes."""
from test_service import tmp_path as tmp_path  # noqa: PLC0414

from interlock import config


def test_paths_read_environment_at_call_time(tmp_path, monkeypatch):
    for name, getter in [("INTERLOCK_DATA", config.data_dir), ("INTERLOCK_RUNS", config.runs_dir),
                         ("INTERLOCK_UI_DIST", config.ui_dist)]:
        first, second = tmp_path / "one", tmp_path / "two"
        monkeypatch.setenv(name, str(first))
        assert getter() == first
        monkeypatch.setenv(name, str(second))
        assert getter() == second


def test_concurrency_fallback_and_floor(monkeypatch):
    for value, expected in [("bad", 3), ("0", 1), ("5", 5)]:
        monkeypatch.setenv("INTERLOCK_PROJECT_CONCURRENCY", value)
        assert config.project_concurrency() == expected
