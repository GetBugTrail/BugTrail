# Claims

Every public claim, the command that reproduces it, the number, the date it was measured, the
corpus, and the CI job that guards it. A claim with no command does not get published.

| # | Claim (as published) | Reproduce with | Number | Measured | Corpus | Guard |
|---|---|---|---|---|---|---|
| 1 | The file is in the top three about seven times in ten, when the trace has a frame from your code | `python tools/accuracy_study.py --json` | file@3 9/13 (69%) | 2026-12-28 | scikit-learn `d7914e8`, pandas `e398c4f`, 23 reports | none yet (corpus not in repo) |
| 2 | The exact commit is in the top three about four times in ten | same | hit@3 5/13 (38%); hit@1 3/13 (23%) | 2026-12-28 | same | none yet |
| 3 | With no frame from the repo it says so instead of guessing | `bugtrail investigate --error <trace-without-repo-frame>` | 0 of 10 correct; 2 of 10 labelled weak leads after the fallback | 2026-12-28 | same, no-frame slice | none yet |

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
