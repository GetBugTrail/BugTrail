"""Test impact: selection by import reachability."""

from __future__ import annotations

from pathlib import Path

from bugtrail.engines.impact import impacted_tests, is_source, is_test_path


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "pkg" / "tests").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "core.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "pkg" / "api.py").write_text(
        "from pkg.core import add\n\n\ndef total(xs):\n    return sum(add(x, 0) for x in xs)\n"
    )
    (repo / "pkg" / "unrelated.py").write_text("VALUE = 1\n")
    (repo / "pkg" / "tests" / "__init__.py").write_text("")
    (repo / "pkg" / "tests" / "test_api.py").write_text(
        "from pkg.api import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n"
    )
    (repo / "pkg" / "tests" / "test_unrelated.py").write_text(
        "from pkg.unrelated import VALUE\n\n\ndef test_value():\n    assert VALUE == 1\n"
    )
    return repo


def test_selects_tests_that_reach_the_changed_file(tmp_path: Path) -> None:
    impact = impacted_tests(_repo(tmp_path), ["pkg/core.py"])
    assert "pkg/tests/test_api.py" in impact.tests, "the test reaches core.py through api.py"
    assert "pkg/tests/test_unrelated.py" not in impact.tests
    assert impact.reasons["pkg/tests/test_api.py"] == ["pkg/core.py"]
    assert 0 < impact.fraction < 1


def test_no_change_no_selection(tmp_path: Path) -> None:
    impact = impacted_tests(_repo(tmp_path), [])
    assert impact.tests == []
    assert impact.fraction == 0.0


def test_paths_are_classified() -> None:
    assert is_source("pkg/core.py")
    assert not is_source("pkg/tests/test_api.py")
    assert is_test_path("pkg/tests/test_api.py")
    assert is_test_path("tests/test_thing.py")
    assert not is_test_path("pkg/core.py")


def _src_layout_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "src" / "pkg" / "__init__.py").write_text("")
    (repo / "src" / "pkg" / "core.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "tests" / "test_core.py").write_text(
        "from pkg.core import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"
    )
    return repo


def test_src_layout_selects_the_test_that_imports_the_changed_module(tmp_path: Path) -> None:
    impact = impacted_tests(_src_layout_repo(tmp_path), ["src/pkg/core.py"])
    assert impact.tests == ["tests/test_core.py"], (
        "a src-layout package imports as pkg.core, so src/pkg/core.py must still match"
    )
    assert impact.reasons["tests/test_core.py"] == ["src/pkg/core.py"]


def test_a_changed_test_file_is_always_selected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    impact = impacted_tests(repo, ["pkg/tests/test_unrelated.py"])
    assert "pkg/tests/test_unrelated.py" in impact.tests
    assert impact.reasons["pkg/tests/test_unrelated.py"] == ["changed in this diff"]
