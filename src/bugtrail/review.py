"""PR risk: what a reviewer needs from a diff, computed rather than guessed.

Every signal here is arithmetic over the diff, the repository and its history. Nothing calls a
model. The output names the files to read closely and says plainly what it did not check.
"""

from __future__ import annotations

import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from bugtrail.engines.hotspots import rank_hotspots
from bugtrail.engines.impact import impacted_tests, is_source, is_test_path

DEFINITION = re.compile(r"^-\s*(?:async\s+)?(?:def|function|class)\s+(\w+)")
MODULE_ASSIGN = re.compile(r"^-([A-Z_][A-Z0-9_]{2,})\s*=")
REMOVED_GUARD = re.compile(r"^-\s*(?:if\s+.*(?:is None|== None|not\s+\w+)|try:|except\b|raise\b)")
BROAD_EXCEPT = re.compile(r"^\+\s*except\s*(?:Exception|BaseException)?\s*(?:as\s+\w+)?\s*:")

SKIP_DIRS = {"tests", "test", "spec", "__tests__", "docs", "doc"}


@dataclass
class FileRisk:
    path: str
    changed: bool = True
    added: int = 0
    removed: int = 0
    hotspot: float = 0.0
    hotspot_fixes: int = 0
    removed_symbols: list[str] = field(default_factory=list)
    signature_changes: list[str] = field(default_factory=list)
    references: dict[str, dict[str, list[int]]] = field(default_factory=dict)
    test_references: dict[str, int] = field(default_factory=dict)
    removed_guards: int = 0
    broad_excepts: int = 0
    reasons: list[str] = field(default_factory=list)

    @property
    def score(self) -> float:
        score = 0.0
        if self.hotspot:
            score += 1.5
        if not self.changed:
            score += 2.5
        if any(self.references.values()):
            score += 2.0
        if self.signature_changes:
            score += 1.0
        if self.removed_guards:
            score += 0.5 * min(self.removed_guards, 3)
        if self.broad_excepts:
            score += 0.5 * min(self.broad_excepts, 2)
        if self.removed + self.added > 200:
            score += 0.5
        return round(score, 2)


@dataclass
class Review:
    base: str
    head: str
    files: list[FileRisk] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    total_tests: int = 0
    coverage: str = "not supplied"
    uncovered_changed: int = 0
    changed_tests: list[str] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)

    @property
    def flagged(self) -> list[FileRisk]:
        """Files worth reading, crash sites first.

        A file outside the diff that still references a removed symbol will break; the file that
        removed it will not. So the ordering puts untouched importers ahead of changed files, and
        the verdict line is what a skimmer reads.
        """
        risky = [f for f in self.files if f.score > 0]
        crash_sites = sorted([f for f in risky if not f.changed], key=lambda f: (-f.score, f.path))
        changed = sorted([f for f in risky if f.changed], key=lambda f: (-f.score, f.path))
        return crash_sites + changed


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True
    ).stdout


def changed_files(repo: Path, base: str, head: str) -> list[str]:
    out = _git(repo, "diff", "--name-only", f"{base}...{head}")
    return [line for line in out.splitlines() if line.strip()]


def diff_for(repo: Path, base: str, head: str, path: str) -> str:
    return _git(repo, "diff", "--unified=0", f"{base}...{head}", "--", path)


def _still_defined(repo: Path, path: str, symbol: str) -> bool:
    """True when the symbol is still defined in the file at HEAD, so the diff changed it."""
    try:
        text = (repo / path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    pattern = re.compile(
        rf"^\s*(?:async\s+)?(?:def|function|class)\s+{re.escape(symbol)}\b", re.MULTILINE
    )
    return bool(pattern.search(text))


def _references(repo: Path, symbol: str, defining_file: str) -> tuple[dict[str, list[int]], int]:
    """Where a removed symbol is still referenced: {file: [lines]}, plus a test-only count.

    The defining file is excluded, because a definition is not a use. References inside test files
    are counted separately rather than folded in, since a test mentioning a symbol is not a caller
    that will crash.
    """
    out = subprocess.run(
        ["git", "-C", str(repo), "grep", "-I", "-n", "-w", symbol, "--",
         "*.py", "*.js", "*.ts", "*.php", "*.go"],
        capture_output=True, text=True,
    ).stdout
    files: dict[str, list[int]] = {}
    test_refs = 0
    for line in out.splitlines():
        path, _, rest = line.partition(":")
        number, _, _content = rest.partition(":")
        path = path.replace("\\", "/")
        if path == defining_file or not number.isdigit():
            continue
        if is_test_path(path):
            test_refs += 1
            continue
        files.setdefault(path, []).append(int(number))
    return files, test_refs


def parse_coverage(path: Path) -> dict[str, set[int]]:
    """Cobertura-style XML: file -> covered line numbers."""
    covered: dict[str, set[int]] = {}
    tree = ET.parse(path)
    for cls in tree.iter("class"):
        filename = cls.get("filename") or ""
        lines = {int(line.get("number")) for line in cls.iter("line") if int(line.get("hits") or 0) > 0}
        if filename:
            covered.setdefault(filename.replace("\\", "/"), set()).update(lines)
    return covered


def _changed_line_numbers(diff: str) -> set[int]:
    numbers: set[int] = set()
    current = 0
    for line in diff.splitlines():
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)(?:,(\d+))?", line)
            if match:
                current = int(match.group(1))
            continue
        if line.startswith("+") and not line.startswith("+++"):
            numbers.add(current)
            current += 1
        elif line.startswith(" "):
            current += 1
    return numbers


def review(repo: Path, base: str, head: str, *, coverage_file: Path | None = None,
           hotspot_since: str | None = None) -> Review:
    repo = Path(repo)
    result = Review(base=base, head=head)
    paths = changed_files(repo, base, head)
    source_paths = [p for p in paths if is_source(p)]
    result.changed_tests = [p for p in paths if is_test_path(p)]

    hotspots = {s.path: s for s in rank_hotspots(repo, since=hotspot_since, top=200)}
    impact = impacted_tests(repo, source_paths)
    result.tests = impact.tests
    result.total_tests = impact.total_tests

    for path in source_paths:
        diff = diff_for(repo, base, head, path)
        risk = FileRisk(path=path)
        for line in diff.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                risk.added += 1
            elif line.startswith("-") and not line.startswith("---"):
                risk.removed += 1
            if REMOVED_GUARD.match(line):
                risk.removed_guards += 1
            if BROAD_EXCEPT.match(line):
                risk.broad_excepts += 1
            match = DEFINITION.match(line) or MODULE_ASSIGN.match(line)
            if match:
                symbol = match.group(1)
                if symbol not in risk.removed_symbols:
                    risk.removed_symbols.append(symbol)
        for symbol in list(risk.removed_symbols):
            if _still_defined(repo, path, symbol):
                # A type annotation, a default argument or a renamed parameter is a change, not a
                # deletion, and calling it a removal is the false positive that costs trust.
                risk.removed_symbols.remove(symbol)
                risk.signature_changes.append(symbol)
                continue
            files, test_refs = _references(repo, symbol, path)
            if files:
                risk.references[symbol] = files
            if test_refs:
                risk.test_references[symbol] = test_refs
        hot = hotspots.get(path)
        if hot is not None:
            risk.hotspot = hot.score
            risk.hotspot_fixes = hot.fixes
        if hot is not None:
            risk.reasons.append(f"hotspot: {hot.fixes} bug-fix commits touched it (score {hot.score})")
        for symbol in list(risk.signature_changes):
            risk.reasons.append(f"changes the signature of {symbol}; it is still defined here")
        # One symbol, one finding: the removal, where it still breaks, and the test-only count in
        # a single clause chain, however many reference sets contributed.
        for symbol in dict.fromkeys([*risk.references, *risk.test_references]):
            clauses = [f"removes {symbol}"]
            files = risk.references.get(symbol, {})
            if files:
                first = sorted(files)[0]
                lines = files[first]
                where = f"{first} line {lines[0]}" if lines else first
                others = len(files) - 1
                suffix = f" (+{others} other file{'s' if others != 1 else ''})" if others else ""
                clauses.append(f"still referenced in {where}{suffix}")
            tests = risk.test_references.get(symbol, 0)
            if tests:
                clauses.append(f"{tests} reference(s) left in tests only")
            risk.reasons.append("; ".join(clauses))
        if risk.removed_guards:
            risk.reasons.append(f"removes {risk.removed_guards} guard or error-handling line(s)")
        if risk.broad_excepts:
            risk.reasons.append(f"adds {risk.broad_excepts} broad except clause(s)")
        risk.reasons = list(dict.fromkeys(risk.reasons))
        result.files.append(risk)

    # A file that still imports something this diff removes is where the crash will be, so it
    # belongs in the verdict even though the diff never touched it.
    by_path = {risk.path: risk for risk in result.files}
    for risk in list(result.files):
        for symbol, files in risk.references.items():
            for ref_file, lines in files.items():
                affected = by_path.get(ref_file)
                if affected is None:
                    affected = FileRisk(path=ref_file, changed=False)
                    by_path[ref_file] = affected
                    result.files.append(affected)
                where = f" line {lines[0]}" if lines else ""
                affected.reasons.append(
                    f"imports {symbol}, which this diff removes from {risk.path} ({ref_file}{where})"
                )

    if coverage_file and Path(coverage_file).exists():
        covered = parse_coverage(Path(coverage_file))
        uncovered = 0
        for path in source_paths:
            diff = diff_for(repo, base, head, path)
            changed_lines = _changed_line_numbers(diff)
            if not changed_lines:
                continue
            hit = covered.get(path, set())
            uncovered += len(changed_lines - hit)
        result.uncovered_changed = uncovered
        result.coverage = f"supplied ({coverage_file})"
    else:
        result.coverage = "not supplied"

    result.checked = [
        "hotspot history of the changed files",
        "tests reachable from the changed files by imports",
        "symbols removed by the diff that are still referenced",
        "guard and broad-except changes in the diff",
        "changed lines against coverage, when a coverage report is supplied",
    ]
    result.not_checked = [
        "whether the change is correct, or whether it fixes what it claims",
        "anything a model would have to read to judge, such as intent or naming",
        "dynamic imports, plugin registries and data-driven tests",
        "coverage, when no report is supplied"
        if result.coverage == "not supplied"
        else "coverage outside the supplied report",
        "performance, security and dependency risk",
    ]
    return result


def render_markdown(r: Review) -> str:
    flagged = r.flagged
    lines = ["## BugTrail risk review", ""]
    if flagged:
        names = ", ".join(f"`{f.path}`" for f in flagged[:3])
        breaks = [f for f in flagged[:3] if not f.changed]
        lead = "**Read closely: " + names + ".**"
        if breaks:
            lead = ("**Read closely: " + names + ".** `" + breaks[0].path
                    + "` is not part of this diff and imports something it removes.")
        lines += [lead, ""]
    else:
        lines += ["**Nothing in this diff tripped a signal.** That is not a clean bill of health; it "
                  "means the computed checks below found nothing to say.", ""]

    if flagged:
        lines += ["| file | why |", "| --- | --- |"]
        for f in flagged[:8]:
            lines.append(f"| `{f.path}` | {'; '.join(f.reasons) or 'large diff'} |")
        lines.append("")

    if r.tests:
        shown = ", ".join(f"`{t}`" for t in r.tests[:10])
        more = f" and {len(r.tests) - 10} more" if len(r.tests) > 10 else ""
        lines += [f"**Tests to run first** ({len(r.tests)} of {r.total_tests} test files): {shown}{more}",
                  "This is a run order, not permission to skip the rest: it is import reachability, "
                  "so dynamic imports and data-driven tests can be missed.", ""]
    elif r.total_tests:
        lines += ["**No test file reaches the changed code by imports.** Either the change is not "
                  "covered, or the tests reach it in a way the graph cannot see.", ""]

    if r.coverage == "not supplied":
        lines += ["**Coverage:** no coverage report supplied, so changed-line coverage was not "
                  "checked. Pass a Cobertura XML to enable it.", ""]
    else:
        lines += [f"**Coverage:** {r.uncovered_changed} changed line(s) not covered by the supplied "
                  f"report ({r.coverage}).", ""]

    lines += ["<details><summary>What this checked</summary>", ""]
    lines += [f"- {item}" for item in r.checked]
    lines += ["", "</details>", "", "<details><summary>What this did not check</summary>", ""]
    lines += [f"- {item}" for item in r.not_checked]
    lines += ["", "</details>", "",
              "_Deterministic checks over the diff and the repository. No model was used, and no "
              "claim here is a probability._"]
    return "\n".join(lines)
