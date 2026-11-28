"""Check container boundaries and offline replay without Docker or network access."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_service import tmp_path as scratch_path

from scripts import replay_demo

ROOT = Path(__file__).resolve().parents[1]
tmp_path = scratch_path


def test_docker_installs_frozen_and_runs_as_non_root() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    stages = re.findall(r"^FROM\s+(\S+)", text, re.MULTILINE)
    assert stages[-1] == "python:3.12-slim"  # the runtime image; earlier stages only build the UI
    assert re.search(r"COPY --from=ghcr.io/astral-sh/uv:\d+\.\d+\.\d+ /uv ", text)
    assert "RUN uv sync --frozen --no-dev" in text
    # The dependency install runs as the image's own user; the entrypoint then starts as root only to
    # choose the user, and always drops to a non-root one before the app runs.
    assert re.search(r"^USER interlock\nRUN uv sync --frozen --no-dev", text, re.MULTILINE)
    assert 'WORKDIR /app' in text
    assert 'ENTRYPOINT ["docker-entrypoint.sh", "interlock"]' in text
    script = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    lines = [line.split("  #")[0].strip() for line in script.splitlines() if line.strip() and not line.strip().startswith("#")]
    assert lines[-1] == 'exec setpriv --reuid="$uid" --regid="$gid" --clear-groups -- "$@"'
    assert [line for line in lines if "exec " in line] == [
        'if [ "$(id -u)" != 0 ]; then exec "$@"; fi', lines[-1]]  # the app is only ever exec'd non-root
    assert 'if [ "$uid" = 0 ] || [ "$gid" = 0 ]; then uid=10001; gid=10001; fi' in lines
    assert 'CMD ["serve", "--http", "--host", "0.0.0.0", "--port", "8765"]' in text


def test_docker_copies_only_allowed_inputs() -> None:
    allowed = {"src/", "examples/", "eval/", "scripts/", "pyproject.toml", "uv.lock", "docker-entrypoint.sh",
               "README.md", "DATA.md", "LICENSE", "mock_amber.py",
               "ui/", "ui/package.json", "ui/package-lock.json"}  # UI build stage only
    sources = set()
    for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines():
        if line.startswith("COPY ") and "--from=" not in line:
            sources.update(word for word in line.split()[1:-1] if not word.startswith("--"))
    assert sources == allowed
    # `uv sync` in the image requires every file pyproject.toml names.
    # A missing LICENSE once broke the image build.
    import tomllib
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert set(project.get("license-files", [])) | {"README.md"} <= sources


def test_dockerignore_keeps_recording_and_example_workbooks() -> None:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {".venv/", ".cache/", "logs/", "runs/", "data/raw/", "data/text/", "tasks/",
            ".git/", ".env", "**/*.xlsx"} <= set(lines)
    assert lines.index("!examples/**/*.xlsx") > lines.index("**/*.xlsx")
    assert "!examples/demo/recorded_cache/**" in lines


def test_compose_binds_locally_and_demo_is_offline() -> None:
    text = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    service, demo = text.split("\n  demo:\n")
    assert "\n  interlock:\n" in service
    assert "build: ." in service and "build: ." in demo
    assert '"127.0.0.1:8765:8765"' in service
    assert 'extra_hosts: ["host.docker.internal:host-gateway"]' in service
    assert "INTERLOCK_BASE_URL" in text and "instead of localhost" in text
    for section in (service, demo):
        assert "env_file:\n      - path: .env\n        required: false" in section
        assert "./runs:/app/runs" in section and "./data:/app/data" in section
    assert 'profiles: ["demo"]' in demo
    # The replay script reads the recording's model identity; a fresh clone has no matching .env.
    assert 'entrypoint: ["docker-entrypoint.sh", "python", "scripts/replay_demo.py"]' in demo and "command:" not in demo
    assert 'INTERLOCK_OFFLINE: "1"' in demo
    assert "ports:" not in demo
    ui = service.split("\n  ui:\n")[1]
    assert 'command: ["ui", "--host", "0.0.0.0", "--port", "8770"]' in ui and '"127.0.0.1:8770:8770"' in ui


def test_image_carries_the_built_ui() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM node:" in text and "npm ci" in text and "npm run build" in text
    assert "COPY --from=ui --chown=interlock:interlock /ui/dist ./ui/dist" in text


def test_ci_checks_and_replays_without_secrets() -> None:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "on: [push, pull_request]" in text
    assert "contents: read" in text and "ubuntu-latest" in text
    assert "secrets" not in text.lower()
    actions = [line.strip().split("uses: ", 1)[1] for line in text.splitlines() if "uses: " in line]
    assert actions and any("astral-sh/setup-uv@" in action for action in actions)
    for action in actions:
        assert re.search(r"@[a-f0-9]{40}(?:\s|$)", action), f"pin {action} to a commit SHA"
    commands = ["uv sync --frozen", "uv run ruff check src tests eval examples scripts mock_amber.py",
                "uv run pytest -q", "uv run python scripts/replay_demo.py",
                "npm ci", "npm run lint", "npm run build", "npm run check"]
    positions = [text.index(command) for command in commands]
    assert positions == sorted(positions)


def test_replay_missing_recording_in_temp_copy(tmp_path: Path) -> None:
    script = tmp_path / "scripts/replay_demo.py"
    script.parent.mkdir()
    shutil.copyfile(ROOT / "scripts/replay_demo.py", script)
    result = subprocess.run([sys.executable, str(script)], cwd=tmp_path,
                            capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "Recorded cache folder is missing" in result.stdout
    assert "INTERLOCK_CACHE=examples/demo/recorded_cache" in result.stdout
    assert "configure a model" in result.stdout
    assert "interlock run examples/demo/project.json --out runs/demo" in result.stdout
    assert "New documents need a model" in result.stdout
    assert not result.stderr


def _recording(root: Path) -> None:
    """A recording folder with the metadata the replay script needs."""
    folder = root / replay_demo.CACHE
    folder.mkdir(parents=True)
    (folder / "RECORDING.json").write_text(json.dumps({"provider": "openai", "model": "ours_fake",
        "effort": "medium", "date": "2026-11-17", "cost_usd": 0.1, "seconds": 1.0, "answers": 0}), encoding="utf-8")


@pytest.mark.parametrize("score_status", [0, 1, 7])
def test_replay_runs_offline_then_returns_scorecard_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    score_status: int,
) -> None:
    _recording(tmp_path)
    monkeypatch.setattr(replay_demo, "ROOT", tmp_path)
    monkeypatch.setenv("INTERLOCK_OFFLINE", "0")
    monkeypatch.setenv("INTERLOCK_CACHE", "other-cache")
    monkeypatch.setenv("INTERLOCK_MODEL", "recording-model")
    calls = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0 if len(calls) == 1 else score_status)

    monkeypatch.setattr(replay_demo.subprocess, "run", run)
    stale = tmp_path / "runs" / "demo_replay" / "reverify.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("an earlier replay", encoding="utf-8")
    assert replay_demo.main() == score_status
    assert not stale.exists()  # each replay starts from an empty folder, like record_demo
    assert [command for command, _ in calls] == [
        ["interlock", "run", "examples/demo/project.json", "--out", "runs/demo_replay"],
        [sys.executable, "eval/scorecard.py", "--gold", "eval/gold/ours_demo",
         "--pred", "runs/demo_replay"],
    ]
    for _, options in calls:
        assert options["cwd"] == tmp_path
        assert options["env"]["INTERLOCK_OFFLINE"] == "1"
        assert options["env"]["INTERLOCK_CACHE"] == replay_demo.CACHE
        assert str(tmp_path) in options["env"]["PYTHONPATH"].split(os.pathsep)
        # The recording's own model identity wins over the local setting ("recording-model").
        assert options["env"]["INTERLOCK_MODEL"] == "ours_fake"
        assert options["check"] is False
    output = capsys.readouterr().out
    assert "recording made with the configured model" in output
    assert "New documents need a model" in output


def test_replay_stops_when_demo_cannot_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _recording(tmp_path)
    monkeypatch.setattr(replay_demo, "ROOT", tmp_path)
    calls = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        calls.append(command)
        return subprocess.CompletedProcess(command, 2)

    monkeypatch.setattr(replay_demo.subprocess, "run", run)
    assert replay_demo.main() == 2
    assert len(calls) == 1


def test_replay_reports_missing_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    _recording(tmp_path)
    monkeypatch.setattr(replay_demo, "ROOT", tmp_path)

    def run(*args: object, **kwargs: object) -> subprocess.CompletedProcess:
        raise FileNotFoundError

    monkeypatch.setattr(replay_demo.subprocess, "run", run)
    assert replay_demo.main() == 2
    assert "install the project and activate its environment" in capsys.readouterr().out
