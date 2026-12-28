# Test impact, measured

`bugtrail impacted` lists the test files a change touches, by import reachability: parse each
file's imports, map them onto the repository's own files, and select every test whose import
closure reaches a changed file. Python uses the AST; the other adapters match import, require and
use patterns by path.

## What the recall number covers

The figure is measured **per commit that touched both source and test files**. The test files such
a commit touched stand in for "the tests the change had to update". It says nothing about commits
that touched no tests, and nothing about bugs whose tests were never updated, so it is a floor on
usefulness, not a guarantee. A reader who assumes it covers every commit is reading it wrong.

| population | cases | recall (any) | recall (all) | empty selections | mean share of suite selected |
| --- | --- | --- | --- | --- | --- |
| scikit-learn, flat layout | 53 | 0.981 | 0.925 | 0 | 0.60 |
| BugTrail itself, src layout | 22 | 0.955 | 0.773 | 0 | 0.40 |

Provenance, so the numbers can be re-produced rather than trusted:

| population | repository at | command |
| --- | --- | --- |
| scikit-learn | `d7914e80432c3d0ae44911ab67b4aeb0e3c2d391` | `python tools/impact_study.py <repo> 170` |
| BugTrail | `fa3d540763fb63f6e1ccae62cdfbfc1d2ccc6e2d` | `python tools/impact_study.py <repo> 200` |

The suite fraction is a share of the test files in the tree that was measured, so an uncommitted
patch that adds a test file moves the fraction while the recall figures stay fixed. The script
prints `test_files_in_tree` for exactly this reason: it identifies which tree produced a number.

Both measured 2026-12-28 with the engine in this commit. The study script prints its own
provenance (repository remote, HEAD sha, commit limit, case count, date) in every run, so a table
copied out of it carries what a reader needs to reproduce it. The scikit-learn run takes roughly two and a
half minutes on a warm clone, which is why it belongs in CI rather than in a person's afternoon;
a command window that kills it early is a short timeout, not a broken study.

Both populations are reported because they behave differently. A src-layout repository keeps its
package under `src/`, so a path-derived module name reads `src.pkg.mod` while the code imports
`pkg.mod`; without indexing both names the selection is empty on every case. That bug was real, it
was found on this repository, and the src-layout row is the measurement that would have caught it.

## What it is not

At a mean of roughly half the suite selected, this is **test ordering, not test skipping**. The
honest claim is "run these first". A savings claim needs the fraction well under a third, and the
attempt to get there failed (below).

## The experiment that failed

Pre-registered before running: treat package `__init__` modules as pass-through - count them when
reached, do not follow their imports - because an init re-exports and following it makes every
test in the repository depend on everything the package exports. Keep it only if the mean suite
fraction fell below 0.40 with recall (any) at or above 0.95.

Result on the same 53 scikit-learn cases: mean fraction fell to 0.23, but recall (any) fell to
0.83 and recall (all) to 0.74, with three commits producing no selection at all. **Rejected.** It
met the savings side of the rule and broke the correctness side, and a test selector that misses
the test is worse than one that runs too much.
