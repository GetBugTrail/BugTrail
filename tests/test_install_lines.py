"""Documented install lines must name the package the way pyproject.toml does.

A documented `pip install` that names a different project than the one we build is invisible to
every other test and fails on the visitor's first command. This reads the real name from
pyproject.toml and checks every documented install line against it.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = re.compile(r"pip install\s+(?:-q\s+)?\"?([A-Za-z0-9._-]+)(?:\[[^\]]*\])?(?:\s+@|\s|$)")


def project_name() -> str:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["project"]["name"]


def documented_installs() -> list[tuple[Path, int, str]]:
    """(file, line number, package name) for every documented pip install of this project."""
    found: list[tuple[Path, int, str]] = []
    targets = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
    for path in targets:
        if not path.exists():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in INSTALL.finditer(line):
                package = match.group(1)
                # Local editable installs of the repo itself are not a package name.
                if package in {".", "-e", "ruff"}:
                    continue
                found.append((path, number, package))
    return found


def test_documented_installs_use_the_real_package_name() -> None:
    expected = project_name()
    wrong = [
        f"{path.relative_to(ROOT)}:{number} installs {package!r}, package is {expected!r}"
        for path, number, package in documented_installs()
        if package not in {expected}
    ]
    assert not wrong, "; ".join(wrong)


def test_the_sweep_finds_the_documented_installs() -> None:
    """If the regex silently stops matching, the test above passes for the wrong reason."""
    packages = {package for _path, _line, package in documented_installs()}
    assert packages, "expected at least one documented install line"
    assert project_name() in packages


def test_the_workflow_installs_the_real_name() -> None:
    workflow = (ROOT / ".github" / "workflows" / "pr-risk.yml").read_text(encoding="utf-8")
    match = re.search(r'pip install\s+-q\s+"([A-Za-z0-9._-]+)\s+@', workflow)
    assert match, "expected the PR workflow to install the package from a ref"
    assert match.group(1) == project_name()
