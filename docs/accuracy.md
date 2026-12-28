# How well BugTrail works, measured

Twenty-two real bug reports from two public repositories, each already fixed, run
through BugTrail at the commit before its fix. A twenty-third was collected and is excluded: its
issue body is not available from the API, so there is no trace to replay. The rule was written down before any case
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
| all | 22 | 1 (5%) | 5 (23%) | 6 (27%) | 10 (45%) |
| trace had at least one frame from the repo | 13 | 1 (8%) | 5 (38%) | 6 (46%) | 10 (77%) |
| trace had no frame from the repo | 9 | 0 | 0 | 0 | 0 |

These are the numbers `bugtrail study --corpus docs/study/corpus-accuracy.json` prints. One of
the twenty-three cases (scikit-learn #33822) has no issue body available from the API, so it
carries an exclusion reason in the corpus instead of a trace, which is why the replay covers 22.

Accuracy, not silence: after the no-frame fallback, 2 of these 10 return a labelled weak
lead instead of nothing, and neither is the bug-introducing commit. See Provenance.

Per repository: scikit-learn 18 cases (hit@3 4, file@3 6); pandas 5 cases (hit@3 1,
file@3 3).

### Provenance

Measured on 2026-12-28 against scikit-learn at `d7914e8` and pandas at `e398c4f`. The corpus,
including how each trace text was obtained, is `docs/study/corpus-accuracy.json`; the command
that reproduces the table above is `bugtrail study`, and a CI job runs it on every push to main
and nightly.

The no-frame row was first measured before the fallback existed, when a trace with no frame from
the repository produced no hypothesis at all. After the fallback, 2 of these 9 return a labelled
weak lead at 30-35% instead of nothing, and neither is the bug-introducing commit. So the zero in
that row is about accuracy, not about output: the fix changed what the tool says in that case,
not whether it is right.

**The ranking changed once, and this table is the after.** The earlier version of the ranking
was anchored on blame and scored hit@1 2, hit@3 2, file@1 5, file@3 8 on the frame slice. The
experiment that replaced it is pre-registered in `docs/study/preregistration-001.md`: weight the
evidence that a commit touched a function the trace names, and demote blame to one signal among
others. It was kept because hit@3 rose from 2 to 5 while file@3 rose from 8 to 10, which was the
condition written down before the run. hit@1 fell from 2 to 1, and that is in the table above
rather than hidden.

**An earlier version of this page reported hit@1 3, hit@3 5, file@1 5, file@3 9 for the frame
slice.** Those numbers came from a scratch run whose per-case output is not reproducible from
the corpus: for at least one case it recorded three hypotheses where the current build and the
`8bf768d` build both produce five, which moves a ground-truth commit from rank three to rank
four. Rather than publish a number nobody can re-run, this page reports what the command in the
repository prints. If the corpus is extended the numbers move with it, and the CI job fails when
they drop below the floors in `.github/workflows/study.yml`.
