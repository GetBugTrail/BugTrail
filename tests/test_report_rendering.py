"""What the report shows: the line that raised, and no empty cost table."""
from __future__ import annotations

from bugtrail.ai.cost import CostLedger, CostRow
from bugtrail.investigation.report import render_report
from bugtrail.investigation.session import InvestigationSession


def make_session(costs: CostLedger | None = None) -> InvestigationSession:
    return InvestigationSession.create(
        session_id="s1",
        repo_root="/tmp/repo",
        error_text="KeyError: 'quantity'",
        exception={
            "name": "KeyError",
            "message": "'quantity'",
            "frames_innermost_first": False,
            "frames": [
                {"file": "views.py", "line": 18, "fn": "checkout", "context": "return cart_total(cart)"},
                {"file": "app/pricing.py", "line": 2, "fn": "line_total",
                 "context": "return item[\"price\"] * item[\"quantity\"]"},
            ],
        },
        graph={"nodes": []},
        hypotheses=[],
        costs=costs or CostLedger(),
    )


def test_report_shows_the_line_that_raised():
    report = render_report(make_session())
    assert "app/pricing.py:2" in report
    assert "item[\"price\"] * item[\"quantity\"]" in report


def test_empty_cost_block_is_not_rendered():
    report = render_report(make_session())
    assert "AI COST" not in report


def test_cost_block_appears_when_money_was_spent():
    ledger = CostLedger()
    ledger.record(CostRow(task="ai note", provider="openai", model="gpt-x", cost_usd=0.002))
    report = render_report(make_session(costs=ledger))
    assert "AI COST" in report


def test_the_same_reason_is_not_printed_for_several_hypotheses():
    from bugtrail.engines.detective import Hypothesis

    shared = "the error names a symbol this commit changed; no frame of the trace is in the repo"
    session = make_session()
    session.hypotheses = [
        Hypothesis(
            commit_sha=f"{i:040x}",
            commit_message=f"commit {i}",
            files=[f"app/f{i}.py"],
            score=1.0,
            confidence=0.3,
            basis=shared,
            reasons=[shared, f"reason unique to {i}"],
            next_steps=[],
        )
        for i in range(3)
    ]
    report = render_report(session)
    evidence_lines = [
        line for line in report.splitlines() if line[:1].isdigit() and line.endswith(shared)
    ]
    assert len(evidence_lines) == 1
