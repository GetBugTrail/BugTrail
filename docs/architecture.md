# Architecture

One page, kept true. If a line here stops being true, change it in the same commit that broke it.

## What BugTrail is

A command-line tool that takes a runtime failure (a stack trace, a log excerpt) and a git
repository, and ranks the commits that probably caused it, printing the reason behind every
score. It also ranks the files where bug fixes keep landing (`hotspots`). It runs locally, needs
no account, and its ranking path never calls a model.

## Module map

```
src/bugtrail/
  cli.py              the seven-plus commands; thin, no logic beyond argument handling
  config.py           bugtrail.toml, read and written by `init`
  demo.py             builds a throwaway repo and runs a real investigation on it
  storage.py          SQLite session store in .bugtrail/ (sessions, error signatures, cost)
  adapters/           one per language, plus git; registry picks by extension
    base.py git.py python.py javascript.py go.py php.py registry.py
  evidence/           graph.py (nodes and edges), models.py (typed evidence records)
  engines/
    detective.py      turns evidence into ranked hypotheses
    evidence.py       the signals: path resolution, blame, diff shape, dependency and log facts
    hotspots.py       bug-fix churn x decision density per file
  investigation/      pipeline.py (orchestration), report.py (rendering), session.py (records)
  ai/                 optional provider call and cost ledger; never in the ranking path
```

## Data flow, trace to ranked commits

```
trace text
  -> frames            (adapters/*: language-specific parsing)
  -> files             (evidence.py: path resolution against the repo root)
  -> commits           (adapters/git.py: blame, file history, root-commit fallback)
  -> evidence graph    (evidence/graph.py: nodes = frames, files, commits, diffs, deps, logs)
  -> hypotheses        (engines/detective.py: score each commit, with reasons)
  -> report            (investigation/report.py: ranked list, evidence strength, next command)
  -> session           (storage.py: SQLite, so `history`, `report` and `cost` can read it later)
```

`hotspots` is a second entry point that skips the trace: commits -> per-file statistics ->
score -> table. It shares the git adapter and the source-file rules, nothing else.

## Invariants

1. **The deterministic path never calls a provider.** `--no-ai` and the default both produce a
   complete ranked report with no network access.
2. **Every score carries its reason.** A hypothesis without a printable reason is a bug.
3. **Evidence strength is a stated percentage with a named meaning**, not a probability. "20% -
   recent changes to a file that appears in the trace" is the whole claim.
4. **No frame from the repository means an explicit refusal**, or after the fallback a lead
   labelled weak (30-35%). Never an unlabelled guess.
5. **The AI step may only read the evidence.** It cannot add, remove or reorder a hypothesis.
6. **Every published number is reproducible by a command in `docs/claims.md`.**

## Extension points

- **New language:** subclass `adapters/base.py`, register in `adapters/registry.py`, add a zoo
  case in `tests/zoo.py`.
- **New signal:** compute it in `engines/evidence.py`, attach it to a graph node, give the
  detective a weight for it, and add a unit test that fails if the signal stops firing.
- **New output:** a renderer in `investigation/report.py`, or a new command that reads the
  session store.
- **New repository-level question** (like hotspots): a module under `engines/`, a thin CLI
  command, and a study script that measures whether it predicts anything.

## Where the numbers live

`docs/accuracy.md` holds the measured investigation accuracy. `docs/claims.md` holds every
public claim with the command that reproduces it and the CI job that guards it. The CI job
`study-guard` replays the accuracy study and fails the build if hit@3 or file@3 drops below the
published figure.
