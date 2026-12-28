"""Terminal presentation: colour, layout and one small selector.

Rules this module exists to enforce:
- Colour and box drawing only when the stream is a terminal, never in a pipe, a file or CI.
- The plain path carries the same information, not a summary of it.
- ``NO_COLOR`` and ``--no-color`` both win over everything.
- Nothing here ever blocks: without a TTY the selector returns None immediately.
- No third-party dependency. If a richer layer is ever added, it must be optional at import.
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager

RESET = "\x1b[0m"
STYLES = {
    "bold": "\x1b[1m",
    "dim": "\x1b[2m",
    "red": "\x1b[31m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "blue": "\x1b[34m",
    "magenta": "\x1b[35m",
    "cyan": "\x1b[36m",
    "grey": "\x1b[90m",
}

_state = {"color": None}


def color_enabled(stream=None, no_color_flag: bool = False) -> bool:
    """True only for a real terminal with no opt-out set."""
    if no_color_flag or os.environ.get("NO_COLOR"):
        return False
    stream = stream or sys.stdout
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def configure(no_color: bool = False) -> None:
    """Fix the decision once per process, so every renderer agrees."""
    _state["color"] = color_enabled(no_color_flag=no_color)


def enabled() -> bool:
    if _state["color"] is None:
        configure()
    return bool(_state["color"])


def style(text: str, *names: str) -> str:
    if not enabled() or not names:
        return text
    prefix = "".join(STYLES.get(name, "") for name in names)
    return f"{prefix}{text}{RESET}" if prefix else text


def rule(width: int = 70, char: str = "=") -> str:
    return char * width


def heading(text: str, width: int = 70) -> str:
    if enabled():
        return f"{style(text, 'bold')}\n{style('─' * width, 'grey')}"
    return f"{text}\n{rule(width, '=')}"


def panel(title: str, rows: list[str], width: int = 70) -> str:
    """A boxed block on a terminal, a titled block with a rule otherwise."""
    if not enabled():
        body = "\n".join(f"  {row}" for row in rows)
        return f"{title}\n{rule(width, '=')}\n{body}"
    inner = width - 4
    top = "─" * max(0, inner - len(title) - 1)
    lines = [f"{style('╭─ ', 'grey')}{style(title, 'bold')}{style(' ' + top + '╮', 'grey')}"]
    for row in rows:
        # Wrap long rows so the box stays a box; continuation lines keep the indent.
        import textwrap

        text = _plain(row)
        chunks = textwrap.wrap(text, width=inner, break_long_words=True,
                               break_on_hyphens=False) or [""]
        for chunk in chunks:
            pad = max(0, inner - len(chunk))
            lines.append(f"{style('│ ', 'grey')}{chunk}{' ' * pad}{style(' │', 'grey')}")
    lines.append(style("╰" + "─" * (width - 2) + "╯", "grey"))
    return "\n".join(lines)


def table(headers: list[str], rows: list[list[str]], aligns: str | None = None) -> str:
    """Aligned columns; identical in both modes, colour only adds emphasis."""
    widths = [len(_plain(h)) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(_plain(cell)))
    aligns = aligns or "<" * len(headers)
    out = []
    header = "  ".join(
        style(f"{h:{aligns[i]}{widths[i]}}", "bold") for i, h in enumerate(headers)
    )
    pretty = enabled()
    rule_char = "─" if pretty else "-"
    out.append(header.rstrip())
    out.append(style("  ".join(rule_char * w for w in widths), "grey").rstrip())
    for row in rows:
        line = "  ".join(f"{cell:{aligns[i]}{widths[i]}}" for i, cell in enumerate(row))
        out.append(line if pretty else line.rstrip())
    return "\n".join(out)


def score(value: float) -> str:
    """Colour a score by band. The number is always printed; colour is emphasis only."""
    text = f"{value:>5.1f}"
    if value >= 70:
        return style(text, "red", "bold")
    if value >= 40:
        return style(text, "yellow")
    return style(text, "dim")


@contextmanager
def progress(label: str):
    """A single-line spinner on a terminal; silence everywhere else."""
    if not enabled():
        yield
        return
    sys.stdout.write(f"{label} ")
    sys.stdout.flush()
    try:
        yield
    finally:
        sys.stdout.write("\r" + " " * (len(label) + 4) + "\r")
        sys.stdout.flush()


def tick() -> None:
    """One spinner frame, for loops that can call it cheaply."""
    if enabled():
        sys.stdout.write(frames_cycle())


_counter = {"i": 0}
_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def frames_cycle() -> str:
    _counter["i"] += 1
    return f"\r{_FRAMES[_counter['i'] % len(_FRAMES)]} "


def can_prompt(stream=None) -> bool:
    stream = stream or sys.stdin
    try:
        return bool(stream.isatty()) and bool(sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def select(items: list[str], prompt: str = "Select a file", stream=None) -> int | None:
    """A numbered picker, only on a terminal. Returns None without one, and never blocks."""
    if not items or not can_prompt(stream):
        return None
    print(style(prompt, "bold"))
    for i, item in enumerate(items, 1):
        print(f"  {style(str(i), 'cyan')}. {item}")
    print(style("  q. quit", "grey"))
    try:
        answer = input(style("> ", "cyan")).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None
    if answer in ("", "q"):
        return None
    if answer.isdigit() and 1 <= int(answer) <= len(items):
        return int(answer) - 1
    return None


def _plain(text: str) -> str:
    import re

    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def render_review_terminal(review) -> str:
    """The review for a person at a terminal: boxed, coloured, and pickable.

    The markdown renderer stays the only thing that reaches a pull request, so nothing here can
    leak an escape code into a comment.
    """
    flagged = review.flagged
    blocks: list[str] = []
    if flagged:
        names = ", ".join(f.path for f in flagged[:3])
        blocks.append(panel("Read closely", [style(names, "bold", "yellow")]))
        rows = [[f.path, "; ".join(f.reasons) or "large diff"] for f in flagged[:8]]
        blocks.append(table(["file", "why"], rows))
    else:
        blocks.append(panel(
            "No signal fired",
            ["Nothing in this diff tripped a computed check.",
             style("That is not a clean bill of health.", "dim")],
        ))

    if review.tests:
        shown = ", ".join(review.tests[:6])
        more = f" and {len(review.tests) - 6} more" if len(review.tests) > 6 else ""
        blocks.append(panel("Tests to run first", [
            f"{len(review.tests)} of {review.total_tests} test files: {shown}{more}",
            style("a run order, not permission to skip the rest", "dim"),
        ]))
    elif review.total_tests:
        blocks.append(panel("Tests", ["No test file reaches the changed code by imports."]))

    coverage = ("no coverage report supplied, changed-line coverage not checked"
                if review.coverage == "not supplied"
                else f"{review.uncovered_changed} changed line(s) uncovered ({review.coverage})")
    blocks.append(panel("Coverage", [coverage]))

    footer = [
        style("checked: ", "dim") + "; ".join(review.checked[:3]) + " ...",
        style("not checked: ", "dim") + "; ".join(review.not_checked[:3]) + " ...",
        style("deterministic checks only; no model was used", "dim"),
    ]
    blocks.append("\n".join(footer))
    return "\n\n".join(blocks)


def pick_and_describe(review, describe) -> None:
    """Offer the flagged files, and describe the one picked. Silent without a TTY."""
    flagged = review.flagged
    if not flagged or not can_prompt():
        return
    choice = select([f.path for f in flagged], "Open one of the flagged files")
    if choice is None:
        return
    print()
    print(describe(flagged[choice]))
