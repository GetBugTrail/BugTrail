# Coverage-dependent signals need a coverage artifact

Status: accepted, 2026-12-28.

Any claim that changed lines are uncovered needs coverage, which is an artifact of a test run, not a property of the repository. Inferring it statically would be a guess wearing a number.

Decision: a coverage signal exists only when CI supplies coverage.xml or an equivalent report. Without one the signal is skipped and the output says no coverage data supplied. Consequence: one fewer signal on repos that do not upload coverage, and never an invented one.
