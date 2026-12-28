"""The corpus is the source of truth for the number of reports we claim.

A count in prose that nobody checks drifts from the thing it describes. This reads the shipped
corpus and fails when the README's stated number disagrees with it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "docs" / "study" / "corpus-accuracy.json"

WORDS = {
    "twenty": 20, "twenty-one": 21, "twenty-two": 22, "twenty-three": 23, "twenty-four": 24,
    "eighteen": 18, "nineteen": 19, "twenty-five": 25, "twenty-six": 26,
}


def replayable_cases() -> int:
    """Cases the study actually runs: entries without an exclusion reason."""
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    return sum(1 for case in corpus["cases"] if "excluded" not in case)


def stated_counts(text: str) -> set[int]:
    found: set[int] = set()
    for word, value in WORDS.items():
        # A negative lookahead for a hyphen stops "twenty" matching inside "twenty-two".
        if re.search(rf"\b{word}(?!-)\b", text, re.IGNORECASE):
            found.add(value)
    for match in re.finditer(r"\b(\d{1,2})\s+(?:real\s+)?(?:bug reports|reports|already-fixed)", text):
        found.add(int(match.group(1)))
    return found


def headline(text: str) -> str:
    """The claim sentence: the first one that mentions bug reports.

    Later mentions are explanation - "the twenty-third case is excluded" - and checking those
    would make the guard fail on the very sentence that documents the exclusion.
    """
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if "bug report" in sentence.lower():
            return sentence
    return ""


def test_readme_count_matches_the_corpus() -> None:
    expected = replayable_cases()
    readme = headline((ROOT / "README.md").read_text(encoding="utf-8"))
    counts = stated_counts(readme)
    assert counts == {expected}, f"README states {sorted(counts)}, corpus has {expected} replayable cases"


def test_accuracy_doc_count_matches_the_corpus() -> None:
    expected = replayable_cases()
    doc = headline((ROOT / "docs" / "accuracy.md").read_text(encoding="utf-8"))
    counts = stated_counts(doc)
    assert counts == {expected}, f"docs/accuracy.md states {sorted(counts)}, corpus has {expected}"


def test_the_corpus_has_both_slices_and_no_ambiguity() -> None:
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    replayable = [c for c in corpus["cases"] if "excluded" not in c]
    excluded = [c for c in corpus["cases"] if "excluded" in c]
    frame = [c for c in replayable if c.get("slice") == "frame-in-repo"]
    no_frame = [c for c in replayable if c.get("slice") == "no-frame-in-repo"]
    assert len(replayable) == len(frame) + len(no_frame), "every replayable case must have a slice"
    assert frame and no_frame
    assert len(excluded) <= 1, "more than one exclusion needs a doc change, not a silent skip"
