"""DetectiveEngine — deterministic root-cause ranking.

Given the evidence graph, produces ranked hypotheses with the reasons for
each, without touching an LLM. This is the "deterministic first" layer.
"""
from __future__ import annotations

import re

from pydantic import BaseModel

from bugtrail.evidence.graph import EvidenceGraph
from bugtrail.evidence.models import EvidenceKind


class Hypothesis(BaseModel):
    commit_sha: str
    commit_message: str
    files: list[str]
    score: float
    # How strong the evidence behind this hypothesis is, in absolute terms --
    # NOT how much better it scored than the runner-up. A rank-relative number
    # would print ~90% for the top guess on every investigation, including
    # ones where the only signal is a single blame hit.
    confidence: float
    basis: str = ""
    reasons: list[str]
    next_steps: list[str]


class DetectiveEngine:
    def __init__(self, git, commit_window: int = 20) -> None:
        self.git = git
        # Mirrors EvidenceEngine.commit_window: how many recent commits the
        # missing-symbol diff scan considers. -1 (deep scan) is capped here to
        # keep the per-commit diff scan bounded.
        self.commit_window = commit_window

    def investigate(
        self, graph: EvidenceGraph, limit: int = 5, require_frames: bool = True
    ) -> list[Hypothesis]:
        error_keywords = self._extract_keywords(graph)
        commits = {n.data.get("sha"): n for n in graph.of_kind(EvidenceKind.COMMIT)}
        hits: dict[str, dict] = {}

        for node in graph.of_kind(EvidenceKind.FILE):
            strength = node.data.get("commit_strength") or {}
            frames = node.data.get("frames") or []
            if not strength:
                continue
            if require_frames and not frames:
                continue
            path = node.data.get("path", "?")
            for sha, base in strength.items():
                entry = hits.setdefault(
                    sha,
                    {
                        "message": commits.get(sha).data["message"] if sha in commits else sha,
                        "score": 0.0,
                        "reasons": [],
                        "files": [],
                        "lines": [],
                    },
                )
                if node.data.get("manifest_signal"):
                    entry["manifest"] = True
                if node.data.get("identifier_fallback"):
                    entry["identifier"] = True
                if base >= 1.0 and frames:
                    entry["blame"] = True
                    line = frames[0]["line"]
                    entry["lines"].append(line)
                    entry["reasons"].append(
                        f"Frame line {line} in {path} was last modified by commit {sha[:10]}"
                    )
                    entry["score"] += base
                    if node.data.get("innermost"):
                        entry["score"] += 0.1
                        entry["reasons"].append(
                            f"{path} is the innermost resolved frame (the actual raise site)"
                        )
                else:
                    entry["reasons"].append(f"{path} changed in commit {sha[:10]}")
                    entry["score"] += base * 0.5
                    entry["file_change"] = True
                entry["files"].append(path)

        functions = self._trace_functions(graph)
        diff_text = getattr(self.git, "diff_text", None)
        if functions and diff_text and getattr(self.git, "available", False):
            for sha, entry in hits.items():
                diff = diff_text(sha)
                if not diff:
                    continue
                touched, signature = self._functions_in_diff(diff, functions)
                if not touched:
                    continue
                entry["callpath"] = touched
                entry["score"] += 0.9
                entry["reasons"].append(
                    f"Commit {sha[:10]} changes {', '.join(sorted(touched)[:3])}, "
                    "named in the trace's frames"
                )
                if signature:
                    entry["signature"] = signature
                    entry["score"] += 0.4
                    entry["reasons"].append(
                        f"Commit {sha[:10]} changes the definition of {signature}"
                    )

        symbol = self._missing_symbol(graph)
        if symbol and getattr(self.git, "available", False):
            scan_depth = self.commit_window if self.commit_window > 0 else 200
            for info in self.git.recent_commits(scan_depth):
                sha = info["sha"]
                if self.git.diff_removes_symbol(sha, symbol):
                    entry = hits.setdefault(
                        sha,
                        {
                            "message": commits.get(sha).data["message"] if sha in commits else sha,
                            "score": 0.0,
                            "reasons": [],
                            "files": [],
                            "lines": [],
                        },
                    )
                    entry["score"] += 1.3
                    entry["symbol"] = True
                    entry["reasons"].append(
                        f"Commit {sha[:10]} removes '{symbol}' (the missing symbol in the error)"
                    )
        hypotheses: list[Hypothesis] = []
        for sha, entry in hits.items():
            message = entry["message"].lower()
            matched = [word for word in error_keywords if word in message]
            if matched:
                entry["score"] += min(0.3, 0.12 * len(matched))
                entry["reasons"].append(f'Commit message mentions "{", ".join(matched)}"')
            if entry.get("manifest"):
                # The error itself names a dependency this commit changed, so
                # it outranks a blame hit on a call site that merely still
                # refers to the missing symbol.
                entry["score"] += 0.3
                entry["reasons"].append(
                    f"Commit {sha[:10]} changed the manifest for a dependency the error names"
                )
            if entry.get("identifier"):
                entry["reasons"].append(
                    "the error names a symbol this commit changed; no frame of the trace is in the repo"
                )
            commit_node = commits.get(sha)
            if commit_node is not None and commit_node.data.get("cosmetic"):
                entry["score"] *= 0.15
                entry["reasons"].append(f"Commit {sha[:10]} is whitespace-only (diff analysis)")
            if commit_node is not None and commit_node.data.get("merge"):
                entry["score"] *= 0.05
                entry["reasons"].append(f"Commit {sha[:10]} is a merge commit (no changes of its own)")
            confidence, basis = self._evidence_strength(entry, commits.get(sha))
            files = list(dict.fromkeys(entry["files"]))
            lines = sorted(set(entry["lines"]))
            next_steps = [f"Run: git show {sha[:10]}"]
            if files:
                next_steps.append(f"Write a regression test covering {files[0]}")
            if files and lines:
                next_steps.append(f"Review {files[0]}:{lines[0]}")
            requests = graph.of_kind("request")
            if requests:
                data = requests[0].data
                next_steps.insert(0, f"Reproduce {data['method']} {data['path']}")
            hypotheses.append(
                Hypothesis(
                    commit_sha=sha,
                    commit_message=entry["message"],
                    files=files,
                    score=round(entry["score"], 3),
                    confidence=confidence,
                    basis=basis,
                    reasons=list(dict.fromkeys(entry["reasons"])),
                    next_steps=next_steps,
                )
            )
        hypotheses.sort(key=lambda hypothesis: hypothesis.score, reverse=True)
        return hypotheses[:limit]

    @staticmethod
    def _evidence_strength(entry: dict, commit_node) -> tuple[float, str]:
        """Absolute strength of one hypothesis, with the signal it rests on.

        Blame is the weakest of the strong signals: it names the commit that
        last touched the failing line, which is not the same claim as "this
        change caused the bug". A removed symbol is the strongest, because the
        error itself says the symbol is gone.
        """
        if entry.get("identifier"):
            confidence, basis = (
                0.3,
                "the error names a symbol this commit changed; no frame of the trace is in the repo",
            )
        elif entry.get("manifest"):
            confidence, basis = 0.8, "the error names a dependency this commit changed in the manifest"
        elif entry.get("symbol"):
            confidence, basis = 0.8, "the commit removes a symbol the error says is missing"
        elif entry.get("callpath"):
            names = ", ".join(sorted(entry["callpath"])[:3])
            confidence, basis = (
                0.7,
                f"the commit changes {names}, which the trace shows running",
            )
            if entry.get("signature"):
                confidence, basis = (
                    0.75,
                    f"the commit changes the definition of {entry['signature']}, "
                    "which the trace shows running",
                )
        elif entry.get("blame"):
            confidence, basis = 0.55, "blame: the commit that last changed the line in the trace"
        elif entry.get("file_change"):
            confidence, basis = 0.2, "recent changes to a file that appears in the trace"
        else:
            confidence, basis = 0.1, "weak or indirect evidence"

        reasons = " ".join(entry["reasons"])
        if "innermost resolved frame" in reasons:
            confidence += 0.05
            basis += "; the line is in the frame that raised"
        if "Commit message mentions" in reasons:
            confidence += 0.05
            basis += "; the commit message matches the error"
        if commit_node is not None and commit_node.data.get("cosmetic"):
            confidence *= 0.15
            basis += "; whitespace-only commit"
        if commit_node is not None and commit_node.data.get("merge"):
            confidence *= 0.05
            basis += "; merge commit"
        return round(min(0.9, confidence), 2), basis

    @staticmethod
    def _trace_functions(graph: EvidenceGraph) -> set[str]:
        """Function names the trace says were running."""
        names: set[str] = set()
        for exception in graph.exceptions():
            for frame in exception.data.get("frames", []) or []:
                fn = (frame.get("fn") or "").strip()
                if len(fn) >= 3 and fn not in {"<module>", "<lambda>", "wrapper", "inner"}:
                    names.add(fn)
        return names

    @staticmethod
    def _functions_in_diff(diff: str, functions: set[str]) -> tuple[set[str], str]:
        """Which of the trace's functions this diff edits, and whether one is redefined."""
        touched: set[str] = set()
        signature = ""
        definition = re.compile(r"^[+-]\s*(?:async\s+)?(?:def|function|class)\s+(\w+)")
        for line in diff.splitlines():
            if not line or line[0] not in "+-" or line.startswith(("+++", "---")):
                continue
            for fn in functions:
                if re.search(rf"\b{re.escape(fn)}\b", line):
                    touched.add(fn)
                    break
            match = definition.match(line)
            if match and match.group(1) in functions:
                signature = match.group(1)
        return touched, signature

    @staticmethod
    def _missing_symbol(graph: EvidenceGraph) -> str | None:
        for exception in graph.exceptions():
            symbol = exception.data.get("missing_symbol")
            if symbol:
                return symbol
        return None

    @staticmethod
    def _extract_keywords(graph: EvidenceGraph) -> set[str]:
        words: set[str] = set()
        for exception in graph.exceptions():
            for value in (exception.data.get("message", "") or "").split():
                clean = re.sub(r"[^a-zA-Z]", "", value).lower()
                if len(clean) >= 4:
                    words.add(clean)
        return words
