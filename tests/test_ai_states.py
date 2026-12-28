"""The three AI states, and the sentence a keyless first run reads."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from bugtrail.config import AIConfig, BugTrailConfig, PrivacyConfig


@pytest.fixture(autouse=True)
def no_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    for name in ("BUGTRAIL_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def _remote() -> BugTrailConfig:
    return BugTrailConfig(ai=AIConfig(provider="groq", base_url="https://api.groq.com/openai/v1"))


def test_no_key_is_its_own_state_not_unreachable() -> None:
    config = _remote()
    assert config.ai_state() == "no_key"
    assert config.ai_enabled is False, "a keyless remote endpoint is not 'configured'"


def test_key_makes_it_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    config = _remote()
    assert config.ai_state() == "ready"
    assert config.ai_enabled is True


def test_disabled_wins_over_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    config = _remote()
    config.privacy = PrivacyConfig(scope="local")
    assert config.ai_state() == "disabled"
    assert config.ai_enabled is False


def test_local_endpoint_needs_no_key() -> None:
    config = BugTrailConfig(
        ai=AIConfig(provider="ollama", base_url="http://localhost:11434/v1", model="llama3")
    )
    assert config.ai_state() == "ready"
    assert config.ai_enabled is True


def test_keyless_run_never_mentions_a_local_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The message a stranger reads first must not send them to a server they do not run."""
    from typer.testing import CliRunner

    from bugtrail.cli import app

    repo = tmp_path / "repo"
    repo.mkdir()
    os.system(f"git -C {repo} init -q && git -C {repo} config user.email t@e.com && git -C {repo} config user.name t")
    (repo / "app.py").write_text("def total(xs):\n    return sum(xs) // 0\n")
    os.system(f"git -C {repo} add -A && git -C {repo} commit -qm 'break total'")
    trace = repo / "trace.txt"
    trace.write_text(
        'Traceback (most recent call last):\n  File "app.py", line 2, in total\n'
        "    return sum(xs) // 0\nZeroDivisionError: integer division or modulo by zero\n"
    )
    monkeypatch.chdir(repo)
    result = CliRunner().invoke(app, ["investigate", "--error", "trace.txt"])
    assert result.exit_code == 0, result.output
    combined = result.output + (result.stderr or "")
    assert "No AI key on this machine" in combined
    assert "localhost" not in combined, "a keyless run must not point at a server they do not run"
    assert "unreachable" not in combined.lower()
