# Hotspots is churn with context until it beats churn

Status: accepted, 2026-12-28.

The first study, on scikit-learn at two cut-offs, showed the composite score predicting future bug-fix files 2.1-2.7x better than the base rate, while plain churn predicted 2.3-3.3x. The extra signals added nothing measurable.

Decision: no claim of a better ranking until a weighting beats the churn baseline on a held-out repository with the rule fixed in advance. Until then the command is described as churn with context and its output shows every column, so a reader can check. Consequence: the feature ships honestly and the study stays in the repo as the thing that decides whether it ever earns a stronger claim.
