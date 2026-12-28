# Service objectives and telemetry rules (offline draft)

Refs [CP-14.03, issue #70](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/70).
This is a **partial, synthetic-only** draft. No service runs, no metric is
exported, and no objective below is approved. It does not claim an accepted
operating role, a measured workload or a deployed monitor.

## Separate questions

An operator must be able to tell these apart. Each has its own metric and no
metric stands in for another.

| Question | Metric name (`src/telemetry`) | Note |
| --- | --- | --- |
| Is acquisition healthy? | `source_success`, `source_lag` | Per source. A failed read is not source removal. |
| Are rights blocking work? | `rights_denials` | A denial is a correct outcome, not an error. |
| Is work stuck in review? | `quarantine_count`, `review_age` | Age of the oldest waiting item, per queue. |
| Did publication work? | `publish_failures` | Release availability. |
| What does it cost? | `cost_units` | Integer units. No currency or price is set here. |

Release availability, claim freshness and evidence confidence are three
different things (T1.S2). Telemetry for one must not be reported as the other.

## Objectives

No numeric target is set. Lag, review-age and availability targets need accepted
workload needs and measured source behavior, which do not exist yet:
`source lag target = [gap]`, `review age target = [gap]`,
`release availability target = [gap]`, `spend ceiling = [gap]`.
Do not copy a number from a vendor page or from a test fixture.

## What the offline code does

`src/telemetry/__init__.py` checks values the caller supplies:

- `build_alert` builds an alert from an enumerated metric, an enumerated
  severity, an integer and correlation IDs. It has no free-text field, so a
  payload, credential or restricted text has no place to go. Error messages do
  not repeat input.
- `correlation` links run, source, candidate, decision and release IDs. Each
  must be a reserved synthetic identity in this bootstrap.
- `check_label_sets` rejects metric labels outside the known lists and rejects a
  list of label sets with more distinct sets than a caller-supplied cardinality
  limit. It checks one call only. It keeps no state, so it does not detect growth
  across calls.
- `budget_action` returns `ok`, `degrade` or `pause`. A missing, zero or invalid
  ceiling returns `pause`. Reaching the ceiling pauses.
- Every count (alert value, budget value, cardinality limit) has at most 64
  decimal digits (`MAX_COUNT_DIGITS`, the same value as `MAX_INTEGER_DIGITS` in
  `src/security/input_controls.py`). A larger count is rejected. This is a
  structural limit that keeps every alert serializable. It is not a service
  target, a cost ceiling or a cardinality number.

It does not read a clock, call a service, store data or send anything.

## Limits

- Tests use fictional values only. They show that the rules fail closed. They are
  not simulated outages, a quota drill or a spend control.
- Not done: real instrumentation, trace propagation, dashboards, paging,
  per-source budgets from approved spend, and the T3 exercises. These need
  CP-04.04 and CP-10.02, which are not accepted, and an accepted runtime (D-010 is
  awaiting decision).
- Alert response steps are in the [alerts runbook](runbooks/alerts.md).
