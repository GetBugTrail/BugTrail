# PR risk review

`bugtrail review --base origin/main` prints the signals a reviewer needs from a diff, computed
rather than guessed. The reusable workflow in `.github/workflows/pr-risk.yml` posts it as one
pull-request comment and updates that comment on every push instead of adding another.

## What it computes

| signal | how | why a reviewer cares |
| --- | --- | --- |
| hotspot files | the changed files ranked by bug-fix churn and decision density over the repo's history | the same file keeps breaking, so read it closely |
| tests to run first | import reachability from each test file to the changed source | an order, not a skip list |
| removed symbols still used | definitions the diff deletes or renames, counted elsewhere in the tree with `git grep` | the classic API-break regression |
| guard and broad-except changes | removed `if ... is None`, `try:`, `raise`, and added `except Exception:` lines | where error handling quietly changed |
| changed-line coverage | a supplied Cobertura XML against the added line numbers | what the tests do not execute, when a report exists |

Every one of those is arithmetic over the diff, the tree and its history. No model is called, and
nothing in the output is a probability.

## What it does not check

Correctness, intent, naming, performance, security, dependency risk, dynamic imports, plugin
registries, data-driven tests, and coverage when no report is supplied. The comment prints that
list, because a reviewer who cannot see the boundary of a check will assume it is wider than it is.

## The verdict

The comment leads with "Read closely: `a.py`, `b.py`" when signals fire, and with "Nothing in this
diff tripped a signal. That is not a clean bill of health" when they do not. There is no score and
no grade: a number with no meaning behind it is the thing this is meant to replace.

## Status

The command and the workflow are built and tested (131 tests at the time of writing). It has not
yet run on a real pull request, and until it does, the comment it produces is unproven as a
comment: readable in a test, unread in a thread. The first real run is the measurement that
matters, and it is the next step.

## Pinning

The workflow installs BugTrail from a ref that defaults to `v1`. That tag points at the newest
release, so a consumer gets the released tree rather than whatever main happens to hold, and a
workflow pinned to `@v1` runs the same code as the action on the Marketplace. Pass the `ref` input
to override it.
