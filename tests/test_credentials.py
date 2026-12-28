"""BYOK: the key lives on the machine, and the no-key path is a normal mode."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from bugtrail import credentials
from bugtrail.config import default_config


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for name in ("BUGTRAIL_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def test_set_key_writes_a_private_file_outside_the_repo() -> None:
    path = credentials.set_key("groq", "gsk-test-1234567890")
    assert path.exists()
    assert path.parent.parent.name == "config", "the key must live in the user's config dir"
    if sys.platform != "win32":
        # POSIX mode bits. Windows has none: there the profile directory's ACLs are the
        # protection, which docs/byok.md says plainly.
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode == 0o600, f"expected 600 permissions, got {oct(mode)}"
    assert credentials.stored_key("groq") == "gsk-test-1234567890"


def test_environment_wins_over_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    credentials.set_key("groq", "from-file")
    monkeypatch.setenv("GROQ_API_KEY", "from-env")
    key, source = credentials.resolve_key("GROQ_API_KEY", "groq")
    assert key == "from-env"
    assert source.startswith("environment")


def test_no_key_is_a_normal_state() -> None:
    key, source = credentials.resolve_key()
    assert key is None
    assert source == "none"
    config = default_config()
    assert config.api_key() is None, "no key must not raise; the deterministic path still runs"


def test_config_api_key_reads_the_stored_key() -> None:
    credentials.set_key("gemini", "gm-test-abcdef")
    config = default_config()
    config.ai.provider = "gemini"
    assert config.api_key() == "gm-test-abcdef"


def test_clear_key_removes_it() -> None:
    credentials.set_key("openrouter", "or-test-abcdef")
    assert credentials.clear_key("openrouter") is True
    assert credentials.stored_key("openrouter") is None
    assert credentials.clear_key("openrouter") is False


def test_mask_never_shows_the_whole_key() -> None:
    masked = credentials.mask("gsk-abcdefghijklmnop")
    assert "abcdefghijkl" not in masked
    assert masked.startswith("gsk-")
    assert masked.endswith("mnop")


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ValueError):
        credentials.set_key("nope", "x")


def test_key_never_reaches_a_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A saved investigation must not contain the key."""
    from bugtrail.investigation.session import InvestigationSession

    monkeypatch.setenv("BUGTRAIL_API_KEY", "super-secret-key-value")
    session = InvestigationSession(
        id="test-session",
        repo_root=str(tmp_path),
        error_text="boom",
        exception=None,
        graph={},
        hypotheses=[],
        costs={},
    )
    dumped = session.model_dump_json()
    assert "super-secret-key-value" not in dumped
    assert os.environ["BUGTRAIL_API_KEY"] == "super-secret-key-value"
