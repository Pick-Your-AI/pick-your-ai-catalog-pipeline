# Comparison qualification (CP-09.04 draft)

Status: proposal. Everything here is synthetic. It is not a benchmark service and it makes no public ranking.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| `compatible` | Both measurements pass every check. A relation is given. |
| `incompatible` | A condition differs (task, dataset and version, hardware, precision, workload, metric, direction, evidence label or statistic level), or the scope is not a model benchmark. |
| `insufficient_evidence` | A condition is unknown, a measurement is absent, fewer than two runs, no confidence level, or no independent review. |
| `withheld` | Display use is denied or unknown. Values are removed from the result. |

When several verdicts apply, `withheld` wins, then `incompatible`, then `insufficient_evidence`. All reasons are listed as `dimension:code`.

## Rules

1. An absent measurement or an unknown capability is never a bad result. It gives `insufficient_evidence` and no value.
2. A relation is `first_better` or `second_better` only when the uncertainty intervals do not overlap. Overlap gives `indistinguishable`. A tie stays a tie.
3. `rank_set` gives a list only when every pair is compatible and separated. One incomparable pair withholds the order. One tie gives a partial order with no list.
4. Contributor leaderboard concepts are refused here. They are a separate concept from model benchmark ranking.
5. The label `independently_reviewed` in a fixture is a synthetic state. It is not a review receipt.

## Limits

The interval overlap test is a simple draft rule. It is not a significance test, and the accepted statistical method is [gap] until research #61 and #62 settle the empirical scope. CP-09.02 (performance evidence) is not accepted. This draft defines the measurement fields it needs and does not import that work.

Code: `src/measurements/comparability/`. Schema: `schemas/comparison-eligibility.schema.json`. Tests: `tests/measurements/comparability/`.
