# Price facts — proposed synthetic offline slice (CP-09.01, #43)

This is an **unaccepted draft**. It is not a price catalog, a live quote, a currency or region policy, or a publisher. The proposed contract (`schemas/price-fact.schema.json`) and module (`src/pricing/normalization/`) accept **only synthetic facts**. Frozen builder v1 (`Pricebook`, `CostEstimate`) is unchanged. `meter.builder_v1_meter` is a proposed projection only; `unmapped` means the v1 meter enum has no matching meaning, and no meaning is invented.

## Accepted inputs

- Research #39 cost semantics, at the accepted pin: commit `0009c66a611abc02d6bde2821efe8b4905606bad`, `research/T6-deployment-operations/cost-estimate.md` blob `dc97759ed922326ddf8d270e1861f627725a5a31`. The research `main` blob has changed since that pin; this draft was not re-reviewed against the newer blob. [gap]
- Research #41 freshness: a price is a current-state fact. `valid_from`, `valid_until` and `accessed_at` stay distinct. The age of a fact does not change its value (see [freshness](freshness.md)).
- Research #61 and #62 stay open. Nothing here is a benchmark, a capacity estimate or a hardware-fit claim.

## One price fact

Each fact names provider, route (product, model or endpoint), region, currency, meter, billable class, the published price and unit text **as the source shows them**, the exact unit price, the unit quantity, the charging interval, the price type, structured conditions, billing rules, validity dates, the access date, an evidence binding and a separate source-use reference.

- **Exact money.** Prices and quantities are decimal strings with at most 18 integer and 18 fraction digits. Floats, exponents, signs and separators are rejected. Arithmetic uses an exact decimal context. A result that is not exact (for example 1/3) is `unknown`, because no invoice rounding policy is accepted.
- **Published text is kept.** The canonical price per meter unit is `unit_price / unit_quantity`, returned beside the published strings and the factor. A per-1K row and a per-1M row stay different facts.
- **Interval.** The month basis is explicit: `per_month_30_day`, `per_month_730_hour` and `per_calendar_month` are different bases. No conversion between them is done.
- **Price type.** `list`, `discounted`, `promotional`, `contract`, `estimate`. A discounted or promotional fact must reference a list fact for the same provider, route, region, currency, billable meter and charging interval. The promotion can have its own conditions and published quantity factor. Rate selection uses list rates unless the request asks for another type.
- **Conditions.** Time-of-day window (UTC hours), volume tier, prompt-length band. Volume tiers with `tier_basis: all_units` apply the tier rate to the whole quantity. `marginal` tiers are recorded but not priced. Any `unparsed` condition blocks automatic selection.
- **Billing rules.** Rounding increments, minimum billable quantities and included allowances can be `evidenced` or `not_evidenced`. An allowance can also be `evidenced_none` when the evidence explicitly states there is no included allowance.
- **Evidence and rights are separate.** `evidence.claim_id` is a CP-06.01 ledger claim. [PR #132](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/132) added the synthetic ledger. This pricing draft checks the reference format only. `evidence.evidence_class` uses the research grades. Confidence is not stored here. `source_use_decision_ref` is a separate CP-03.01 decision reference or `null`; `null` keeps rights `unknown`. No reference grants a right.

## Rate selection

`select_rate(facts, request)` returns one rate or `unknown` with a fixed reason:

| Reason | Meaning |
| --- | --- |
| `no_matching_rate` | No fact for this exact route, region, currency, meter, price type and instant. There is no region, currency, route or time fallback. |
| `region_unknown` | Only facts with an unknown region exist. An unknown region never matches. |
| `ambiguous_rate` | More than one fact applies. |
| `unparsed_condition` | A candidate has a condition this draft cannot evaluate. |
| `quantity_needed_for_tier`, `prompt_length_needed` | A condition needs a request value that is absent. |
| `marginal_tier_not_priced` | Marginal tiers are out of this draft's scope. |

Validity dates and the time window are checked first, so an expired fact does not block a current one.

## Quote

`quote(facts, request)` takes every meter the build requires (for example tokens, storage, egress and retries) and the requested quantity for each.

- For this synthetic draft, round requested usage up to the increment, then use the greater of that result and the minimum for positive usage. Research #39 applies both rules before pricing under the vendor’s actual billing scope.
- A meter with no rate, no quantity or an unknown charging interval is `unknown`, with `amount: null`. **A missing price is never zero.**
- `complete_cost_claim` is `true` only when every required meter has a known rate, charging interval and quantity, an exact amount and evidenced rounding and minimum, and the evidence explicitly establishes that no allowance applies. An unknown allowance qualifies the line. An evidenced allowance qualifies the line until it can be applied once across all components in its scope.
- When the claim is not complete, `total` is `null`. `known_subtotal` gives the sum of the known lines with `partial: true`. The subtotal is before any allowance that has yet to be determined or applied. `unknown_meters` and `qualified_meters` list what is missing.
- A known line carries the selected rate's `unit_price`, `unit_quantity`, `interval` and `billable_class` beside the computed amount, so the line stays traceable to the fact it prices.
- If the sum of the exact line amounts is itself not exact, `quote` fails closed with a fixed-text `PriceFactError`. It does not return a rounded or partial total.
- `quote` passes `price_types` from the request to the rate selection for each meter. Without it, only list rates are used.
- Every quote is `synthetic: true`, `publication_eligible: false`, `rights_cleared: false`. No currency conversion is done.

## Offline verification

    python -m unittest discover -s tests/pricing -t . -v

All facts use fictional `urn:pya:synthetic:` identities and fictional rates. They are not vendor prices.

## Not done here

- Real price capture, source-use decisions and freshness receipts (CP-03, CP-05.03, CP-06).
- Marginal tiers, allowance application across components, currency conversion, invoice rounding and the default currency and region (an open #39 question).
- Projection into the frozen v1 Pricebook. That needs the cross-owner contract process.
- Independent review and receiving-owner acceptance.
