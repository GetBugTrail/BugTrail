"""Workflow files: the shape GitHub actually accepts.

A reusable workflow whose `workflow_call` input has no `type:` is rejected at parse time by GitHub
- "Required property is missing: type" - and nothing else in the suite notices, because the file
is not Python. This checks that shape without adding a YAML dependency.
"""

from __future__ import annotations

from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def call_inputs_missing_type(text: str) -> list[str]:
    """Names under workflow_call.inputs that never declare a type."""
    lines = text.splitlines()
    missing: list[str] = []
    for i, line in enumerate(lines):
        if line.strip() != "workflow_call:":
            continue
        base = _indent(line)
        j = i + 1
        inputs_indent = None
        while j < len(lines):
            current = lines[j]
            if current.strip() and _indent(current) <= base:
                break
            if current.strip() == "inputs:":
                inputs_indent = _indent(current)
                break
            j += 1
        if inputs_indent is None:
            continue
        j += 1
        name = None
        seen_type = True
        while j < len(lines):
            current = lines[j]
            if current.strip() and _indent(current) <= inputs_indent:
                break
            stripped = current.strip()
            if stripped and _indent(current) == inputs_indent + 2 and stripped.endswith(":"):
                if name and not seen_type:
                    missing.append(name)
                name, seen_type = stripped[:-1], False
            elif name and stripped.startswith("type:"):
                seen_type = True
            j += 1
        if name and not seen_type:
            missing.append(name)
    return missing


def test_every_workflow_call_input_declares_a_type() -> None:
    problems = [
        f"{path.name}: workflow_call input {name!r} has no type"
        for path in _workflow_files()
        for name in call_inputs_missing_type(path.read_text(encoding="utf-8"))
    ]
    assert not problems, "; ".join(problems)


def test_the_checker_catches_the_real_bug() -> None:
    broken = "on:\n  workflow_call:\n    inputs:\n      ref:\n        description: x\n"
    assert call_inputs_missing_type(broken) == ["ref"]
    good = "on:\n  workflow_call:\n    inputs:\n      ref:\n        type: string\n        description: x\n"
    assert call_inputs_missing_type(good) == []


def test_workflow_files_are_readable() -> None:
    files = _workflow_files()
    assert files, "expected workflow files"
    for path in files:
        path.read_text(encoding="utf-8")
