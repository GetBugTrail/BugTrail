from pathlib import Path

from bugtrail.engines.detective import DetectiveEngine
from bugtrail.evidence.graph import REL_FILE_MODIFIED_BY, EvidenceGraph
from bugtrail.evidence.models import Evidence, Frame


def build_graph() -> EvidenceGraph:
    graph = EvidenceGraph()
    exc = Evidence.exception(
        "IntegrityError",
        "UNIQUE constraint failed: orders.id Duplicate entry during retry",
        [Frame(file=Path("app/services/order_service.py"), line=24, fn="create_order")],
    )
    graph.add_exception_with_frames(exc)

    commit = graph.add_commit("bee123", "Fix duplicate order retry")
    node = graph.file_node("app/services/order_service.py")
    node.data.setdefault("commit_strength", {})["bee123"] = 1.0
    graph.link(node.id, REL_FILE_MODIFIED_BY, commit.id)
    return graph


def test_ranks_blamed_commit_first():
    graph = build_graph()
    hypotheses = DetectiveEngine(git=None).investigate(graph)
    assert hypotheses, "expected at least one hypothesis"
    top = hypotheses[0]
    assert top.commit_sha == "bee123"
    assert top.files == ["app/services/order_service.py"]
    assert any("modified by commit" in reason for reason in top.reasons)
    assert any("duplicate" in reason or "retry" in reason for reason in top.reasons)
    assert 0 < top.confidence <= 0.99
    assert top.next_steps[0].startswith("Run: git show")


def test_ignores_recent_files_without_frames():
    graph = build_graph()
    unrelated = graph.file_node("app/config/database.py")
    unrelated.data["commit_strength"] = {"abc999": 0.4}
    hypotheses = DetectiveEngine(git=None).investigate(graph)
    for hypothesis in hypotheses:
        assert "app/config/database.py" not in hypothesis.files


def test_weak_evidence_scores_lower():
    weak_graph = build_graph()
    weak_node = weak_graph.file_node("app/inventory/inventory.py")
    weak_node.data["frames"] = [{"line": 3, "fn": None}]
    weak_node.data["commit_strength"] = {"abc999": 0.4}
    weak_commit = weak_graph.add_commit("abc999", "Reorder inventory API")
    weak_graph.link(weak_node.id, REL_FILE_MODIFIED_BY, weak_commit.id)

    hypotheses = DetectiveEngine(git=None).investigate(weak_graph)
    by_sha = {h.commit_sha: h for h in hypotheses}
    assert by_sha["bee123"].confidence > by_sha["abc999"].confidence
    assert hypotheses[0].commit_sha == "bee123"


def test_merge_commit_is_heavily_penalized():
    graph = build_graph()
    merge_node = graph.file_node("app/components/widget.jsx")
    merge_node.data["commit_strength"] = {"fff999": 0.4}
    merge_commit = graph.add_commit("fff999", "Merge branch 'feature' into main")
    merge_commit.data["merge"] = True
    graph.link(merge_node.id, REL_FILE_MODIFIED_BY, merge_commit.id)

    hypotheses = DetectiveEngine(git=None).investigate(graph, require_frames=False)
    merge = next(h for h in hypotheses if h.commit_sha == "fff999")
    assert merge.score < 0.2 * 0.5  # volume no longer wins over real evidence
    assert any("merge commit" in reason for reason in merge.reasons)

    assert hypotheses[0].commit_sha != "fff999"


class _FakeGit:
    """Just enough git for the call-path signal: a diff per commit."""

    available = True

    def __init__(self, diffs: dict[str, str]) -> None:
        self._diffs = diffs

    def diff_text(self, sha: str) -> str:
        return self._diffs.get(sha, "")


def _graph_with_blame_and_symbol() -> EvidenceGraph:
    """A blamed commit and a commit that edits the function the trace names."""
    graph = EvidenceGraph()
    exc = Evidence.exception(
        "TypeError",
        "unsupported operand type(s) for +: 'NoneType' and 'int'",
        [Frame(file=Path("app/cart.py"), line=12, fn="cart_total")],
    )
    graph.add_exception_with_frames(exc)

    blamed = graph.add_commit("blame001", "Refactor cart module layout")
    node = graph.file_node("app/cart.py")
    node.data.setdefault("commit_strength", {})["blame001"] = 1.0
    graph.link(node.id, REL_FILE_MODIFIED_BY, blamed.id)

    symbol = graph.add_commit("symbol01", "Change how cart_total handles a missing price")
    other = graph.file_node("app/cart.py")
    other.data.setdefault("commit_strength", {})["symbol01"] = 0.4
    graph.link(other.id, REL_FILE_MODIFIED_BY, symbol.id)
    return graph


def test_commit_that_edits_the_traces_function_outranks_blame():
    graph = _graph_with_blame_and_symbol()
    git = _FakeGit({
        "blame001": "-import os\n+import os  # tidy\n",
        "symbol01": "-    return price + fee\n+    return cart_total(price) + fee\n",
    })
    hypotheses = DetectiveEngine(git=git).investigate(graph)
    assert hypotheses[0].commit_sha == "symbol01", "a symbol hit must beat a bare blame hit"
    assert "cart_total" in hypotheses[0].basis
    assert any("named in the trace's frames" in reason for reason in hypotheses[0].reasons)


def test_definition_change_earns_the_bonus():
    graph = _graph_with_blame_and_symbol()
    body_only = _FakeGit({
        "blame001": "-import os\n+import os  # tidy\n",
        "symbol01": "-    return price + fee\n+    return cart_total(price) + fee\n",
    })
    signature = _FakeGit({
        "blame001": "-import os\n+import os  # tidy\n",
        "symbol01": "-def cart_total(items):\n+def cart_total(items, currency=None):\n",
    })
    body = {h.commit_sha: h.score for h in DetectiveEngine(git=body_only).investigate(graph)}["symbol01"]
    sig = {h.commit_sha: h.score for h in DetectiveEngine(git=signature).investigate(graph)}["symbol01"]
    assert sig > body, "changing the definition must add to a body edit"
    top = DetectiveEngine(git=signature).investigate(graph)[0]
    assert "changes the definition of cart_total" in top.basis


def test_blame_still_wins_when_nothing_touches_the_function():
    graph = _graph_with_blame_and_symbol()
    git = _FakeGit({
        "blame001": "-import os\n+import os  # tidy\n",
        "symbol01": "-# docs\n+## docs\n",
    })
    hypotheses = DetectiveEngine(git=git).investigate(graph)
    assert hypotheses[0].commit_sha == "blame001"
