"""Hotspot study: does the score predict where the next bug fixes land?

Pre-registered rule (fixed before the first run, 2026-12-28):
  - Window to score on: commits before the cut-off date.
  - Outcome window: commits from the cut-off to HEAD.
  - Universe: source files touched by at least one commit in the scoring window.
  - Top decile: the highest-scoring 10% of that universe.
  - Hit: a file that received at least one bug-fix commit in the outcome window.
  - Reported: hit rate inside the top decile, hit rate across the whole universe, and the lift.
  - Baseline: the same comparison for a ranking by churn alone, so the score has to beat a
    trivial rule to be worth anything.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from bugtrail.engines.hotspots import FIX_WORDS, _commit_stream, _is_source, rank_hotspots  # noqa: E402


def fix_touches(repo: Path, since: str | None, until: str | None) -> dict[str, int]:
    counts: dict[str, int] = {}
    for _sha, _ts, subject, files in _commit_stream(repo, since, until):
        if not FIX_WORDS.search(subject):
            continue
        for _a, _d, path in files:
            if _is_source(path):
                counts[path] = counts.get(path, 0) + 1
    return counts


def universe(repo: Path, until: str) -> list[str]:
    rev = subprocess.run(
        ["git", "-C", str(repo), "rev-list", "-1", f"--before={until}", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", rev or "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout
    return [line for line in out.splitlines() if line and _is_source(line)]


def study(repo: Path, cutoff: str, scoring_since: str) -> dict:
    ranked = rank_hotspots(repo, since=scoring_since, until=cutoff, top=1_000_000)
    files = universe(repo, cutoff)
    scores = {s.path: s.score for s in ranked}
    churn = {s.path: s.churn for s in ranked}
    order = sorted(files, key=lambda f: (-scores.get(f, 0.0), f))
    order_churn = sorted(files, key=lambda f: (-churn.get(f, 0), f))
    decile = max(1, len(order) // 10)
    top = set(order[:decile])
    top_churn = set(order_churn[:decile])

    after = fix_touches(repo, since=cutoff, until=None)
    hit = set(after)

    def rate(group: set[str]) -> float:
        return sum(1 for f in group if f in hit) / len(group) if group else 0.0

    base = rate(set(files))
    return {
        "repo": str(repo),
        "cutoff": cutoff,
        "scoring_window": f"{scoring_since} to {cutoff}",
        "universe_files": len(files),
        "top_decile": decile,
        "fix_touches_after_cutoff": sum(after.values()),
        "files_with_fix_after_cutoff": len(hit),
        "hit_rate_top_decile": round(rate(top), 4),
        "hit_rate_universe": round(base, 4),
        "lift": round(rate(top) / base, 3) if base else None,
        "baseline_churn_hit_rate": round(rate(top_churn), 4),
        "baseline_churn_lift": round(rate(top_churn) / base, 3) if base else None,
        "top10_preview": [{"path": f, "score": scores.get(f, 0.0)} for f in order[:10]],
    }


if __name__ == "__main__":
    repo = Path(sys.argv[1])
    cutoff = sys.argv[2]
    scoring_since = sys.argv[3] if len(sys.argv) > 3 else "2023-01-01"
    print(json.dumps(study(repo, cutoff, scoring_since), indent=2))
