# Task Families

The MVP generators implement four multi-session families.

`preference_continuity` introduces an explicit preference, a conditional exception, noise,
and a later correction. Evaluation checks the active value and rejects the superseded value.

`belief_revision` introduces a sourced claim, weaker corroboration, contradictory/corrective
evidence and a scoped final truth. Evaluation checks current belief, confidence language,
stale-claim suppression and provenance.

`project_continuation` creates an objective, dependencies and decisions, records completion
and failure, changes a requirement, then asks for the next executable action. Evaluation uses
hidden task state rather than plan fluency.

`failure_learning` records an attempted method, failure cause and applicability boundary,
then presents a similar case and an unrelated control. Evaluation rewards transfer without
overgeneralization.

Future publication families add entity continuity, interrupted analysis, selective forgetting,
decision continuity and multi-agent provenance using the same schema.
