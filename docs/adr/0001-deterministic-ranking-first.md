# Deterministic ranking first; the model never reorders

Status: accepted, 2026-12-28.

A wrong ranking costs someone real time: they read the wrong diff, or trust a plausible answer. A model in the ranking path makes the accuracy table unmeasurable, because the same repository and the same trace stop producing the same answer.

Decision: ranking is arithmetic over evidence records. The AI step may read the evidence and write prose; it cannot add, remove or reorder a hypothesis. Consequence: the study stays reproducible, and we give up the occasional case where a model would have guessed right.
