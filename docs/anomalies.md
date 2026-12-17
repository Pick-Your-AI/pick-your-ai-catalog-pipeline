# Synthetic conflict and anomaly detection (draft)

Refs [CP-07.03, issue #35](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/35). Partial, offline and synthetic. Not an accepted detector, review queue or source policy.

`src/validation/anomalies/` works on flat synthetic claims: subject, field (price, capability, license, identity, measurement), scope, value, unit, currency, source, evidence reference and observation time. Prices and measurements are exact decimal strings. Unknown is the explicit value `unknown`.

## Conflicts

`group_conflicts()` groups claims with the same subject, field and scope that give different answers (value, unit or currency). The output follows `schemas/conflict.schema.json`.

- Every candidate claim stays in the output with its evidence reference. Nothing is merged or dropped.
- There is no winner, vote or score. `status` is always `unadjudicated`, `resolution` is always `null`, `selection_method` is always `none`. Three sources that agree and one that disagrees is still a conflict. An explicit `unknown` is its own candidate and is not outvoted.
- The same subject and field in different scopes (version, region) are listed as `variations`. They are not alerts.
- The `route` is a draft label for the kind of authority: `price_semantics_authority`, `claim_conflict_authority` or `source_rights_authority`. It is not a named person and no queue owner is accepted.

## Anomalies

`detect(previous, current, thresholds)` returns review flags. Thresholds are caller input keyed `<source_id>|<field>`, with `max_ratio` (`>= 1`, exact price ratio in either direction) or `min` and `max` (`min <= max`, plausible measurement range). **There are no default thresholds.** Numeric comparisons compare exact `Decimal` values while preserving original strings in conflict candidates.

| Change | Rule |
| --- | --- |
| Multiple claims for the same source, subject, field and scope in one snapshot | Always flagged `ambiguous_claim` (order-independent) |
| Claim gone from the later list | Always flagged `disappeared` |
| License, identity or capability value changed | Always flagged |
| Price unit or currency changed (including when both values are `unknown`), or price became or left `unknown` | Always flagged (not compared by ratio) |
| Price ratio above `max_ratio`, or price change involving a zero or negative price | Flagged `price_jump` |
| Measurement unit changed | Always flagged `measurement_unit_changed` (not range-checked as a pass) |
| Measurement became or left `unknown` | Always flagged `measurement_became_or_left_unknown`, with or without a threshold |
| Current measurement outside `min` to `max` (current-value plausibility only; in-range shifts from `previous` are not flagged) | Flagged `implausible_measurement` |
| Price or measurement rule with no threshold for that source and field | Flagged with `threshold_status: missing` so an unset threshold is never a silent pass |

Flags never carry a replacement or corrected value. The action is always `route_to_review`.

`tests/anomalies/thresholds.json` holds synthetic test values for one fictional source. Real per-source and per-field thresholds, with their false-positive evidence, do not exist yet [gap]. Each needs source-specific evidence and an accepted owner.

## Evaluation

`evaluate()` runs labeled synthetic histories and counts true alerts, missed material changes, noisy alerts and correctly quiet histories, plus how many alerts came only from a missing threshold. The tests use four tiny histories. This shows the counting works. It is not a measured false-positive rate.

## Not done (issue #35 stays open)

- Real thresholds by source and field, and real false-positive evaluation on actual change histories.
- Routing to a real research or review authority, and alert delivery.
- Evidence strength from CP-06.02 and the admission step from CP-07.01 (draft PR #159) are not integrated. `src/validation/__init__.py` has the same content in that PR, so merge order does not matter.
- No independent review.
