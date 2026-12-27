"""`bugtrail demo` — a bug you can watch being solved, with no repo of your own.

A stranger's first run is the whole adoption question: if they have to bring a
repo and a real trace before they see anything, most never see anything. This
builds a tiny git repository with a bug whose cause is *not* the newest commit,
runs the real investigation on it, and prints the real report. Nothing is faked
and nothing is stubbed: it is the same pipeline `investigate` uses.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from bugtrail.adapters.git import GitAdapter
from bugtrail.investigation.pipeline import run_investigation
from bugtrail.investigation.report import render_report

# The bug: a function is replaced by a new module, an old caller still imports
# it. Two later commits touch other files, so the newest change is innocent and
# "blame the last commit" would point at the wrong place. This is the shape
# BugTrail is built for.
FILES = {
    "app/__init__.py": "",
    "app/pricing.py": (
        "def apply_discount(total, code):\n"
        "    if code == 'SAVE10':\n"
        "        return total * 0.9\n"
        "    return total\n"
    ),
    "app/checkout.py": (
        "from app.pricing import apply_discount\n"
        "\n"
        "\n"
        "def checkout(cart):\n"
        "    total = sum(item['price'] for item in cart)\n"
        "    return apply_discount(total, cart[0].get('code', ''))\n"
    ),
}

COMMITS: tuple[tuple[str, dict[str, str]], ...] = (
    (
        "Add promo code endpoint",
        {
            "app/promo.py": (
                "from app.pricing import apply_discount\n"
                "\n"
                "\n"
                "def promo_preview(total, code):\n"
                "    return {'total': apply_discount(total, code)}\n"
            ),
        },
    ),
    (
        "Replace apply_discount with a promotions engine",
        {
            "app/pricing.py": (
                "PROMOTIONS = {'SAVE10': 0.1}\n"
                "\n"
                "\n"
                "def promotions(total, code):\n"
                "    return total * (1 - PROMOTIONS.get(code, 0))\n"
            ),
        },
    ),
    (
        "Update README",
        {"README.md": "# demo shop\n\nA tiny service used by `bugtrail demo`.\n"},
    ),
)

ERROR_TEXT = (
    "Traceback (most recent call last):\n"
    '  File "/app/app/checkout.py", line 6, in checkout\n'
    "    return apply_discount(total, cart[0].get('code', ''))\n"
    "ImportError: cannot import name 'apply_discount' from 'app.pricing' "
    "(/app/app/pricing.py)\n"
)


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def build_demo_repo(root: Path) -> None:
    """Materialize the demo repository with real commits."""
    for rel, content in FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "demo@bugtrail.dev")
    _git(root, "config", "user.name", "BugTrail demo")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "Initial commit: cart checkout")

    for message, changes in COMMITS:
        for rel, content in changes.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        _git(root, "add", ".")
        _git(root, "commit", "-m", message)


def run_demo(keep: bool = False, directory: Path | None = None) -> str:
    """Build the demo repo, investigate it, and return the report text."""
    if shutil.which("git") is None:
        return "BugTrail's demo needs git on PATH. Install git and run `bugtrail demo` again."

    root = Path(directory) if directory else Path(tempfile.mkdtemp(prefix="bugtrail-demo-"))
    root.mkdir(parents=True, exist_ok=True)
    try:
        build_demo_repo(root)
        session = run_investigation(
            repo_root=root,
            error_text=ERROR_TEXT,
            git=GitAdapter(root),
            allow_ai=False,
        )
        report = render_report(session)
    finally:
        if not keep and directory is None:
            shutil.rmtree(root, ignore_errors=True)

    header = [
        "This is a real run on a demo repository BugTrail just built.",
        "It has four commits. The bug was introduced by the third one; the fourth",
        "only edits the README, so blaming the newest change would be wrong.",
        "",
        "The error:",
        "  ImportError: cannot import name 'apply_discount' from 'app.pricing'",
        "",
    ]
    footer = [
        "",
        f"Demo repository: {root}" if keep else "",
        "Run it on your own project:  cd your-repo && bugtrail init && bugtrail investigate --error trace.txt",
    ]
    return "\n".join(header) + "\n" + report + "\n" + "\n".join(line for line in footer if line)
