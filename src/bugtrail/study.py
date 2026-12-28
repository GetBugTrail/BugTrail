"""Study harness: replay a corpus of known bugs and report the measured hit rates.

The point of this module is that a published number can be re-produced by one command, and a CI
job can fail when it drops. Nothing here calls a model: the study measures the deterministic
path, which is the path the published numbers describe.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from bugtrail.adapters.git import GitAdapter
from bugtrail.config import load_config
from bugtrail.engines.hotspots import _is_source
from bugtrail.investigation.pipeline import run_investigation


@dataclass
class CaseResult:
    id: str
    hit_at_1: bool = False
    hit_at_3: bool = False
    file_at_1: bool = False
    file_at_3: bool = False
    hypotheses: int = 0
    top_commit: str = ""
    error: str = ""
    expected_files: list[str] = field(default_factory=list)
    predicted_files: list[str] = field(default_factory=list)


def load_corpus(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _slug(case: dict) -> str:
    return case["repo"].rstrip("/").split("/")[-1]


def ensure_repo(case: dict, cache: Path) -> Path:
    """Clone the case's repository into the cache if needed, and check out its commit."""
    cache.mkdir(parents=True, exist_ok=True)
    repo = cache / _slug(case)
    if not (repo / ".git").exists():
        subprocess.run(
            ["git", "clone", "--quiet", case["repo"], str(repo)],
            check=True, capture_output=True, text=True,
        )
    subprocess.run(
        ["git", "-C", str(repo), "checkout", "--quiet", case["commit"]],
        check=True, capture_output=True, text=True,
    )
    return repo


def score_case(case: dict, repo: Path) -> CaseResult:
    result = CaseResult(id=case["id"])
    expected_commits = {c.lower() for c in case.get("expected_commits", [])}
    expected_files = {f for f in case.get("expected_files", []) if _is_source(f)}
    result.expected_files = sorted(expected_files)
    try:
        config = load_config(repo)
        session = run_investigation(
            repo_root=repo,
            error_text=case["trace"],
            commit_ref=None,
            config=config,
            git=GitAdapter.discover(repo) or GitAdapter(repo),
            allow_ai=False,
            commit_window=20,
        )
    except (ValueError, RuntimeError) as exc:
        result.error = str(exc)
        return result

    hypotheses = list(session.hypotheses)
    result.hypotheses = len(hypotheses)
    commits = [h.commit_sha.lower() for h in hypotheses]
    files: list[str] = []
    for h in hypotheses:
        for f in h.files:
            if f not in files:
                files.append(f)
    result.top_commit = commits[0] if commits else ""
    result.predicted_files = files
    result.hit_at_1 = bool(commits[:1]) and commits[0] in expected_commits
    result.hit_at_3 = any(c in expected_commits for c in commits[:3])
    result.file_at_1 = bool(files[:1]) and files[0] in expected_files
    result.file_at_3 = any(f in expected_files for f in files[:3])
    return result


def run_study(
    corpus_path: Path,
    cache: Path,
    case_ids: list[str] | None = None,
    slice_name: str | None = None,
) -> dict:
    corpus = load_corpus(corpus_path)
    cases = [c for c in corpus["cases"] if "excluded" not in c]
    if case_ids:
        wanted = set(case_ids)
        cases = [c for c in cases if c["id"] in wanted]
    if slice_name:
        cases = [c for c in cases if c.get("slice") == slice_name]
    results: list[CaseResult] = []
    for case in cases:
        try:
            repo = ensure_repo(case, cache)
        except subprocess.CalledProcessError as exc:
            failed = CaseResult(id=case["id"], error=f"clone/checkout failed: {exc}")
            results.append(failed)
            continue
        results.append(score_case(case, repo))
    name = corpus.get("name", "study")
    if slice_name:
        name = f"{name} ({slice_name})"
    return summarise(name, results)


def summarise(name: str, results: list[CaseResult]) -> dict:
    n = len(results)
    def rate(pred) -> float:
        return round(sum(1 for r in results if pred(r)) / n, 4) if n else 0.0
    return {
        "study": name,
        "cases": n,
        "hit@1": rate(lambda r: r.hit_at_1),
        "hit@3": rate(lambda r: r.hit_at_3),
        "file@1": rate(lambda r: r.file_at_1),
        "file@3": rate(lambda r: r.file_at_3),
        "counts": {
            "hit@1": sum(1 for r in results if r.hit_at_1),
            "hit@3": sum(1 for r in results if r.hit_at_3),
            "file@1": sum(1 for r in results if r.file_at_1),
            "file@3": sum(1 for r in results if r.file_at_3),
        },
        "errors": [{"id": r.id, "error": r.error} for r in results if r.error],
        "results": [
            {
                "id": r.id,
                "hit@1": r.hit_at_1,
                "hit@3": r.hit_at_3,
                "file@1": r.file_at_1,
                "file@3": r.file_at_3,
                "hypotheses": r.hypotheses,
                "top_commit": r.top_commit,
            }
            for r in results
        ],
    }


def render(summary: dict) -> str:
    counts = summary["counts"]
    lines = [
        f"BUGTRAIL STUDY: {summary['study']}",
        "=" * 70,
        f"{summary['cases']} cases",
        "",
        f"  hit@1   {counts['hit@1']}/{summary['cases']}  ({summary['hit@1'] * 100:.0f}%)",
        f"  hit@3   {counts['hit@3']}/{summary['cases']}  ({summary['hit@3'] * 100:.0f}%)",
        f"  file@1  {counts['file@1']}/{summary['cases']}  ({summary['file@1'] * 100:.0f}%)",
        f"  file@3  {counts['file@3']}/{summary['cases']}  ({summary['file@3'] * 100:.0f}%)",
        "",
        "hit = the bug-introducing commit is in the top k; file = a file the fix touched is.",
        "Misses are part of the result and are listed per case below.",
        "",
    ]
    for r in summary["results"]:
        mark = "HIT " if r["hit@3"] else "miss"
        file_mark = "file" if r["file@3"] else "    "
        lines.append(f"  {mark} {file_mark}  {r['id']:<28} {r['hypotheses']} hypotheses")
    for e in summary["errors"]:
        lines.append(f"  ERROR  {e['id']}: {e['error']}")
    return "\n".join(lines)
