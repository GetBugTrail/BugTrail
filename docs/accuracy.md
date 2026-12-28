# How well BugTrail works, measured

Twenty-three real bug reports from two public repositories, each already fixed, run
through BugTrail at the commit before its fix. The rule was written down before any case
ran and has not changed since.

## The rule

- **Sample**: closed issues whose body contains a stack trace, linked to a merged pull
  request that closes the issue with a keyword. The PR's landing commit is the fix commit.
- **Ground truth**: at the fix commit's parent, the commits `git blame` returns for every
  line the fix removed or modified.
- **hit@1 / hit@3**: the top hypothesis commit, or any of the top three, is one of those
  blame commits.
- **file@1 / file@3**: the top hypothesis (or any of the top three) names a file the fix
  changed. Reported separately, never folded into the hit columns.
- **miss**: no hypothesis, or none of the above.

No case was re-scored after seeing the output. Cases that could not be resolved are listed
below with the reason.

## Numbers

| slice | cases | hit@1 | hit@3 | file@1 | file@3 |
| --- | --- | --- | --- | --- | --- |
| all | 23 | 3 (13%) | 5 (22%) | 5 (22%) | 9 (39%) |
| trace had at least one frame from the repo | 13 | 3 (23%) | 5 (38%) | 5 (38%) | 9 (69%) |
| trace had no frame from the repo | 10 | 0 | 0 | 0 | 0 |

^1 Accuracy, not silence. After the no-frame fallback, 2 of these 10 return a labelled weak
lead instead of nothing, and neither is the bug-introducing commit. See Provenance.

Per repository: scikit-learn 18 cases (hit@3 4, file@3 6); pandas 5 cases (hit@3 1,
file@3 3).

### Provenance, and the one row that has moved

Measured on 2026-12-28 against scikit-learn at `d7914e8` and pandas at `e398c4f`, with
BugTrail at `8bf768d` (0.2.0 plus the no-frame fallback).

The no-frame row was first measured *before* that fallback existed, when a trace with no
frame from the repository produced no hypothesis at all. Re-measured on the same day against
the current main build (the fallback plus its precision fixes), all 10 cases again: 2 now
return a labelled weak lead at 30-35% instead of nothing, neither of them the
bug-introducing commit, and the other 8 still return nothing.

So the zero in that row is about accuracy, not about output. The fix changed what the tool
says in that case, not whether it is right.

## What the split means

Ten of these 23 real bug reports contain no frame from the project they were filed
against: the traceback is the user's own code plus another library. On those BugTrail has
nothing to connect to the repository and says so instead of guessing.

On the 13 that do contain a project frame, it names the right file in the top three 9 times
and the exact bug-introducing commit 5 times. "Right file, wrong commit" is the common
shape, and it is what blame-based ranking buys.

## Every case

| repo | issue | frames from the repo | culprit commit in top 3 | fix file in top 3 |
| --- | --- | --- | --- | --- |
| scikit-learn | [#35384](https://github.com/scikit-learn/scikit-learn/issues/35384) | yes | no | yes |
| scikit-learn | [#35347](https://github.com/scikit-learn/scikit-learn/issues/35347) | no | no | no |
| scikit-learn | [#35341](https://github.com/scikit-learn/scikit-learn/issues/35341) | no | no | no |
| scikit-learn | [#35164](https://github.com/scikit-learn/scikit-learn/issues/35164) | yes | no | no |
| scikit-learn | [#35038](https://github.com/scikit-learn/scikit-learn/issues/35038) | yes | no | yes |
| scikit-learn | [#34883](https://github.com/scikit-learn/scikit-learn/issues/34883) | yes | yes | yes |
| scikit-learn | [#34744](https://github.com/scikit-learn/scikit-learn/issues/34744) | no | no | no |
| scikit-learn | [#34734](https://github.com/scikit-learn/scikit-learn/issues/34734) | yes | yes | yes |
| scikit-learn | [#34525](https://github.com/scikit-learn/scikit-learn/issues/34525) | no | no | no |
| scikit-learn | [#34338](https://github.com/scikit-learn/scikit-learn/issues/34338) | yes | no | no |
| scikit-learn | [#34175](https://github.com/scikit-learn/scikit-learn/issues/34175) | no | no | no |
| scikit-learn | [#33867](https://github.com/scikit-learn/scikit-learn/issues/33867) | no | no | no |
| scikit-learn | [#33844](https://github.com/scikit-learn/scikit-learn/issues/33844) | no | no | no |
| scikit-learn | [#33822](https://github.com/scikit-learn/scikit-learn/issues/33822) | no | no | no |
| scikit-learn | [#33614](https://github.com/scikit-learn/scikit-learn/issues/33614) | yes | no | no |
| scikit-learn | [#33472](https://github.com/scikit-learn/scikit-learn/issues/33472) | yes | no | no |
| scikit-learn | [#33146](https://github.com/scikit-learn/scikit-learn/issues/33146) | yes | yes | yes |
| scikit-learn | [#33034](https://github.com/scikit-learn/scikit-learn/issues/33034) | yes | yes | yes |
| pandas | [#71459](https://github.com/pandas-dev/pandas/issues/71459) | yes | no | yes |
| pandas | [#71189](https://github.com/pandas-dev/pandas/issues/71189) | yes | yes | yes |
| pandas | [#71128](https://github.com/pandas-dev/pandas/issues/71128) | yes | no | yes |
| pandas | [#69014](https://github.com/pandas-dev/pandas/issues/69014) | no | no | no |
| pandas | [#68310](https://github.com/pandas-dev/pandas/issues/68310) | no | no | no |

## What this does not cover

- Two Python libraries. No JavaScript, PHP or Go cases, so those adapters are covered by
  the test suite's fixtures, not by this table. The reason is worth stating: when I tried to
  extend the sample to PHP and Node, the bug reports rarely contained a stack trace at all
  (40 of 40 sampled filament issues, 35 of 40 axios issues, 11 of 12 livewire issues). Bug
  trackers mostly hold descriptions and reproduction snippets, not traces.
- Library maintainers' traces are the friendliest case for a blame-based tool, because the
  frames point into the project. An application developer pasting a trace from their own
  service will hit the no-frame case more often, so the real-world split is probably worse
  than 10 in 23.
- Ground truth is "the commit that wrote the line the fix changed". A bug caused by an
  interaction across files counts as a miss even when the tool pointed somewhere useful.
