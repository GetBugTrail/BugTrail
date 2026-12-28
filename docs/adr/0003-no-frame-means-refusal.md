# No frame from the repository means refusal, not a guess

Status: accepted, 2026-12-28.

A trace can arrive with no frame inside the repository: a dependency failed, or the app runs from an installed copy. Guessing a commit from a trace that never mentions our code would look confident and be wrong.

Decision: refuse explicitly. After the fallback shipped, a labelled weak lead at 30-35% is allowed, with the reason that the error names a symbol this commit changed and no frame is in the repo. Consequence: the tool is silent or humble in the case that is 10 of 23 real reports, which is the honest outcome.
