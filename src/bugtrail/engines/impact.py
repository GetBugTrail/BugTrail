"""Test impact: which tests does this change touch?

Deterministic and local. The graph is built from the repository's own imports: a test is
impacted when it reaches, through imports, a file the change touched. No coverage artifact and
no model are involved, which is also why recall is reported rather than assumed.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

SOURCE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".php", ".rb"}
TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "testing"}
TEST_FILE = re.compile(r"(^test_.*\.py$|.*_test\.py$|.*_test\.go$|.*\.(test|spec)\.(js|jsx|ts|tsx)$)")

PY_IMPORT = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.MULTILINE)
JS_IMPORT = re.compile(r"""(?:from\s+['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\))""")
PHP_USE = re.compile(r"^\s*use\s+([\w\\]+);", re.MULTILINE)


@dataclass
class Impact:
    changed: list[str]
    tests: list[str] = field(default_factory=list)
    total_tests: int = 0
    reasons: dict[str, list[str]] = field(default_factory=dict)

    @property
    def fraction(self) -> float:
        return len(self.tests) / self.total_tests if self.total_tests else 0.0


def is_test_path(path: str) -> bool:
    parts = path.lower().split("/")
    if any(part in TEST_DIRS for part in parts[:-1]):
        return True
    return bool(TEST_FILE.match(parts[-1]))


def is_source(path: str) -> bool:
    return Path(path).suffix in SOURCE_EXT and not is_test_path(path)


SOURCE_ROOTS = ("src",)


def _python_module_index(files: list[str], source_roots: tuple[str, ...] = SOURCE_ROOTS) -> dict[str, str]:
    """Map a dotted module name to its file, e.g. sklearn.utils.validation -> that .py.

    A repository using a source layout keeps its package under a root such as ``src/``, so the
    path-derived name is ``src.pkg.mod`` while the code imports ``pkg.mod``. Each file is indexed
    under both names, otherwise nothing a test imports ever matches and every selection is empty.
    """
    index: dict[str, str] = {}
    for path in files:
        if not path.endswith(".py"):
            continue
        stem = path[:-3]
        if stem.endswith("/__init__"):
            stem = stem[: -len("/__init__")]
        dotted = stem.replace("/", ".")
        index[dotted] = path
        for root in source_roots:
            prefix = f"{root}."
            if dotted.startswith(prefix):
                index.setdefault(dotted[len(prefix) :], path)
    return index


def _python_imports(path: Path, module: str, index: dict[str, str]) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    package = module.rsplit(".", 1)[0] if "." in module else ""
    found: set[str] = set()
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level and package:
                parts = package.split(".")
                base = ".".join(parts[: max(1, len(parts) - node.level + 1)] + ([base] if base else []))
            names = [base] + [f"{base}.{alias.name}" if base else alias.name for alias in node.names]
        for name in names:
            if name in index:
                found.add(index[name])
                continue
            for candidate in (name, name.rsplit(".", 1)[0] if "." in name else ""):
                if candidate and candidate in index:
                    found.add(index[candidate])
                    break
    return found


def _text_imports(path: Path, files: set[str]) -> set[str]:
    """Import-ish references for the non-Python adapters, matched by path suffix."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    found: set[str] = set()
    for pattern in (JS_IMPORT, PHP_USE):
        for match in pattern.finditer(text):
            ref = (match.group(1) or "").strip()
            if not ref:
                continue
            tail = ref.replace("\\", "/").lstrip("./")
            for candidate in files:
                stem = candidate.rsplit(".", 1)[0]
                if tail and (stem.endswith(tail) or tail.endswith(stem)):
                    found.add(candidate)
                    break
    return found


def build_graph(repo: Path, files: list[str]) -> dict[str, set[str]]:
    """file -> files it imports directly."""
    file_set = set(files)
    module_index = _python_module_index(files)
    graph: dict[str, set[str]] = {}
    for rel in files:
        path = repo / rel
        if not path.is_file():
            continue
        if rel.endswith(".py"):
            module = next((m for m, f in module_index.items() if f == rel), "")
            graph[rel] = _python_imports(path, module, module_index)
        else:
            graph[rel] = _text_imports(path, file_set)
    return graph


def reachable(graph: dict[str, set[str]], start: str, depth: int = 8) -> set[str]:
    seen: set[str] = set()
    frontier = {start}
    for _ in range(depth):
        nxt: set[str] = set()
        for node in frontier:
            for dep in graph.get(node, ()):
                if dep not in seen:
                    seen.add(dep)
                    nxt.add(dep)
        if not nxt:
            break
        frontier = nxt
    return seen


def impacted_tests(repo: Path, changed: list[str], *, depth: int = 8) -> Impact:
    all_files = [
        str(p.relative_to(repo)).replace("\\", "/")
        for p in repo.rglob("*")
        if p.is_file() and Path(p).suffix in SOURCE_EXT and ".git" not in p.parts
    ]
    tests = [f for f in all_files if is_test_path(f)]
    graph = build_graph(repo, all_files)
    changed_set = set(changed)
    result = Impact(changed=sorted(changed_set), total_tests=len(tests))
    for test in tests:
        hits = reachable(graph, test, depth) & changed_set
        if hits:
            result.tests.append(test)
            result.reasons[test] = sorted(hits)
    # A test file that changed is impacted by definition; the graph cannot see that on its own
    # because it only walks from tests towards source.
    for test in sorted(changed_set & set(tests)):
        if test not in result.reasons:
            result.tests.append(test)
            result.reasons[test] = ["changed in this diff"]
    result.tests.sort()
    return result


def render(impact: Impact) -> str:
    if not impact.changed:
        return "No changed files given, nothing to select."
    from bugtrail import ui

    lines = [
        ui.heading("BUGTRAIL TEST IMPACT"),
        f"{len(impact.changed)} changed file(s), {impact.total_tests} test file(s) in the repo",
        "",
        f"selected {len(impact.tests)} test file(s) "
        f"({impact.fraction * 100:.0f}% of the suite)",
    ]
    for test in impact.tests[:40]:
        via = ", ".join(impact.reasons[test][:3])
        lines.append(f"  {test}  <- {via}")
    if len(impact.tests) > 40:
        lines.append(f"  ... and {len(impact.tests) - 40} more")
    if not impact.tests:
        lines.append("  nothing selected: no test reaches the changed files through imports")
    lines += [
        "",
        "Selection is by import reachability from each test file. It misses dynamic imports,",
        "plugin registries and data-driven tests, so treat the selection as a floor on what to",
        "run, not a proof that the rest is safe.",
    ]
    return "\n".join(lines)
