"""Hotspots: ranking, filtering and the score's arithmetic."""

from __future__ import annotations

import subprocess
from pathlib import Path

from bugtrail.engines.hotspots import FIX_WORDS, _is_source, rank_hotspots


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _commit(repo: Path, message: str, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _commit(repo, "add modules", {"pkg/a.py": "def a(x):\n    return x\n", "pkg/b.py": "def b():\n    return 1\n"})
    _commit(repo, "fix crash in a", {"pkg/a.py": "def a(x):\n    if x is None:\n        return 0\n    return x\n"})
    _commit(
        repo,
        "fix regression in a",
        {"pkg/a.py": "def a(x):\n    if x is None:\n        return -1\n    return x\n"},
    )
    _commit(repo, "add docs", {"docs/readme.md": "hello\n"})
    return repo


def test_rank_finds_the_file_that_keeps_getting_fixed(tmp_path: Path) -> None:
    stats = rank_hotspots(_repo(tmp_path), top=5)
    assert stats, "expected at least one ranked file"
    assert stats[0].path == "pkg/a.py"
    assert stats[0].fixes == 2
    assert stats[0].score > 0


def test_score_is_the_sum_of_its_parts(tmp_path: Path) -> None:
    stats = rank_hotspots(_repo(tmp_path), top=5)
    for s in stats:
        assert abs(sum(s.parts.values()) * 100 - s.score) < 0.1


def test_files_with_no_fix_commits_are_not_ranked(tmp_path: Path) -> None:
    stats = rank_hotspots(_repo(tmp_path), top=50)
    assert all(s.fixes > 0 for s in stats)


def test_test_files_and_docs_are_excluded() -> None:
    assert _is_source("pkg/a.py")
    assert not _is_source("tests/test_a.py")
    assert not _is_source("docs/readme.md")
    assert not _is_source("node_modules/x/index.js")


def test_fix_words_match_commit_subjects() -> None:
    assert FIX_WORDS.search("fix crash on empty input")
    assert FIX_WORDS.search("Fixes #123")
    assert FIX_WORDS.search("revert bad default")
    assert not FIX_WORDS.search("add benchmark for linear models")
