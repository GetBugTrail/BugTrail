"""Render an InvestigationSession as a terminal report."""
from __future__ import annotations

from typing import Any

from bugtrail.ai.cost import format_cost
from bugtrail.engines.evidence import timeline_summary
from bugtrail.investigation.session import InvestigationSession

BAR = "=" * 60
THIN = "-" * 60

# A commit touching hundreds of files could otherwise drown the report in
# "changed in commit X" lines. Show a handful, then summarize the rest.
MAX_REASONS_PER_HYPOTHESIS = 15


def render_report(session: InvestigationSession) -> str:
    lines: list[str] = []
    lines.append("BUGTRAIL INVESTIGATION")
    lines.append(BAR)

    if session.exception:
        exc = session.exception
        lines.append("")
        lines.append(f"✖ {exc.get('name', 'UnknownError')}")
        lines.append(f"  {exc.get('message', '')}")
        failing = _failing_line(exc)
        if failing:
            lines.append(f"  {failing}")

    if session.hypotheses:
        top = session.hypotheses[0]
        lines.append("")
        if session.exception:
            lines.append("LIKELY ROOT CAUSE")
        else:
            lines.append("MOST RELEVANT COMMIT")
        lines.append(THIN)
        lines.append(top.commit_message)
        for path in top.files:
            lines.append(f"   {path}")
        strength = f"{top.confidence * 100:.0f}%"
        if top.basis:
            lines.append(f"Evidence strength: {strength} — {top.basis}")
        else:
            lines.append(f"Evidence strength: {strength}")
        lines.append("(ranks suspects from git history; it does not prove a cause)")
        if not session.exception:
            lines.append("(no error text supplied — this is a change overview, not a root cause)")
    else:
        lines.append("")
        lines.append("NO STRONG ROOT CAUSE")
        lines.append(THIN)
        lines.append(
            "Evidence is insufficient to name a commit. Add a longer trace, "
            "logs, or the failing request for a lead."
        )
        unresolved = (session.exception or {}).get("unresolved_frames") or []
        resolved_count = (session.exception or {}).get("resolved_frame_count") or 0
        if unresolved and not resolved_count:
            shown = ", ".join(unresolved[:5])
            more = f" (+{len(unresolved) - 5} more)" if len(unresolved) > 5 else ""
            lines.append(
                f"None of the {len(unresolved)} frames map onto a file in this repo: {shown}{more}."
            )
            lines.append(
                "Those paths come from another machine, a container or an installed package."
            )
            lines.append(
                "To get a lead from this repo, include at least one frame from your own "
                "package, or paste the app's log lines around the failure."
            )

    lines.append("")
    lines.append("EVIDENCE")
    lines.append(THIN)
    number = 1
    seen: set[str] = set()
    for evidence in _evidence_list(session):
        if evidence in seen:
            continue
        seen.add(evidence)
        lines.append(f"{number}. {evidence}")
        number += 1
    for hypothesis in session.hypotheses[:3]:
        for reason in hypothesis.reasons[:MAX_REASONS_PER_HYPOTHESIS]:
            # The same reason can support several hypotheses ("no frame of the
            # trace is in the repo"); printing it three times reads like a bug.
            if reason in seen:
                continue
            seen.add(reason)
            lines.append(f"{number}. {reason}")
            number += 1
        remaining = len(hypothesis.reasons) - MAX_REASONS_PER_HYPOTHESIS
        if remaining > 0:
            lines.append(
                f"{number}. +{remaining} more evidence entries for commit {hypothesis.commit_sha[:10]}"
            )
            number += 1

    if session.recurrence:
        lines.append("")
        lines.append("RECURRING")
        lines.append(THIN)
        lines.append("This error signature was investigated before:")
        for prior in session.recurrence[:3]:
            when = prior["created_at"]
            cause = prior["top_commit"] or "(no strong cause)"
            lines.append(f"  - {when}  {cause}  [{prior['id']}]")

    if session.timeline:
        lines.append("")
        lines.append("TIMELINE")
        lines.append(THIN)
        width = max((len(event["ts"]) for event in session.timeline), default=0)
        for event in session.timeline:
            ts = event["ts"].ljust(width) if event["ts"] else " " * width
            marker = ""
            if event["deploy"]:
                marker = "  (deploy)"
            elif event["level"] in ("ERROR", "CRITICAL", "FATAL", "EXCEPTION"):
                marker = "  ✗"
            lines.append(f"{ts}  {event['message']}{marker}")
        summary = timeline_summary(session.timeline)
        if summary:
            lines.append(f"Summary: {summary}")

    lines.append("")
    lines.append("NEXT INVESTIGATION")
    lines.append(THIN)
    if session.hypotheses:
        for step in session.hypotheses[0].next_steps:
            lines.append(f"  -> {step}")
    if session.ai_summary:
        summary = session.ai_summary.strip().replace("\n", "\n  ")
        lines.append("")
        lines.append("AI NOTES")
        lines.append("  " + summary)
    else:
        state = getattr(session, "ai_state", "") or ""
        note = AI_SKIP_NOTES.get(state)
        if note:
            lines.append("")
            lines.append("AI STEP")
            lines.append(f"  {note}")

    if session.costs.total > 0:
        lines.append("")
        lines.append("AI COST")
        lines.append(THIN)
        max_width = max((len(row.description) for row in session.costs.rows), default=20)
        for row in session.costs.rows:
            lines.append(f"{row.description:<{max_width}}")
        lines.append("-" * max_width)
        lines.append(f"{format_cost(session.costs.total):>8}  Total")
    return "\n".join(lines)


AI_SKIP_NOTES = {
    "no_key": "skipped: no AI key on this machine. The ranking above is complete without one; "
    "`bugtrail config set-key --provider groq` adds one.",
    "disabled": "off: the AI step is disabled in this project's config (privacy.scope = local).",
    "unreachable": "requested, but the endpoint could not be reached. The ranking above is "
    "unaffected; check base_url and model, or run a local OpenAI-compatible endpoint.",
    "skipped": "skipped for this run (--no-ai).",
}


def _failing_line(exception: dict[str, Any]) -> str | None:
    """The source line from the trace that raised, innermost first.

    A report that names the exception but not the line that raised it makes the
    reader open the file to find out what actually failed.
    """
    frames = exception.get("frames") or []
    if not frames:
        return None
    ordered = frames if exception.get("frames_innermost_first") else list(reversed(frames))
    for frame in ordered:
        context = (frame.get("context") or "").strip()
        if context:
            location = f"{frame.get('file')}:{frame.get('line')}"
            return f"{location}  {context}"
    return None


def render_cost_summary(summary: dict[str, Any]) -> str:
    """Render the cross-session cost ledger as a terminal report."""
    lines: list[str] = []
    lines.append("BUGTRAIL COST LEDGER")
    lines.append(BAR)
    lines.append(f"Investigations: {summary['session_count']}")
    if not summary["tasks"]:
        lines.append("No cost entries recorded yet. Run `bugtrail investigate` first.")
        return "\n".join(lines)
    lines.append("")
    lines.append(f"{'task':<28}{'calls':>6}{'input':>9}{'output':>9}{'cost':>12}")
    lines.append("-" * 64)
    rows = sorted(
        summary["tasks"].items(), key=lambda item: (-item[1]["cost_usd"], item[0])
    )
    for task, entry in rows:
        lines.append(
            f"{task:<28}{entry['calls']:>6}{entry['input_tokens']:>9}"
            f"{entry['output_tokens']:>9}{format_cost(entry['cost_usd']):>12}"
        )
    lines.append("-" * 64)
    lines.append(f"{'TOTAL':<28}{'':>6}{'':>9}{'':>9}{format_cost(summary['total']):>12}")
    return "\n".join(lines)


def _evidence_list(session: InvestigationSession) -> list[str]:
    nodes = session.graph.get("nodes", [])
    items: list[str] = []
    for node in nodes:
        kind = node.get("kind")
        if kind == "exception":
            data = node.get("data", {})
            items.append(
                f"Exception: {data.get('name')} ({len(data.get('frames', []))} frames)"
            )
        elif kind == "database_query":
            items.append(f"Database: {node.get('label', node.get('data', {}).get('description', ''))}")
        elif kind == "log":
            data = node.get("data", {})
            ts = data.get("ts", "")
            stamp = f" {ts}" if ts else ""
            items.append(
                f"Log [{data.get('level')}]{stamp} line {data.get('line')}: {data.get('message')}"
            )
        elif kind == "request":
            data = node.get("data", {})
            items.append(f"Request: {data.get('method')} {data.get('path')}")
        elif kind == "dependency":
            data = node.get("data", {})
            status = "declared" if data.get("declared") else "missing from manifests"
            items.append(f"Dependency: {data.get('name')} ({status})")
    for hypothesis in session.hypotheses[:3]:
        items.append(
            f"Suspicious commit {hypothesis.commit_sha[:10]}: {hypothesis.commit_message}"
        )
    return items
