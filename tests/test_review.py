"""PR risk review: the signals, the coverage input and the comment rendering."""

from __future__ import annotations

import subprocess
from pathlib import Path

from bugtrail.review import render_markdown, review


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


def _repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "cart.py").write_text(
        "def total(items):\n    return sum(item['price'] for item in items)\n\n\n"
        "def discount(items):\n    return total(items) * 0.1\n"
    )
    (repo / "app.py").write_text(
        "from cart import discount, total\n\n\ndef checkout(items):\n"
        "    return total(items) - discount(items)\n"
    )
    (repo / "tests").mkdir()
    (repo / "tests" / "test_cart.py").write_text(
        "from cart import total\n\n\ndef test_total():\n    assert total([{'price': 2}]) == 2\n"
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "add cart")
    base = _git(repo, "rev-parse", "HEAD").strip()

    # Remove a symbol that app.py still imports and calls.
    (repo / "cart.py").write_text("def total(items):\n    return sum(item['price'] for item in items)\n")
    _git(repo, "commit", "-aqm", "drop discount")
    return repo, base


def test_flags_a_removed_symbol_that_is_still_used(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    result = review(repo, base, "HEAD")
    flagged = result.flagged
    assert flagged, "removing a symbol another module imports must trip a signal"
    cart = next(f for f in flagged if f.path == "cart.py")
    assert "discount" in cart.removed_symbols
    assert "app.py" in cart.references.get("discount", {}), "the caller file must be named"
    assert cart.references["discount"]["app.py"], "the line number must be recorded"
    assert any("still referenced in app.py line" in reason for reason in cart.reasons)


def test_impacted_tests_come_from_the_change(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    result = review(repo, base, "HEAD")
    assert "tests/test_cart.py" in result.tests


def test_coverage_is_reported_as_absent_or_measured(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    without = review(repo, base, "HEAD")
    assert without.coverage == "not supplied"
    assert any("no report" in item or "coverage" in item for item in without.not_checked)

    cov = tmp_path / "coverage.xml"
    cov.write_text(
        '<?xml version="1.0" ?><coverage><packages><package><classes>'
        '<class filename="cart.py"><lines><line number="2" hits="1"/></lines></class>'
        "</classes></package></packages></coverage>"
    )
    with_cov = review(repo, base, "HEAD", coverage_file=cov)
    assert with_cov.coverage.startswith("supplied")
    assert with_cov.uncovered_changed >= 0


def test_markdown_says_what_it_did_not_check(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    text = render_markdown(review(repo, base, "HEAD"))
    assert "## BugTrail risk review" in text
    assert "What this did not check" in text
    assert "No model was used" in text
    assert "Read closely" in text


def test_test_only_references_are_labeled_separately(tmp_path: Path) -> None:
    """A test mentioning a removed symbol is not a caller that will crash."""
    repo, base = _repo(tmp_path)
    (repo / "tests" / "test_cart.py").write_text(
        "from cart import discount, total\n\n\ndef test_total():\n    assert total([{'price': 2}]) == 2\n"
    )
    subprocess.run(["git", "-C", str(repo), "commit", "-aqm", "keep test import"], check=True)
    result = review(repo, base, "HEAD")
    cart = next(f for f in result.flagged if f.path == "cart.py")
    assert any("tests only" in reason for reason in cart.reasons)


def test_the_verdict_names_the_file_that_will_crash(tmp_path: Path) -> None:
    """A caller left behind by a removed symbol is the file to read, not the one that removed it."""
    repo, base = _repo(tmp_path)
    result = review(repo, base, "HEAD")
    flagged = result.flagged
    assert flagged[0].path == "app.py", "the importer that will crash must lead the verdict"
    assert flagged[0].changed is False, "it is not part of the diff, and the output says so"
    assert any("which this diff removes" in reason for reason in flagged[0].reasons)


def _sig_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "sig"
    (repo / "app").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "app" / "discounts.py").write_text("def discount_for(user):\n    return 0.0\n")
    (repo / "app" / "cart.py").write_text(
        "from app.discounts import discount_for\n\n\ndef total(items, user):\n"
        "    return sum(i['price'] for i in items) * (1 - discount_for(user))\n"
    )
    (repo / "tests" / "test_cart.py").write_text("from app.cart import total\n")
    for args in (("init",), ("config", "user.email", "t@e.com"), ("config", "user.name", "t")):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "add discount"], check=True)
    base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          check=True, capture_output=True, text=True).stdout.strip()
    (repo / "app" / "discounts.py").write_text(
        "def discount_for(user: dict) -> float:\n    return 0.0\n"
    )
    subprocess.run(["git", "-C", str(repo), "commit", "-aqm", "annotate discount_for"], check=True)
    return repo, base


def test_a_signature_change_is_not_a_removal(tmp_path: Path) -> None:
    repo, base = _sig_repo(tmp_path)
    result = review(repo, base, "HEAD")
    discounts = next(f for f in result.files if f.path == "app/discounts.py")
    text = " ".join(discounts.reasons)
    assert "changes the signature of discount_for" in text
    assert "removes" not in text, "an annotation is a change, not a deletion"
    assert not discounts.references, "nothing is missing, so nothing is still referenced"


def test_reasons_are_deduplicated(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    result = review(repo, base, "HEAD")
    for risk in result.files:
        assert len(risk.reasons) == len(set(risk.reasons)), f"duplicate reason in {risk.path}"


def test_the_verdict_line_names_the_crash_site(tmp_path: Path) -> None:
    repo, base = _repo(tmp_path)
    text = render_markdown(review(repo, base, "HEAD"))
    lead = text.splitlines()[2]
    assert "app.py" in lead, "the importer that will break belongs in the verdict line"
    assert "not part of this diff" in lead


def test_one_finding_per_removed_symbol(tmp_path: Path) -> None:
    """Non-test and test references are one finding, not two."""
    repo, base = _repo(tmp_path)
    (repo / "tests" / "test_discount.py").write_text(
        "from cart import discount\n\n\ndef test_discount():\n    assert discount([]) == 0\n"
    )
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "test the discount"], check=True)
    result = review(repo, base, "HEAD")
    cart = next(f for f in result.files if f.path == "cart.py")
    removals = [r for r in cart.reasons if r.startswith("removes discount")]
    assert len(removals) == 1, f"expected one removal finding, got {removals}"
    assert "still referenced in" in removals[0]
    assert "tests only" in removals[0], "the test-only count belongs in the same clause chain"
