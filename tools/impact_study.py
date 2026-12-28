"""Test-impact study: does import reachability select the tests a change actually broke?

Pre-registered rule (fixed before the first run, 2026-12-28):
  - Cases: commits that touch at least one source file and at least one test file. The test
    files a commit touches stand in for "the tests this change had to update", which is the
    closest offline proxy for "the tests that would have caught it".
  - Selection: import reachability from each test file to the changed source files, depth 8.
  - recall (any): at least one of the commit's test files was selected.
  - recall (all): every one of the commit's test files was selected.
  - suite fraction: selected test files as a share of all test files in the repo.
  - Reported per repository, with the count of commits that produced no selection at all.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bugtrail.engines.impact import SOURCE_EXT, impacted_tests, is_source, is_test_path  # noqa: E402


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout


def count_test_files(repo: Path) -> int:
    """How many test files the tree holds, counted once with the engine's own classifier."""
    return sum(
        1
        for path in repo.rglob("*")
        if path.is_file()
        and path.suffix in SOURCE_EXT
        and ".git" not in path.parts
        and is_test_path(str(path.relative_to(repo)).replace("\\", "/"))
    )


def provenance(repo: Path, limit: int) -> dict:
    """Everything a reader needs to reproduce this table."""
    remote = git(repo, "config", "--get", "remote.origin.url").strip() or "(no remote)"
    head = git(repo, "rev-parse", "HEAD").strip()
    return {
        "repository": remote,
        "head_sha": head,
        "commit_limit": limit,
        "measured_on": date.today().isoformat(),
        "command": f"git -C <repo> checkout {head} && python tools/impact_study.py <repo> {limit}",
    }


def study(repo: Path, limit: int = 120) -> dict:
    shas = git(repo, "log", "--no-merges", f"-{limit}", "--format=%H").split()
    rows = []
    for sha in shas:
        files = [f for f in git(repo, "show", "--name-only", "--format=", sha).splitlines() if f.strip()]
        source = [f for f in files if is_source(f)]
        tests = [f for f in files if is_test_path(f)]
        if not source or not tests:
            continue
        impact = impacted_tests(repo, source)
        selected = set(impact.tests)
        hit = [t for t in tests if t in selected]
        rows.append({
            "sha": sha[:10],
            "changed_source": len(source),
            "changed_tests": len(tests),
            "selected": len(selected),
            "suite": impact.total_tests,
            "fraction": round(impact.fraction, 3),
            "any": bool(hit),
            "all": len(hit) == len(tests),
            "empty": not selected,
        })
    n = len(rows)
    return {
        **provenance(repo, limit),
        "repo": str(repo),
        "cases": n,
        "recall_any": round(sum(1 for r in rows if r["any"]) / n, 3) if n else 0.0,
        "recall_all": round(sum(1 for r in rows if r["all"]) / n, 3) if n else 0.0,
        "empty_selection": sum(1 for r in rows if r["empty"]),
        "test_files_in_tree": count_test_files(repo),
        "largest_suite_seen": max((r["suite"] for r in rows), default=0),
        "mean_suite_fraction": round(sum(r["fraction"] for r in rows) / n, 3) if n else 0.0,
        "max_suite_fraction": max((r["fraction"] for r in rows), default=0.0),
        "misses": [r for r in rows if not r["any"]][:10],
    }


if __name__ == "__main__":
    print(json.dumps(study(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 120), indent=1))
