# Pre-registration 001: ranking by the symbols and call path in the trace

Written and committed before the code was changed and before any case was re-run, on
2026-12-28. The point of writing it first is that the rule cannot be adjusted after seeing the
result.

## Why

The re-baselined study puts hit@1 and hit@3 at 2 of 13 frame cases. The ranking is anchored on
blame: the commit that last changed the line in the trace. That signal answers "who last touched
this line", which is often a refactor months before the bug. The hypothesis to test is that
commit identity is better predicted by evidence that the commit touched the *symbols and call
path the trace names*: the function in each frame, and the function's signature.

## The change

Signals, with the weights to be used:

| signal | weight | what it means |
| --- | --- | --- |
| the commit removes a symbol the error names (existing) | 1.3 | unchanged |
| the commit changes a manifest for a dependency the error names (existing) | 0.3 | unchanged |
| **the commit's diff touches a function named in a trace frame (new)** | **0.9** | the trace says this function was executing; the commit edited it |
| **the commit changes that function's definition or signature (new)** | **+0.4** | a stronger form of the same fact |
| blame on the frame line (existing) | base, 1.0-1.1 | demoted in effect, because a symbol hit now outscores it |
| a file in the trace changed (existing) | 0.5 x base | unchanged |
| commit message matches the error (existing) | up to 0.3 | unchanged |

Nothing else changes: same corpus, same command, same evidence strength semantics, same report.

## The rule for keeping it

Measured on `docs/study/corpus-accuracy.json` with `bugtrail study`, frame slice of 13 cases,
against the current numbers hit@1 2, hit@3 2, file@1 5, file@3 8.

- **Keep** the change only if hit@3 rises above 2 **and** file@3 does not fall below 8.
- If hit@3 rises and file@3 falls, the change is rejected, because a commit claim bought by
  losing the file claim is not worth having.
- If hit@3 does not rise, revert the code and record the attempt in an ADR.

No tuning after the result: if it fails, the weights are not adjusted and re-run in this round.

## Result, added after the run

| frame slice (13 cases) | before | after |
| --- | --- | --- |
| hit@1 | 2 | 1 |
| hit@3 | 2 | 5 |
| file@1 | 5 | 6 |
| file@3 | 8 | 10 |

The condition was met: hit@3 rose above 2 and file@3 did not fall below 8. **Kept.** hit@1 fell
from 2 to 1, which the rule did not forbid but is recorded here and in `docs/accuracy.md`, and
it is why the README now talks about the top three rather than the top one.
