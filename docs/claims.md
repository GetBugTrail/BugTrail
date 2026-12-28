# Claims

Every public claim, the command that reproduces it, the number, the date it was measured, the
corpus, and the CI job that guards it. A claim with no command does not get published.

| # | Claim (as published) | Reproduce with | Number | Measured | Corpus | Guard |
|---|---|---|---|---|---|---|
| 1 | The file is in the top three about eight times in ten, when the trace has a frame from your code | `bugtrail study` | file@3 10/13 (77%) | 2026-12-28 | scikit-learn `d7914e8`, pandas `e398c4f`, 22 replayable reports | `study` job, gated on the frame slice |
| 2 | The exact commit is in the top three about four times in ten | same | hit@3 5/13 (38%); hit@1 1/13 (8%) | 2026-12-28 | same | `study` job |
| 3 | With no frame from the repo it says so instead of guessing | `bugtrail study` | 0 of 9 correct; 2 of 9 labelled weak leads after the fallback | 2026-12-28 | same, no-frame slice | none yet |
| 4 | `impacted` selects the test a change had to update 98% of the time, over about 60% of the suite | `python tools/impact_study.py <repo> 170` at scikit-learn `d7914e8`; `python tools/impact_study.py <repo> 200` at BugTrail `fa3d540` | recall (any) 0.981, recall (all) 0.925, mean suite fraction 0.60 (53 cases); src layout 0.955, 0.773, 0.40 (22 cases) | 2026-12-28 | commits that touched both source and tests | none yet |

## Not published, and why

**Hotspots lift (not a published claim).** The study ranks files by churn alone as a baseline, and
churn beats the composite score on both cut-offs: lift 3.29 and 2.30 against our 2.66 and 2.12.
Reproduce with `python tools/hotspot_study.py <repo> <cutoff> <since>` on scikit-learn at the two
cut-offs, measured 2026-12-28. Plain churn beats it, so hotspots ships as a context view and not as
a claim; see `docs/adr/0008-hotspots-is-churn-with-context.md`. The honest statement today is that
churn predicts future bug-fix files and our extra signals add nothing measurable on this corpus.
Until a weighting beats the churn baseline on a held-out repository, hotspots is churn with context,
and its docs say exactly that.

## Rules

1. Choose the metric and the corpus before running the study, and record both here.
2. Publish misses. A hit rate without its denominator is not a claim.
3. Never publish a number produced by a build that is not the one tagged for release.
4. Every published number records the tree state it was measured on: repository, commit, and for
   share-of-suite figures the number of files in the denominator. A number without that cannot be
   replayed.
