"""Credential and wording filtering at explanation and log boundaries."""
from test_service import tmp_path as tmp_path  # noqa: PLC0414

from interlock.plain import plain, redact


def test_dotenv_only_key_is_redacted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("INTERLOCK_API_KEY", raising=False)
    (tmp_path / ".env").write_text('INTERLOCK_API_KEY="ours-dotenv-secret"\n', encoding="utf-8")
    assert plain("detail ours-dotenv-secret") == "detail [redacted]"


def test_environment_and_snapshot_secrets(monkeypatch):
    monkeypatch.setenv("OURS_TOKEN", "ours-environment-token")
    assert redact('ours-environment-token ours-client-key', {"OPENAI_API_KEY": "ours-client-key"}) == "[redacted] [redacted]"
