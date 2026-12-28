"""Repository hotspots: where bug fixes keep landing.

Every number this module prints is computed from git history and file contents. The score is
arithmetic over the columns it shows; it ranks files for attention, it does not prove a cause.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

FIX_WORDS = re.compile(
    r"\b(fix|fixes|fixed|fixing|bug|bugfix|hotfix|revert|reverts|regression|broken|crash|"
    r"crashes|crashed|error|errors|correct|corrects|patch|patches)\b",
    re.IGNORECASE,
)

# Branch keywords: a cheap, honest proxy for decision density. Not cyclomatic complexity.
BRANCH_WORDS = re.compile(
    r"^\s*(?:def |class |if |elif |else:|for |while |try:|except|with |case |catch|switch|"
    r"match |when |return |raise |assert |&&|\|\|)",
    re.MULTILINE,
)

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "vendor", "third_party", "dist", "build",
    ".venv", "venv", "env", "__pycache__", ".mypy_cache", ".pytest_cache", ".tox",
    "site-packages", ".eggs", "bower_components", "target", "coverage", "htmlcov",
}

SOURCE_EXT = {
    ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".php", ".rb",
    ".java", ".kt", ".kts", ".rs", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".swift",
    ".m", ".mm", ".scala", ".sh", ".lua", ".pl", ".ex", ".exs",
}

TEST_MARKERS = ("test_", "_test.", "/tests/", "/test/", "/spec/", ".spec.", ".test.", "conftest.py")

WEIGHTS = {"fixes": 0.45, "fix_ratio": 0.25, "branches": 0.20, "recency": 0.10}


@dataclass
class FileStats:
    path: str
    commits: int = 0
    fixes: int = 0
    churn: int = 0
    branches: int = 0
    lines: int = 0
    last_fix_days: float | None = None
    score: float = 0.0
    parts: dict[str, float] = field(default_factory=dict)

    @property
    def fix_ratio(self) -> float:
        return self.fixes / self.commits if self.commits else 0.0


def _run_git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=True,
    )
    return out.stdout


TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "testing"}


def _is_source(path: str) -> bool:
    low = path.lower()
    parts = low.split("/")
    if any(part in SKIP_DIRS for part in parts[:-1]):
        return False
    if any(part in TEST_DIRS for part in parts[:-1]):
        return False
    if any(marker in low for marker in TEST_MARKERS):
        return False
    return Path(low).suffix in SOURCE_EXT


def _commit_stream(repo: Path, since: str | None, until: str | None):
    """Yield (sha, timestamp, subject, [(added, deleted, path), ...]).

    The log format puts a \x01 before each of the three header fields, so splitting the whole
    output on \x01 yields groups of three tokens per commit: sha, timestamp, subject followed
    by that commit's numstat block.
    """
    args = ["log", "--no-merges", "--numstat", "--format=%x01%H%x01%ct%x01%s"]
    if since:
        args.append(f"--since={since}")
    if until:
        args.append(f"--until={until}")
    raw = _run_git(repo, *args)
    tokens = raw.split("\x01")
    for i in range(1, len(tokens) - 2, 3):
        sha = tokens[i].strip()
        try:
            ts = int(tokens[i + 1].strip())
        except ValueError:
            continue
        body = tokens[i + 2].splitlines()
        if not body:
            continue
        subject = body[0]
        files = []
        for line in body[1:]:
            cols = line.split("\t")
            if len(cols) != 3:
                continue
            added, deleted, path = cols
            if added == "-" or deleted == "-":
                continue
            files.append((int(added), int(deleted), path))
        yield sha, ts, subject, files


def _branch_count(path: Path) -> tuple[int, int]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0, 0
    return len(BRANCH_WORDS.findall(text)), text.count("\n") + 1


def rank_hotspots(
    repo: Path,
    *,
    since: str | None = None,
    until: str | None = None,
    top: int = 15,
    read_cap: int = 400,
    now: datetime | None = None,
) -> list[FileStats]:
    repo = Path(repo).resolve()
    now = now or datetime.now(timezone.utc)
    stats: dict[str, FileStats] = {}

    for _sha, ts, subject, files in _commit_stream(repo, since, until):
        is_fix = bool(FIX_WORDS.search(subject))
        for added, deleted, path in files:
            if not _is_source(path):
                continue
            s = stats.get(path)
            if s is None:
                s = stats[path] = FileStats(path=path)
            s.commits += 1
            s.churn += added + deleted
            if is_fix:
                s.fixes += 1
                age = (now.timestamp() - ts) / 86400.0
                if s.last_fix_days is None or age < s.last_fix_days:
                    s.last_fix_days = age

    candidates = [s for s in stats.values() if s.fixes > 0]
    candidates.sort(key=lambda s: (-s.fixes, -s.churn))
    for s in candidates[:read_cap]:
        s.branches, s.lines = _branch_count(repo / s.path)

    def peak(values):
        return max(values) if values else 0.0

    max_fixes = peak([float(s.fixes) for s in candidates]) or 1.0
    max_ratio = peak([s.fix_ratio for s in candidates]) or 1.0
    max_branches = peak([float(s.branches) for s in candidates]) or 1.0

    for s in candidates:
        recency = 0.0
        if s.last_fix_days is not None:
            recency = max(0.0, 1.0 - min(s.last_fix_days, 365.0) / 365.0)
        s.parts = {
            "fixes": WEIGHTS["fixes"] * (s.fixes / max_fixes),
            "fix_ratio": WEIGHTS["fix_ratio"] * (s.fix_ratio / max_ratio),
            "branches": WEIGHTS["branches"] * (s.branches / max_branches),
            "recency": WEIGHTS["recency"] * recency,
        }
        s.score = round(sum(s.parts.values()) * 100, 1)

    candidates.sort(key=lambda s: (-s.score, -s.fixes, s.path))
    return candidates[:top]


def render(stats: list[FileStats], *, since: str | None, until: str | None) -> str:
    window = f"{since or 'start'} to {until or 'HEAD'}"
    if not stats:
        return f"No bug-fix commits found in {window}. Nothing to rank."
    from bugtrail import ui

    lines = [
        ui.heading("BUGTRAIL HOTSPOTS"),
        f"Window: {window}",
        "",
        f"{'score':>5}  {'fixes':>5}  {'fix%':>5}  {'branch':>6}  {'churn':>7}  file",
    ]
    from bugtrail import ui

    for s in stats:
        lines.append(
            f"{ui.score(s.score)}  {s.fixes:>5}  {s.fix_ratio * 100:>4.0f}%  "
            f"{s.branches:>6}  {s.churn:>7}  {s.path}"
        )
    lines += [
        "",
        "How to read this: score = 0.45*fix commits + 0.25*fix ratio + 0.20*branch keywords",
        "                      + 0.10*recency, each normalised across the files shown.",
        "Branch keywords are a proxy for decision density, not cyclomatic complexity.",
        "This ranks files for attention. It does not prove that a file is buggy.",
    ]
    return "\n".join(lines)
