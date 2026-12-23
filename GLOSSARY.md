# Catalog Pipeline glossary

**Branded copies:** [PDF, Word and web page](https://github.com/Pick-Your-AI/Knowledge-Base/tree/main/documents/glossaries/catalog-pipeline)

Scoped reading guide for #121, checked 2026-12-12 against main `c5e8d28`. These are **proposed vocabulary bindings**, not frozen dictionary entries or changes to existing wire values.

The IDs and upper classes below come from the main-supported subset of [PossumXI’s #125 hand-back](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/cfd8e46e57da3c4911669ca26ca80e8141c8d15f/docs/contracts/vocab-handback-draft.yaml). Component-kind and unknown citations point to existing main files. The source entry uses the cited-locator sense and points to the corresponding schema field. Proposed modality, category, billing and dataset mappings remain in [#125](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/125), stacked on #116; their acceptance is not duplicated here.

| Label / ID | Upper class | Scoped definition | Local evidence |
| --- | --- | --- | --- |
| component kind · `term.component.kind` | `upper.Classification` | One of the 29 frozen builder v1 component kinds from component-registry.json. | [docs/ARCHITECTURE.md:95](docs/ARCHITECTURE.md#L95) |
| entity kind · `term.pipeline.entity_kind` | `upper.Classification` | One of the pipeline draft record's 27 entity_kind values. A pipeline-side discriminator, distinct from the 29 builder kinds. | [schemas/v0.1/catalog-record.schema.json:24](schemas/v0.1/catalog-record.schema.json#L24) |
| evidence class · `term.evidence.class` | `upper.Evidence` | Evidence type, not a rank. Primary documentation, Vendor claim, Independent measurement, Estimate. | [schemas/v0.1/catalog-record.schema.json:111](schemas/v0.1/catalog-record.schema.json#L111) |
| confidence · `term.evidence.confidence` | `upper.Status` | Ordinal confidence (Unverified, Low, Medium, High). A separate axis from evidence class; never merged with it. | [schemas/v0.1/catalog-record.schema.json:119](schemas/v0.1/catalog-record.schema.json#L119) |
| claim · `term.evidence.claim` | `upper.Claim` | One scoped assertion. Subject, field path, value or explicit unknown, unit, scope, evidence. | [docs/ARCHITECTURE.md:51](docs/ARCHITECTURE.md#L51) |
| unknown · `term.status.unknown` | `upper.Status` | Value not established. Never zero, false or pass. | [schemas/v0.1/catalog-record.schema.json:99](schemas/v0.1/catalog-record.schema.json#L99) |
| verification status · `term.evidence.verification_status` | `upper.Status` | Verification state of a claim or record (not_verified, independently_reproduced). Neither value means true. | [schemas/v0.1/catalog-record.schema.json:127](schemas/v0.1/catalog-record.schema.json#L127) |
| review state · `term.evidence.review_state` | `upper.Status` | Evidence review state (unknown, source_checked, reviewed, independently_reproduced). | [schemas/evidence-assessment.schema.json:15](schemas/evidence-assessment.schema.json#L15) |
| receipt · `term.evidence.receipt` | `upper.Evidence` | A dated receipt for a capture, review, release or approval. Identity only; a receipt is not a rights grant. | [docs/ARCHITECTURE.md:45](docs/ARCHITECTURE.md#L45) |
| source · `term.evidence.source` | `upper.Evidence` | The URL cited for material supporting a claim. | [schemas/v0.1/catalog-record.schema.json:166](schemas/v0.1/catalog-record.schema.json#L166) |
| rights decision · `term.rights.decision` | `upper.Rule` | A rights decision scoped by source, material, product and operation (permit, deny, conditional, unknown, revoked in the pipeline). | [schemas/v0.1/source-use-decision.schema.json:87](schemas/v0.1/source-use-decision.schema.json#L87) |

## Resolve labels by scope

- **Kind:** pipeline `entity_kind` has 27 values; builder component kind has 29. A label match does not establish a projection.
- **Evidence:** class, confidence, verification, review state and record lifecycle are separate axes. Source checking does not reproduce a benchmark; a reviewed vendor claim remains a vendor claim.
- **Source:** `term.evidence.source` is the cited-locator sense. A registered source (`sources[].source_id`), the cited material (`sources[].material_id`), source revisions and the builder `data_source` kind need their own scoped bindings; do not infer identity from this label.
- **Unknown:** each schema controls absent values and explicit unknown reasons. No unknown becomes zero, false, free, unsupported or a passed gate.
- **Rights:** retrieval, retention, display, redistribution, commercial use and derivation are separate operations. A hash or review receipt identifies evidence; it does not grant all operations.
- **Release:** model/dataset releases describe versioned entities; a catalog release manifest describes a delivery artifact. Neither a synthetic manifest nor a draft term is production acceptance.
- **Money and units:** price meters and physical units remain distinct. This glossary does not implement the proposed meter-field change or alter decimal precision.

The [index](INDEX.md) records namespace differences missed in the extracted report. The [Knowledge-Base dictionary](https://github.com/Pick-Your-AI/Knowledge-Base/tree/2927363c509d91bd800086ca124be5f181ae9a02/dictionary) is the shared reference at this check: its package is draft and individual entries carry their own status. These pipeline IDs are proposed hand-back entries, not asserted members of its frozen set. Freeze selection and routing under #122/#123 remain owner decisions.
