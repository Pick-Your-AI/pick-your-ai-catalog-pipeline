# Relations, taxonomy and localization projections (draft, synthetic)

Work item: CP-02.04. This is a draft. It does not change the frozen builder `contracts/v1/` import and is not an accepted contract. Fixtures in tests are synthetic.

## Relationships (`schemas/relationship.schema.json`)

Relation types: `authored_by`, `offered_by`, `evaluated_on`, `runs_on`, `superseded_by`, `derived_from`, `compatible_with`, `suitable_for`.

| Rule | Check |
| --- | --- |
| `compatible_with` and `suitable_for` need a known direction and at least one evidence reference | `relationship_errors` |
| Support is `claimed`, `observed`, `reviewed` or `unknown` | schema |
| `observed` needs evidence. `reviewed` needs a review reference. The code does not verify the reference. | `relationship_errors` |
| Version and region limits are `unknown`, `any_version` / `all_regions`, or `listed` with values | `relationship_errors` |

Unknown coverage stays `unknown`. It is never read as "any version" or "all regions".

## Taxonomy (`schemas/taxonomy.schema.json`)

Five separate dimensions: `task`, `modality`, `sector`, `language`, `geography`.

- A term id does not depend on a label. A label change or a new translation changes no id and no count.
- An entity may have terms in several dimensions and several terms in one dimension.
- `facet_counts` counts each canonical entity once per term. An entity that is a `duplicate_of` another is counted as the other.
- A geography term, or a term marked `regulated_use`, needs `explicit_evidence` with evidence references. A `generic_tag` assignment for these terms is rejected.
- `project(doc, locale)` returns the label for that locale or `unknown`. It never copies a label from another language.

## Limits

- The check code is in `src/taxonomy/projection.py`. It is offline and does not fetch anything.
- No real taxonomy term list exists. [gap] The real term list comes from the accepted research taxonomy (research issues #509 and #40); this change does not copy or restate it.
- Evidence and review references are strings. They are not resolved or checked against a ledger or a real review.
- This work depends on CP-02.01 and CP-02.02 (draft PR #136 for CP-02.02). It uses no code from them. Do not accept it before they are accepted.
