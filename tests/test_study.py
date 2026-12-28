"""The study harness: metric arithmetic, exclusions and the guard's exit code."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from bugtrail.cli import app
from bugtrail.study import run_study, summarise


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


def _fixture_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text("def total(items):\n    return sum(items)\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "add total")
    (repo / "app.py").write_text("def total(items):\n    return sum(items) // 0\n")
    _git(repo, "commit", "-am", "break total")
    return repo


TRACE = (
    'Traceback (most recent call last):\n'
    '  File "app.py", line 2, in total\n'
    "    return sum(items) // 0\n"
    "ZeroDivisionError: integer division or modulo by zero\n"
)


def _corpus(tmp_path: Path, expected_commits: list[str], repo: Path | None = None,
            name: str = "corpus.json") -> Path:
    repo = repo or _fixture_repo(tmp_path)
    head = _git(repo, "rev-parse", "HEAD").strip()
    corpus = {
        "name": "fixture",
        "cases": [
            {
                "id": "fixture-hit",
                "repo": str(repo),
                "commit": head,
                "trace": TRACE,
                "trace_source": "fixture",
                "expected_commits": expected_commits,
                "expected_files": ["app.py"],
            },
            {"id": "excluded-case", "excluded": "issue body unavailable"},
        ],
    }
    path = tmp_path / name
    path.write_text(json.dumps(corpus))
    return path


def test_metrics_count_a_hit_and_a_miss(tmp_path: Path) -> None:
    first = tmp_path / "first"
    first.mkdir()
    repo = _fixture_repo(first)
    miss = run_study(_corpus(first, ["0" * 40], repo=repo), tmp_path / "cache")
    assert miss["cases"] == 1, "excluded cases must not be scored"
    assert miss["counts"]["hit@1"] == 0
    assert miss["counts"]["file@3"] == 1, "the file column is scored separately from the commit"

    top = miss["results"][0]["top_commit"]
    assert top, "the fixture must produce at least one hypothesis"
    second = tmp_path / "second"
    second.mkdir()
    hit = run_study(_corpus(second, [top], repo=repo), tmp_path / "cache2")
    assert hit["counts"]["hit@1"] == 1
    assert hit["hit@1"] == 1.0


def test_summarise_handles_an_empty_result_set() -> None:
    summary = summarise("empty", [])
    assert summary["cases"] == 0
    assert summary["hit@3"] == 0.0


def test_threshold_flags_fail_the_command(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, ["0" * 40])
    runner = CliRunner()
    ok = runner.invoke(app, ["study", "--corpus", str(corpus), "--cache", str(tmp_path / "c1")])
    assert ok.exit_code == 0, ok.output
    bad = runner.invoke(app, ["study", "--corpus", str(corpus), "--cache", str(tmp_path / "c2"),
                              "--min-hit3", "0.99"])
    assert bad.exit_code == 1, "a floor above the measured rate must fail the command"


def test_slice_filter_selects_only_that_slice(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, ["0" * 40])
    data = json.loads(corpus.read_text())
    data["cases"][0]["slice"] = "frame-in-repo"
    corpus.write_text(json.dumps(data))
    only = run_study(corpus, tmp_path / "cache", slice_name="frame-in-repo")
    assert only["cases"] == 1
    none = run_study(corpus, tmp_path / "cache", slice_name="no-frame-in-repo")
    assert none["cases"] == 0
    assert none["hit@3"] == 0.0
