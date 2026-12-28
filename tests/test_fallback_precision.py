"""Precision guards for the no-frame fallback and request detection.

All three defects here were found by a real run on the sandbox repository: a docs
commit named as the likely cause, the same reason printed twice, and a request
inferred from a function that happened to be called "post".
"""
from __future__ import annotations

from pathlib import Path

from bugtrail.adapters.git import GitAdapter
from bugtrail.engines.evidence import EvidenceEngine
from bugtrail.evidence.graph import EvidenceGraph
from bugtrail.evidence.models import Evidence, Frame
from bugtrail.investigation.pipeline import run_investigation
from tests.zoo import CommitStep, Scenario, build_repo


def test_a_function_named_post_is_not_an_http_request():
    engine = EvidenceEngine(Path("."), git=None)
    graph = EvidenceGraph()
    exc = Evidence.exception(
        "TypeError",
        "cart_total() got an unexpected keyword argument 'code'",
        [Frame(file=Path("views.py"), line=22, fn="post")],
    )
    graph.add_exception_with_frames(exc)
    engine.detect_request(graph, 'File "views.py", line 22, in post\n    total = cart_total(cart)')
    assert not graph.of_kind("request")


def test_a_real_request_line_is_still_detected():
    engine = EvidenceEngine(Path("."), git=None)
    graph = EvidenceGraph()
    exc = Evidence.exception("ValueError", "boom", [Frame(file=Path("a.py"), line=1)])
    graph.add_exception_with_frames(exc)
    engine.detect_request(graph, "POST /api/checkout HTTP/1.1\nHost: example.com")
    requests = graph.of_kind("request")
    assert requests and requests[0].data["method"] == "POST"


def test_symbol_fallback_never_blames_a_docs_commit(tmp_path):
    """A commit that only adds markdown must not be a suspect for a code bug."""
    scenario = Scenario(
        name="docs_only_commit",
        error_text="TypeError: cart_total() got an unexpected keyword argument 'code'\n",
        files={"app/cart.py": "def cart_total(cart):\n    return sum(cart)\n"},
        commits=(
            CommitStep("Add contributor guide", {"docs/CONTRIBUTING.md": "# code\n"}),
        ),
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    build_repo(scenario, repo)

    session = run_investigation(
        repo_root=repo,
        error_text=scenario.error_text,
        git=GitAdapter(repo),
        allow_ai=False,
    )
    blamed = {hypothesis.commit_message for hypothesis in session.hypotheses}
    assert "Add contributor guide" not in blamed


def test_reason_lines_are_not_repeated(tmp_path):
    scenario = Scenario(
        name="duplicate_reasons",
        error_text="TypeError: render() got an unexpected keyword argument 'fmt'\n",
        files={"app/report.py": "def render(rows, fmt=None):\n    return rows\n"},
        commits=(
            CommitStep("Drop fmt argument", {"app/report.py": "def render(rows):\n    return rows\n"}),
        ),
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    build_repo(scenario, repo)
    session = run_investigation(
        repo_root=repo,
        error_text=scenario.error_text,
        git=GitAdapter(repo),
        allow_ai=False,
    )
    for hypothesis in session.hypotheses:
        assert len(hypothesis.reasons) == len(set(hypothesis.reasons))
