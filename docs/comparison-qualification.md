# Comparison qualification (CP-09.04 draft)

Status: proposal. Everything here is synthetic. It is not a benchmark service and it makes no public ranking.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| `compatible` | Both measurements pass every check. A relation is given. |
| `incompatible` | A condition differs (task, dataset and version, hardware, precision, workload, metric, unit, measurement scope, direction, evidence label or statistic level), or the scope is not a model benchmark. |
| `insufficient_evidence` | A condition (including unit or measurement scope) is unknown, a measurement is absent, fewer than two runs, no confidence level, no independent review, or an `estimate` evidence label. |
| `withheld` | Display use is denied or unknown. Every field derived from the measurements is removed from the result; only the measurement ids are kept. |

When several verdicts apply, `withheld` wins, then `incompatible`, then `insufficient_evidence`. All reasons are listed as `dimension:code`. Different known datasets with a missing version produce both `dataset:differs` and `dataset:unknown`. Under `withheld`, only the `source_use:` reasons are listed, because the other reasons are derived from the withheld measurement.

## Rules

1. An absent measurement or an unknown capability is never a bad result. It gives `insufficient_evidence` and no value. The conditions of an absent measurement are not compared, so it never gives a `differs` reason.
2. An `estimate` is not a measured grade. It gives `insufficient_evidence` with `evidence_label:estimate` and is never ordered.
3. A relation is `first_better` or `second_better` only when the closed uncertainty intervals are strictly separated. Intervals that share a boundary or overlap give `indistinguishable`. Confidence levels are decimal fractions strictly between zero and one. Equal values such as `0.95` and `0.950` qualify at the same level and retain their supplied forms in the result.
4. `rank_set` gives a list only when every pair is compatible and separated. One incomparable pair withholds the order. One tie gives a partial order with no list.
5. Contributor leaderboard concepts are refused here. They are a separate concept from model benchmark ranking.
6. The label `independently_reviewed` in a fixture is a synthetic state. It is not a review receipt.

## Limits

The interval overlap test is a simple draft rule. It is not a significance test, and the accepted statistical method is [gap] until research #61 and #62 settle the empirical scope. CP-09.02 (performance evidence) is not accepted. This draft defines the measurement fields it needs and does not import that work.

Code: `src/measurements/comparability/`. Schema: `schemas/comparison-eligibility.schema.json`. Tests: `tests/measurements/comparability/`.
