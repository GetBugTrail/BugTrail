"""Presentation: colour only on a terminal, identical information without one."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bugtrail import ui
from bugtrail.cli import app


class _Tty:
    def isatty(self) -> bool:
        return True


class _Pipe:
    def isatty(self) -> bool:
        return False


@pytest.fixture(autouse=True)
def fresh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.delenv("NO_COLOR", raising=False)
    ui._state["color"] = None
    yield
    ui._state["color"] = None


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    (repo / "cart.py").write_text("def total(items):\n    return sum(items)\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "add total"], check=True)
    (repo / "cart.py").write_text("def total(items):\n    return sum(items) // 0\n")
    subprocess.run(["git", "-C", str(repo), "commit", "-aqm", "fix total"], check=True)
    return repo


def test_colour_is_off_for_a_pipe() -> None:
    ui.configure(no_color=False)
    ui._state["color"] = ui.color_enabled(_Pipe())
    assert ui.enabled() is False
    assert ui.style("x", "bold") == "x"


def test_colour_is_on_for_a_terminal() -> None:
    ui._state["color"] = ui.color_enabled(_Tty())
    assert ui.enabled() is True
    assert "\x1b[" in ui.style("x", "bold")


def test_no_color_env_and_flag_both_win(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    assert ui.color_enabled(_Tty()) is False
    monkeypatch.delenv("NO_COLOR")
    assert ui.color_enabled(_Tty(), no_color_flag=True) is False


def test_piped_review_output_has_no_ansi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    result = CliRunner().invoke(app, ["review", "--base", "HEAD~1", "--head", "HEAD"])
    assert result.exit_code == 0, result.output
    assert "\x1b[" not in result.output, "a piped run must never emit escape codes"
    assert "Read closely" in result.output or "No signal fired" in result.output


def test_markdown_output_is_free_of_terminal_art(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    result = CliRunner().invoke(app, ["review", "--base", "HEAD~1", "--head", "HEAD", "--markdown"])
    assert result.exit_code == 0, result.output
    assert "\x1b[" not in result.output
    assert "## BugTrail risk review" in result.output
    assert "╭" not in result.output, "box drawing must not reach a pull request"


def test_selector_returns_none_without_a_tty() -> None:
    assert ui.select(["a.py", "b.py"], stream=_Pipe()) is None
    assert ui.can_prompt(_Pipe()) is False


def test_plain_and_pretty_carry_the_same_facts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    plain = CliRunner().invoke(app, ["review", "--base", "HEAD~1", "--head", "HEAD", "--no-color"]).output
    ui._state["color"] = True
    pretty = ui.render_review_terminal(
        __import__("bugtrail.review", fromlist=["review"]).review(repo, "HEAD~1", "HEAD")
    )
    for fact in ("cart.py", "tests", "Coverage", "checked", "not checked"):
        assert fact in plain
        assert fact in ui._plain(pretty)


def test_plain_review_output_matches_the_golden_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The plain path is a contract: CI compares it byte for byte.

    If this fails, the change to the plain output is deliberate or it is a regression. Update the
    golden file in the same commit and say why.
    """
    repo = _repo(tmp_path)
    monkeypatch.chdir(repo)
    result = CliRunner().invoke(app, ["review", "--base", "HEAD~1", "--head", "HEAD", "--no-color"])
    assert result.exit_code == 0, result.output
    golden = Path(__file__).parent / "golden" / "review_plain.txt"
    actual = result.output
    if not golden.exists():
        golden.write_text(actual, encoding="utf-8")
    assert actual == golden.read_text(encoding="utf-8"), (
        "plain review output changed; if deliberate, update tests/golden/review_plain.txt"
    )
