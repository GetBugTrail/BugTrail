"""The version the CLI prints must be the version the package declares.

A release tagged v1.1.0 that prints 1.0.0 is the first thing a stranger notices, and it is the kind
of mismatch no functional test catches.
"""

from __future__ import annotations

import importlib.metadata
import re
import tomllib
from pathlib import Path

from typer.testing import CliRunner

from bugtrail.cli import app

ROOT = Path(__file__).resolve().parents[1]


def declared_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["project"]["version"]


def test_cli_reports_the_declared_version() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0, result.output
    printed = re.search(r"bugtrail (\d+\.\d+\.\d+\S*)", result.output)
    assert printed, result.output
    assert printed.group(1) == declared_version(), (
        f"CLI prints {printed.group(1)}, pyproject declares {declared_version()}"
    )


def test_installed_metadata_matches_pyproject() -> None:
    """Catches a wheel built from a different version than the tree declares."""
    try:
        installed = importlib.metadata.version("getbugtrail")
    except importlib.metadata.PackageNotFoundError:  # pragma: no cover - not installed
        return
    assert installed == declared_version(), (
        f"installed dist is {installed}, pyproject declares {declared_version()}; "
        "reinstall the editable package"
    )


def test_version_is_not_behind_the_newest_tag() -> None:
    """A tag ahead of pyproject is the exact drift that produced 1.0.0 on a 1.1.0 release."""
    import subprocess

    out = subprocess.run(["git", "-C", str(ROOT), "tag", "--list", "v*"], capture_output=True, text=True).stdout
    tags = []
    for line in out.split():
        match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", line)
        if match:
            tags.append(tuple(int(part) for part in match.groups()))
    if not tags:
        return
    newest = max(tags)
    declared = tuple(int(part) for part in declared_version().split(".")[:3])
    assert declared >= newest, f"pyproject is {declared_version()}, newest tag is v{'.'.join(map(str, newest))}"
