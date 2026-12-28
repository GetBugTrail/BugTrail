"""EvidenceEngine — deterministic collection of every piece of evidence.

Raw input (error text, git history) -> language-agnostic Evidence in a graph.
No AI is involved anywhere in this module.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from bugtrail.adapters.registry import parse_stacktrace
from bugtrail.evidence.graph import (
    REL_DB_TO_EXCEPTION,
    REL_DEP_TO_EXCEPTION,
    REL_FILE_MODIFIED_BY,
    REL_LOG_TO_EXCEPTION,
    REL_REQUEST_TO_EXCEPTION,
    EvidenceGraph,
)
from bugtrail.evidence.models import Evidence

DB_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"duplicate entry", re.IGNORECASE), "Unique constraint violation (duplicate entry)"),
    (re.compile(r"integrity constraint", re.IGNORECASE), "Integrity constraint violation"),
    (re.compile(r"foreign key", re.IGNORECASE), "Foreign key constraint violation"),
    (re.compile(r"deadlock", re.IGNORECASE), "Deadlock detected"),
    (re.compile(r"null value in column", re.IGNORECASE), "NOT NULL constraint violation"),
]

# Log-shaped lines inside pasted error text: optional timestamp, then the
# line's own text is a `[timestamp] source.LEVEL: message` (Laravel) entry.
# ORDER NOTE: `source` is captured before `level` so "app.ERROR: ..." parses.
LOG_PATTERNS: list[re.Pattern] = [
    re.compile(
        r"^\s*(?P<prefix>\[[^\]]*\]\s*)?"
        r"(?P<source>[\w./\-]+\.)?"
        r"(?P<level>ERROR|WARN|WARNING|INFO|DEBUG|CRITICAL|FATAL)\s*[:\-]\s*"
        r"(?P<message>.*)$",
        re.IGNORECASE,
    ),
]

# HTTP request line carried in error text, e.g. "POST /api/orders HTTP/1.1".
# A request line, not a verb in prose. HTTP methods are written in capitals and
# the target starts with a slash; without both rules a traceback mentioning a
# function called "post" produced "Request: POST total" out of nowhere.
REQUEST_PATTERN = re.compile(
    r"(?<![A-Za-z])(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(/[^\s\"']*)"
)

TIMESTAMP_PATTERN = re.compile(r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)")

# A missing symbol the error message names, e.g. "discountRate is not a
# function". Used to find commits whose diff removed that symbol (API break).
MISSING_SYMBOL_PATTERNS: list[re.Pattern] = [
    re.compile(r"cannot import name ['\"]([\w]+)['\"]", re.IGNORECASE),
    re.compile(r"(\w+) is not a function", re.IGNORECASE),
    re.compile(r"has no attribute ['\"]([\w.]+)['\"]", re.IGNORECASE),
    re.compile(r"['\"]([\w]+)['\"] is not defined", re.IGNORECASE),
    re.compile(r"Call to undefined method [\w\\\\]+::([\w]+)", re.IGNORECASE),
]

RECENT_COMMIT_WINDOW = 20

# Source files only: the identifier fallback must never blame a README or a
# TOML file for a code bug, however well the word matches.
SOURCE_EXTENSIONS = frozenset(
    {
        ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".php",
        ".go", ".rb", ".java", ".kt", ".rs", ".c", ".h", ".cc", ".cpp", ".cs",
        ".swift", ".scala", ".ex", ".exs",
    }
)

# A commit that touched hundreds of files (a branch merge, a giant feature
# commit) must not win the ranking by volume alone, so only the first handful
# of changed files contribute strength. Merge commits contribute nothing at
# all — they introduce no changes of their own.
MAX_FILES_SCORED_PER_COMMIT = 20

# Dependency manifests searched in the repo root; used both for the declared
# status of a missing dependency and as a blame fallback when every stack
# frame lives outside the repo (node_modules, vendor, site-packages).
MANIFEST_FILES: tuple[str, ...] = (
    "package.json",
    "composer.json",
    "requirements.txt",
    "pyproject.toml",
    "go.mod",
)

# Patterns yield the missing package/module name. Group 1 is the module;
# the "cannot import name X from pkg" pattern puts the *package* in group 2
# because the import name itself is never a declared dependency.
MISSING_DEP_PATTERNS: list[tuple[re.Pattern, int]] = [
    (re.compile(r"No module named ['\"]([^'\"]+)['\"]", re.IGNORECASE), 1),
    (re.compile(r"Cannot find module ['\"]([^'\"]+)['\"]", re.IGNORECASE), 1),
    (re.compile(r"Class ['\"]([^'\"]+)['\"] not found", re.IGNORECASE), 1),
    (
        re.compile(
            r"cannot import name ['\"]([^'\"]+)['\"] from ['\"]([^'\"]+)['\"]",
            re.IGNORECASE,
        ),
        2,
    ),
]


# Directories that are never the user's own source code: VCS data, build
# output, virtualenvs, dependency trees, tool state.
_SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".bugtrail",
    "dist",
    "build",
}

_INDEX_CACHE: dict[str, dict] = {}


def _repo_index(repo_root: Path) -> dict:
    """Index the repo's files once per root: full relative paths and tails.

    Stack traces come from other machines, so the only reliable way to map a
    frame onto this checkout is by path suffix. ``files`` answers the exact and
    suffix lookups; ``tail`` (last two components -> full paths) resolves the
    ``site-packages`` / ``vendor`` / ``src`` layouts that suffixes alone miss.
    """
    key = str(repo_root.resolve())
    cached = _INDEX_CACHE.get(key)
    if cached is not None:
        return cached

    files: set[str] = set()
    tail: dict[str, list[str]] = {}
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for name in filenames:
            rel = (Path(dirpath) / name).relative_to(repo_root).as_posix()
            files.add(rel)
            parts = rel.split("/")
            if len(parts) >= 2:
                tail.setdefault("/".join(parts[-2:]), []).append(rel)

    index = {"files": files, "tail": tail}
    _INDEX_CACHE[key] = index
    return index


def resolve_repo_path(repo_root: Path, raw: Path) -> str | None:
    """Map a stack-trace file path onto a repo-relative path, or None.

    Traces arrive from containers (``/app/src/x.py``), CI runners
    (``/home/runner/work/repo/repo/x.py``), Windows machines
    (``C:\\proj\\x.py``) and other people's laptops. Absolute paths are
    therefore the normal case, not the edge case: match the longest suffix of
    the frame path that exists in the repo instead of assuming the path was
    produced here.
    """
    text = str(raw).replace("\\", "/")
    text = re.sub(r"^[A-Za-z]:/", "", text)  # Windows drive letter
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts:
        return None

    index = _repo_index(repo_root)
    files: set[str] = index["files"]

    # Longest suffix first: the more of the frame path we keep, the less
    # likely we are to pick a same-named file from an unrelated directory.
    for start in range(0, len(parts)):
        suffix = "/".join(parts[start:])
        if suffix in files:
            return suffix

    # Installed / vendored layouts: ".../site-packages/flask/app.py" or
    # ".../node_modules/left-pad/index.js" against a repo that keeps the same
    # file under src/ or packages/. Only an unambiguous match counts.
    if len(parts) >= 2:
        matches = index["tail"].get("/".join(parts[-2:]), [])
        if len(matches) == 1:
            return matches[0]
    return None


def normalize_ts(raw: str) -> str | None:
    """Parse an ISO-ish timestamp into a comparable ``YYYY-MM-DDTHH:MM[:SS]`` string."""
    match = TIMESTAMP_PATTERN.search(raw)
    if not match:
        return None
    value = match.group(1)
    if "T" not in value:
        value = value.replace(" ", "T", 1)
    return value


def extract_log_lines(error_text: str) -> list[dict]:
    """Deterministic scan of pasted error text for log-shaped lines."""
    entries: list[dict] = []
    for line_no, line in enumerate(error_text.splitlines(), start=1):
        for pattern in LOG_PATTERNS:
            match = pattern.match(line)
            if not match:
                continue
            entries.append(
                {
                    "level": match.group("level").upper(),
                    "message": match.group("message").strip(),
                    "line": line_no,
                    "source": (match.groupdict().get("source") or "").rstrip("."),
                    "ts": normalize_ts(match.group("prefix") or ""),
                }
            )
            break
    return entries


def extract_missing_symbol(error_text: str) -> str | None:
    """The symbol the error says is missing/not a function, or None."""
    for pattern in MISSING_SYMBOL_PATTERNS:
        match = pattern.search(error_text)
        if match:
            return match.group(1)
    return None


ERROR_SUBJECT_PATTERNS: list[re.Pattern] = [
    re.compile(r"([A-Za-z_]\w*)\(\) (?:got|takes|missing|unexpected)", re.IGNORECASE),
    re.compile(r"name ['\"]([\w]+)['\"] is not defined", re.IGNORECASE),
    re.compile(r"object has no attribute ['\"]([\w]+)['\"]", re.IGNORECASE),
]


def extract_error_subject(error_text: str) -> str | None:
    """The function or name the error is about, if it names one."""
    for pattern in ERROR_SUBJECT_PATTERNS:
        match = pattern.search(error_text)
        if match:
            return match.group(1)
    return None


NAMED_TOKEN_PATTERNS: list[re.Pattern] = [
    re.compile(r"has no attribute ['\"]([\w]+)['\"]", re.IGNORECASE),
    re.compile(r"unexpected keyword argument ['\"]([\w]+)['\"]", re.IGNORECASE),
    re.compile(r"missing \d+ required (?:positional )?argument: ['\"]([\w]+)['\"]", re.IGNORECASE),
]


def extract_named_token(error_text: str) -> str | None:
    """A symbol the error names in prose, when there is no usable frame."""
    for pattern in NAMED_TOKEN_PATTERNS:
        match = pattern.search(error_text)
        if match:
            return match.group(1)
    return None


def extract_missing_dependency(error_text: str) -> str | None:
    """Package/module name the error says is missing, or None."""
    for pattern, group in MISSING_DEP_PATTERNS:
        match = pattern.search(error_text)
        if match:
            return _top_level(match.group(group))
    return None


def _top_level(name: str) -> str:
    """'@scope/pkg/sub.module' -> '@scope/pkg', 'requests.foo' -> 'requests'."""
    name = name.strip()
    if name.startswith("@"):
        parts = name.split("/", 1)
        if len(parts) == 2:
            return f"{parts[0]}/{parts[1].split('.')[0].split('/')[0]}"
        return name
    return name.split(".")[0]


DEPLOY_PATTERN = re.compile(r"\bdeploy(?:ed|ing|s)?\b", re.IGNORECASE)
ERROR_LEVELS = {"ERROR", "CRITICAL", "FATAL"}


def build_timeline(graph: EvidenceGraph) -> list[dict]:
    """Chronological dated facts: timestamped log lines plus the exception.

    Only entries with a parseable timestamp are included; the exception is
    appended last. Deploy markers are log lines that mention a deployment.
    Returns an empty list when there is no temporal signal.
    """
    events: list[dict] = []
    for node in graph.of_kind("log"):
        ts = node.data.get("ts")
        if not ts:
            continue
        events.append(
            {
                "ts": ts,
                "level": node.data.get("level"),
                "message": node.data.get("message", ""),
                "deploy": bool(DEPLOY_PATTERN.search(node.data.get("message", ""))),
            }
        )
    if not events:
        return []
    events.sort(key=lambda event: event["ts"])
    for exc in graph.exceptions():
        events.append(
            {
                "ts": "",
                "level": "EXCEPTION",
                "message": f"{exc.data.get('name')}: {exc.data.get('message', '')}",
                "deploy": False,
            }
        )
    return events


def timeline_summary(timeline: list[dict]) -> str | None:
    """Summarize the ok-before-failure / deploy relationship, or None."""
    failure = next(
        (
            index
            for index, event in enumerate(timeline)
            if event.get("level") in ERROR_LEVELS or event.get("level") == "EXCEPTION"
        ),
        None,
    )
    if failure is None:
        return None
    before = timeline[:failure]
    ok = [event for event in before if event.get("deploy") is False]
    deploys = [event for event in before if event.get("deploy")]
    parts: list[str] = []
    if ok:
        count = len(ok)
        parts.append(f"{count} ok event{'s' if count != 1 else ''} before first failure")
    if deploys:
        parts.append(f"first failure after {deploys[-1]['message']}")
    return " · ".join(parts) if parts else None


def parse_manifest_names(repo_root: Path, manifest: str) -> list[str]:
    """Top-level dependency names declared in a root manifest, best effort."""
    path = repo_root / manifest
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    if manifest == "package.json":
        return list(_json_object(text, "dependencies", "devDependencies"))
    if manifest == "composer.json":
        return list(_json_object(text, "require", "require-dev"))
    if manifest == "requirements.txt":
        names = []
        for line in text.splitlines():
            clean = line.strip()
            if not clean or clean.startswith(("#", "-")):
                continue
            names.append(re.split(r"[=<>~!;\s]", clean, maxsplit=1)[0].strip())
        return names
    if manifest == "pyproject.toml":
        names = []
        in_deps = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("dependencies") and "=" in stripped:
                in_deps = True
                continue
            if in_deps:
                if stripped.startswith("["):
                    in_deps = False
                elif stripped.startswith("]"):
                    in_deps = False
                elif stripped:
                    match = re.match(r"['\"]([\w.\-]+)['\"]", stripped.lstrip("- "))
                    if match:
                        names.append(match.group(1))
        return names
    if manifest == "go.mod":
        names: list[str] = []
        in_block = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("require"):
                rest = stripped[len("require"):].strip()
                if rest.startswith("(") or not rest:
                    in_block = True
                elif rest:
                    names.append(rest.split()[0])
                continue
            if in_block:
                if stripped == ")":
                    in_block = False
                elif stripped:
                    names.append(stripped.split()[0])
        return names
    return []


def _json_object(text: str, *keys: str) -> dict:
    try:
        import json

        data = json.loads(text)
    except (ValueError, TypeError):
        return {}
    merged: dict = {}
    for key in keys:
        merged.update(data.get(key, {}) or {})
    return merged


class EvidenceEngine:
    def __init__(self, repo_root: Path, git, commit_window: int = RECENT_COMMIT_WINDOW):
        self.repo_root = repo_root
        self.git = git
        # How many recent commits the global scan considers. -1 means "deep":
        # skip the (expensive) global loop and lean on per-file history instead.
        self.commit_window = commit_window

    def collect_error(self, graph: EvidenceGraph, error_text: str) -> Evidence | None:
        exc = parse_stacktrace(error_text)
        if exc is not None:
            symbol = extract_missing_symbol(error_text)
            if symbol:
                exc.data["missing_symbol"] = symbol
            self._normalize_frames(exc)
            graph.add_exception_with_frames(exc)
            self.add_database_evidence(graph)
            self.add_log_evidence(graph, error_text)
            self.detect_request(graph, error_text)
            self.detect_dependencies(graph, error_text)
            self.attach_identifier_fallback(graph, error_text)
        return exc

    def _normalize_frames(self, exc) -> None:
        """Rewrite frame paths to repo-relative ones and record what is left.

        Traces arrive from containers, CI runners and other people's machines,
        so a raw frame path rarely matches this checkout. Each frame that maps
        onto a repo file is rewritten to that relative path, which keeps every
        later message, report line and AI prompt consistent. Frames that map
        onto nothing (installed packages, other machines) are counted, and the
        report says so instead of a bare "no strong root cause".
        """
        resolved: list[str] = []
        unresolved: list[str] = []
        for raw in exc.data.get("frames", []):
            path = raw.get("file") or ""
            rel = resolve_repo_path(self.repo_root, Path(path)) if path else None
            if rel is None:
                unresolved.append(path)
                continue
            resolved.append(rel)
            raw["raw_file"] = path
            raw["file"] = rel
        exc.data["resolved_frame_count"] = len(resolved)
        if unresolved:
            exc.data["unresolved_frames"] = [
                "/".join(path.replace("\\", "/").split("/")[-2:]) for path in unresolved
            ]

    def detect_request(self, graph: EvidenceGraph, error_text: str) -> None:
        """Record HTTP request context (e.g. ``POST /api/orders HTTP/1.1``)."""
        match = REQUEST_PATTERN.search(error_text)
        if match:
            request = graph.add_request(match.group(1).upper(), match.group(2))
            for exc in graph.exceptions():
                graph.link(request.id, REL_REQUEST_TO_EXCEPTION, exc.id)

    def attach_file_history(self, graph: EvidenceGraph, frame_files: set[str], depth: int = 5) -> None:
        """Give recent commits that touched a frame file a modest score.

        Used only when exact-line blame for that file is unreliable — a later
        cosmetic reformat masked the line, or the line is not blamable. The
        true culprit may then sit outside the recent-commit window, so a few
        commits from the file's own history are surfaced as suspects: weaker
        than a direct blame, stronger than a random change. A deep scan
        (``--all``) raises the per-file depth so old culprits still surface.
        """
        if not frame_files:
            return
        file_history = getattr(self.git, "file_history", None)
        if file_history is None:
            return
        for rel in frame_files:
            for info in file_history(rel, depth):
                node = graph.file_node(rel)
                commit = graph.ensure_commit(
                    info["sha"],
                    info["message"],
                    author=info["author"],
                    date=info["date"],
                )
                graph.link(node.id, REL_FILE_MODIFIED_BY, commit.id)
                strength = node.data.setdefault("commit_strength", {})
                strength[info["sha"]] = max(strength.get(info["sha"], 0.0), 0.4)

    def _innermost_resolved_frames(self, graph: EvidenceGraph) -> set[str]:
        """The deepest frame of each exception chain that maps onto a repo file.

        Stack-trace formats disagree on frame order, so each exception records
        whether its frames are innermost-first (V8, PHP) or outermost-first
        (Python). Whichever end is the raise site, its commit wins strength
        ties: the line where the exception actually propagated is a better
        lead than an outer call-site frame.
        """
        innermost: set[str] = set()
        for exc in graph.exceptions():
            resolved: list[str] = []
            for raw in exc.data.get("frames", []):
                rel = resolve_repo_path(self.repo_root, Path(raw.get("file", "")))
                if rel is not None:
                    resolved.append(rel)
            if not resolved:
                continue
            if exc.data.get("frames_innermost_first"):
                innermost.add(resolved[0])
            else:
                innermost.add(resolved[-1])
        return innermost

    def _is_local_module(self, name: str) -> bool:
        """True when `name` is a package or module inside this repository."""
        top = name.split(".")[0].split("/")[0]
        if not top:
            return False
        for candidate in (top, top + ".py"):
            if (self.repo_root / candidate).exists():
                return True
        return any(
            (self.repo_root / path).exists()
            for path in (f"src/{top}", f"src/{top}.py", f"app/{top}", f"app/{top}.py")
        )

    def detect_dependencies(self, graph: EvidenceGraph, error_text: str) -> None:
        """Record dependency evidence for missing-module errors.

        If the error names a dependency the repo does not declare, link that
        to the exception. When every stack frame lives outside the repo (e.g.
        node_modules) and nothing else is blamable, point the detective at the
        commit that last touched the dependency manifest.
        """
        missing = extract_missing_dependency(error_text)
        if missing is not None and self._is_local_module(missing):
            # "cannot import name 'x' from 'app.pricing'" names the project's
            # own package. That is a broken import inside the repo, not a
            # dependency the manifest should have declared.
            missing = None
        manifests = [name for name in MANIFEST_FILES if (self.repo_root / name).exists()]
        if missing is None and not manifests:
            return

        declared: bool | None = None
        if missing is not None:
            declared = False
            manifest = ""
            for name in manifests:
                if missing.lower() in {n.lower() for n in parse_manifest_names(self.repo_root, name)}:
                    declared = True
                    manifest = name
                    break
            if not declared and manifests:
                manifest = manifests[0]
            dep = graph.add_dependency(missing, declared=declared, manifest=manifest)
            for exc in graph.exceptions():
                graph.link(dep.id, REL_DEP_TO_EXCEPTION, exc.id)

        if missing is not None and manifests and (declared is False or not self._any_resolved_frame(graph)):
            # Two cases lead here. The dependency the error names is gone from
            # the manifest — then the manifest's last change is the direct
            # cause, and a resolvable call site in the trace would only point
            # at the file that still calls it. Or no repo frame is blamable at
            # all (site-packages/node_modules/vendor the whole way down), so
            # the manifest's last change is the best lead left, whether the
            # module was dropped or its version was bumped.
            target = manifests[0]
            node = graph.file_node(target)
            node.data["manifest_signal"] = True
            frames = node.data.setdefault("frames", [])
            pseudo = {"file": target, "line": 1, "fn": None}
            if pseudo not in frames:
                frames.append(pseudo)

    def attach_identifier_fallback(self, graph: EvidenceGraph, error_text: str) -> None:
        """When no frame maps into the repo, follow the symbol the error names.

        Most real bug reports are like this: the traceback is user code plus a
        library the repo does not contain, so blame has nothing to bite on. The
        error still names something ("has no attribute 'astype'", "unexpected
        keyword argument 'sample_weight'"), and the commits that changed that
        name are the only leads the repository can offer. They are weak leads
        and are scored as such - never presented as a root cause.
        """
        if self._any_resolved_frame(graph):
            return
        if not getattr(self.git, "available", False):
            return
        symbol = extract_missing_symbol(error_text) or extract_named_token(error_text)
        if not symbol:
            return
        commits = getattr(self.git, "commits_touching", None)
        if commits is None:
            return
        recent = {info["sha"]: info for info in self.git.recent_commits(30)}
        # The function the error is about beats the keyword it complains about:
        # "cart_total() got an unexpected keyword argument 'code'" should follow
        # cart_total, not every commit that ever wrote the word "code".
        subject = extract_error_subject(error_text)
        shas = commits(subject, 30)[:5] if subject else []
        if not shas:
            shas = commits(symbol, 30)[:5]
        for sha in shas:
            info = recent.get(sha)
            if info is None:
                continue
            commit = graph.ensure_commit(
                sha, info["message"], author=info["author"], date=info["date"]
            )
            files = getattr(self.git, "files_in_commit", None) or self.git.changed_files
            for index, rel in enumerate(files(sha)):
                if index >= MAX_FILES_SCORED_PER_COMMIT:
                    break
                if Path(rel).suffix.lower() not in SOURCE_EXTENSIONS or self._is_empty_file(sha, rel):
                    # A common word like "code" matches a commit that added a
                    # markdown file or a config. A Python bug is not caused by
                    # a docs commit, so only source files can carry this lead.
                    continue
                node = graph.file_node(rel)
                node.data["identifier_fallback"] = symbol
                # The detective only ranks files that carry a frame; this lead
                # comes from the error's prose, so give the file a stand-in.
                frames = node.data.setdefault("frames", [])
                pseudo = {"file": rel, "line": 1, "fn": None, "synthetic": True}
                if pseudo not in frames:
                    frames.append(pseudo)
                graph.link(node.id, REL_FILE_MODIFIED_BY, commit.id)
                strength = node.data.setdefault("commit_strength", {})
                strength[sha] = max(strength.get(sha, 0.0), 0.3)

    def _is_empty_file(self, sha: str, rel: str) -> bool:
        """True when the file has no content at that commit (package markers)."""
        show = getattr(self.git, "file_at_commit", None)
        if show is None:
            return False
        return not (show(sha, rel) or "").strip()

    def _any_resolved_frame(self, graph: EvidenceGraph) -> bool:
        """True when at least one stack frame maps onto a real repo file."""
        for node in graph.of_kind("file"):
            for frame in node.data.get("frames") or []:
                raw = frame.get("file")
                if raw and resolve_repo_path(self.repo_root, Path(raw)) is not None:
                    return True
        return False

    def add_log_evidence(self, graph: EvidenceGraph, error_text: str) -> None:
        for entry in extract_log_lines(error_text):
            node = graph.add_log(
                entry["level"],
                entry["message"],
                line=entry["line"],
                source=entry["source"],
                ts=entry["ts"] or "",
            )
            for exc in graph.exceptions():
                graph.link(node.id, REL_LOG_TO_EXCEPTION, exc.id)

    def add_database_evidence(self, graph: EvidenceGraph) -> Evidence | None:
        for exc in graph.exceptions():
            message = exc.data.get("message", "")
            for pattern, description in DB_PATTERNS:
                if pattern.search(message):
                    db = graph.add_database_query(description)
                    graph.link(db.id, REL_DB_TO_EXCEPTION, exc.id)
                    graph.link(exc.id, REL_DB_TO_EXCEPTION, db.id)
                    return db
        return None

    def attach_git(self, graph: EvidenceGraph) -> None:
        """Blame every frame line and note commits that touched those files."""
        if not self.git.available:
            return
        innermost = self._innermost_resolved_frames(graph)
        resolved_frame_files: set[str] = set()
        unreliable_blame: set[str] = set()
        for node in graph.of_kind("file"):
            for frame in node.data.get("frames") or []:
                raw = frame.get("file")
                if not raw:
                    continue
                rel = resolve_repo_path(self.repo_root, Path(raw))
                if rel is None:
                    continue
                resolved_frame_files.add(rel)
                blamed = self.git.blame_line(rel, frame["line"])
                if blamed:
                    commit = graph.ensure_commit(
                        blamed["sha"],
                        blamed["message"],
                        author=blamed["author"],
                        date=blamed["date"],
                    )
                    graph.link(node.id, REL_FILE_MODIFIED_BY, commit.id)
                    strength = node.data.setdefault("commit_strength", {})
                    strength[blamed["sha"]] = max(strength.get(blamed["sha"], 0.0), 1.0)
                    if rel in innermost:
                        node.data["innermost"] = True
                    cosmetic = bool(
                        getattr(self.git, "is_whitespace_only", None)
                        and self.git.is_whitespace_only(blamed["sha"])
                    )
                    if cosmetic:
                        unreliable_blame.add(rel)
                    else:
                        unreliable_blame.discard(rel)
                else:
                    unreliable_blame.add(rel)
        if self.commit_window > 0:
            for info in self.git.recent_commits(self.commit_window):
                sha = info["sha"]
                commit = graph.ensure_commit(
                    sha, info["message"], author=info["author"], date=info["date"]
                )
                if len(info.get("parents") or []) > 1:
                    commit.data["merge"] = True
                    continue
                cosmetic = bool(getattr(self.git, "is_whitespace_only", None) and self.git.is_whitespace_only(sha))
                base = 0.1 if cosmetic else 0.4
                for index, rel in enumerate(self.git.changed_files(sha)):
                    node = graph.file_node(rel)
                    if cosmetic:
                        commit.data["cosmetic"] = True
                    graph.link(node.id, REL_FILE_MODIFIED_BY, commit.id)
                    if index >= MAX_FILES_SCORED_PER_COMMIT:
                        continue
                    strength = node.data.setdefault("commit_strength", {})
                    strength[sha] = max(strength.get(sha, 0.0), base)
        depth = 200 if self.commit_window < 0 else 5
        self.attach_file_history(graph, resolved_frame_files & unreliable_blame, depth=depth)
