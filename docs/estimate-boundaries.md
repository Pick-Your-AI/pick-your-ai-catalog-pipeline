# Estimate boundaries (CP-09.03 draft)

Status: proposal. Everything here is synthetic. It is not a calculator service, a price source or a ranking.

## What an estimate holds

- The formula ID and version. Only one synthetic formula exists in this draft.
- The scenario: region, workload, currency, time horizon in hours and the components left out on purpose.
- Every input with its role, kind, state, unit, source fact ID and fact version.
- A result as a range (`low` to `high`). There is no point estimate.
- A SHA-256 of the formula, scenario and inputs, so the lineage can be checked. Receipts store roles and excluded components in a fixed order before hashing. The hash is input lineage, not receipt identity: it does not cover `estimate_id`, so a rewritten ID still verifies.

## Input states

| State | Meaning |
| --- | --- |
| `measured` | One exact value from a named fact and fact version. |
| `assumed` | A range with a written basis. It is never shown as measured. |
| `unknown` | No value. The reason is kept. It is never zero. |

Rates, utilization, power draw, amortization and labor are separate roles. A rate is not a power measurement, and a labor figure is always an assumption in this draft.

The role is the only check that ties a value to its meaning. The code makes sure that each input has the kind and unit of its role. It does not check that the size of the value fits the role. The only value checks are these: every value is a non-negative decimal (the decimal format has no sign), and utilization is not above one. A value is trusted once its role is declared. If a value is put under the wrong role (for example, a power draw recorded as a compute rate), the estimate can still be `bounded`, and it is wrong. This draft has no accepted per-role ranges to catch this. Such ranges are [gap].

The schema checks structure and types only. It cannot compare two fields, so the numeric rules are enforced in `derive_estimate` instead: an assumed range must have `low` not above `high`, `utilization` must be at most one, and `horizon_hours` must be positive. `derive_estimate` also matches kind and unit to the role. A receipt can be schema-valid and still not derive; `verify_estimate` returns `False` for it, the same result as a tampered receipt.

## Rules

1. An unknown input withholds the component that needs it. A withheld component withholds the total. A component left out on purpose is listed as `excluded`, and the total says so in its qualifiers. Exclusion comes first: an excluded component's inputs are ignored, so an unknown input on an excluded component does not withhold the total and adds no `missing_` reason.
2. Rounding widens the range: the low value rounds down and the high value rounds up, at 12 decimal places.
3. An estimate is a value. A newer source price makes a new estimate with a new ID. It never edits an earlier one. `differs_from_current` only reports a difference.
4. `ranking_eligible` is always `false`. This draft makes no cost or energy ranking. Comparability rules are CP-09.04.
5. `publication_eligible` is always `false`. No currency conversion, source retrieval or rights decision happens here.
6. A component whose rounded upper bound reaches `1e18` is recorded as `out_of_range` and withholds the total. The total is also withheld when individually representable components sum to an upper bound of `1e18` or higher.

## What this does not show

A passing check shows that a stored estimate re-derives from its stored inputs under this formula version. It does not show that an input is true, current, cleared for use or independently reviewed. Real prices come from CP-09.01 facts, and real performance evidence comes from CP-09.02. Neither is accepted yet.

Code: `src/estimates/lineage/`. Schema: `schemas/derived-estimate.schema.json`. Tests: `tests/estimates/lineage/`.
