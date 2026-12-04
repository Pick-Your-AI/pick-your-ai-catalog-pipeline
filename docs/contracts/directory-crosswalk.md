# Directory-to-builder crosswalk (proposed draft)

Refs [CP-02.02 (#9)](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/9) and
[CP-02.04 (#11)](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/11).

The datasets, applications and papers directory repositories each publish their own `0.1.0` record
schema. Those schemas are separate from the frozen builder contract v1. Their vocabularies differ:
for example, dataset modalities use title case (`Text`, `Speech & Audio`) while builder v1 uses
lowercase (`text`, `audio`). Applications also have a pricing model of their own. This draft records
how directory records relate to the 29 frozen builder component kinds without changing any of those contracts.

| Artifact | Purpose |
| --- | --- |
| [`src/directory/crosswalk.json`](../../src/directory/crosswalk.json) | Pinned upstream identities, kind links, vocabulary rules and research-document kind context |
| [`schemas/directory-crosswalk.schema.json`](../../schemas/directory-crosswalk.schema.json) | Structure of the crosswalk (`catalog-pipeline-directory-crosswalk-draft-0.1.0`) |
| [`src/directory/__init__.py`](../../src/directory/__init__.py) | Offline adapter: one record plus its schema bytes in, one link report out |
| [`scripts/check_directory_links.py`](../../scripts/check_directory_links.py) | Runs the adapter over real records at the pinned commits of local checkouts (`git show` only) |
| [`tests/test_directory_adapter.py`](../../tests/test_directory_adapter.py) | Coverage, fail-closed and quarantine tests; pinned real-input tests when `PYA_DIRECTORY_CHECKOUTS` is set |

## Boundaries

- The adapter never emits a v1 `catalog-item`. It reports **candidate links**. Each link names the
  required v1 `spec_<kind>` fields that the directory record does not carry. Projection needs those
  facts from an accepted producer, plus review, rights and publication decisions.
- `publication_eligible` is always `false`. A directory record's own `published` state is not carried forward.
- The adapter applies only `exact` and `exact_inverse` vocabulary rules. A `proposed` rule is shown
  as `proposed` with a reason, and its `applied` value stays `null`. `aggregate`, `unmapped` and `conflict`
  terms are also left unapplied, and so is any term missing from the crosswalk.
- Records are pinned by **schema bytes**, not by version label. Datasets PR #90 keeps
  `schema_version: "0.1.0"` but changes `dataset-record.schema.json`. A record read against those
  bytes is `quarantined` until the crosswalk is re-reviewed against them.
- The adapter does not fetch URLs. Link availability is the producer's recorded source state
  (`recorded_available`, `recorded_unavailable`, `recorded_not_current`). A URL with no source entry is
  reported as `not_observed`, and dataset and paper links are `not_recorded`.
- Pricing never defaults to `free`. Without an exact rule, `billing_class` stays `unknown` with a reason.
  This includes a record with no pricing claim, `contact_sales`, `custom`, a zero amount, a usage meter
  and a recurring plan. Recurring and one-time prices have no v1 `billing_class` value. They belong to the
  Pricebook semantics owned by research #39.

## Coverage at the pinned commits

| Source | Record shape → status | Builder kinds |
| --- | --- | --- |
| Datasets | `dataset` + Training Corpus / Fine-tuning & Instruction → candidate | `training_dataset` |
| Datasets | `dataset` + Evaluation Benchmark or Safety & Red-team → ambiguous | `training_dataset` / `evaluation_suite` |
| Datasets | `dataset` + Retrieval & Embedding Corpus → ambiguous | `data_source` / `knowledge_base` |
| Datasets | `dataset` + Synthetic or Domain/Specialized → undetermined (origin/scope, not role) | — |
| Datasets | `benchmark` → candidate | `evaluation_suite` |
| Applications | product, family, release, offering, feature, vendor, price → no builder kind | — |
| Applications | `integration` entity → ambiguous | `integration` / `tool` |
| Applications | `model` entity → candidate after T1 identity resolution | `model` |
| Applications | known `capability.mcp_server` claim → separate derived subject, candidate | `mcp_server` |
| Papers | scholarly record → no builder kind; `upstream_refs` give informational kind context | — |
| Cloud agents | no record schema published → quarantined / blocked on producer | prospective only |

Real inputs observed with `scripts/check_directory_links.py` at the pinned commits:

- The application record `immaculate-sdk-agent-builder` has no builder kind itself. It yields an
  `mcp_server` candidate that still needs `transport`, and its `gatahub-search` integration is ambiguous.
  `billing_class` stays `unknown` because the record makes no pricing claim. One `unsupported` claim
  is not carried forward, because the applications spelling `unsupported` and the pipeline field state
  `unsupported` mean different things.
- The four paper proposals have no builder kind. Their research references give context kinds
  `training_dataset`, `evaluation_suite` and `fine_tuned_model`.
- The datasets repository has no real records yet. Only its synthetic example was exercised.

## Relation to the pipeline record draft

Each kind link also names a pipeline `entity_kind` from the open cross-domain envelope draft
([PR #114](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/114) at
`0f8558a1e85a4ce875540b23c0bd31086ef22631`) and the existing v0.1 catalog record. This crosswalk
does not depend on that PR being merged and does not add fields to it. The value-status, relation
and evidence-grade rules target the same field-state, relation and evidence-class vocabularies.

## Decisions still required

Applying any of the following requires an accepted decision. Contract-level changes need research #40
governance with affected-owner review.

1. A shared modality vocabulary. The open choices are `Speech & Audio`→`audio`, `Tabular` and
   `Graph & Structured`→`structured`, and whether v1 gains values for code, time series, geospatial,
   robotics and scientific data.
2. Builder roles for the ambiguous dataset categories, and the source of v1 `data_source_refs`,
   `data_classification`, `metric_names` and `mode` for dataset and benchmark records.
3. Whether finished applications get a builder kind in a v1 successor. This draft keeps them pipeline-only.
4. Application value-status and relation semantics: `not_disclosed`, `disputed` and `unsupported`, plus
   `sold_by`, `fork_of`, `subset_of`, `translated_from` and `evaluates_with`.
5. Application price → `billing_class` and Pricebook mapping (research #39).
6. A producer schema for agent platforms in the cloud-agents repository.

Run with `python -m unittest tests.test_directory_adapter -v`. For real inputs, set
`PYA_DIRECTORY_CHECKOUTS=research=<path>,datasets=<path>,applications=<path>,papers=<path>`. Every
checkout must already contain its pinned commit.
