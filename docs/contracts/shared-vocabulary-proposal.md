# Shared vocabulary proposal for the directory crosswalk (internal-discussion #53)

**Status: PROPOSED, not accepted.** This document is the decision proposal for the
first done criterion of
[Pick-Your-AI/internal-discussion#53](https://github.com/Pick-Your-AI/internal-discussion/issues/53)
("Shared vocabulary agreed"). It proposes accepting the `proposed` vocabulary rules in
the directory crosswalk and assigns each crosswalk term a `term.*` ID attached to the
org-wide upper ontology. It changes no rule, no adapter behaviour and no contract.

Refs: [catalog-pipeline #116](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/116)
(the crosswalk this builds on),
[docs/contracts/directory-crosswalk.md](directory-crosswalk.md),
[Knowledge-Base #5](https://github.com/Pick-Your-AI/Knowledge-Base/issues/5) (org-wide
vocabulary run, merged upper ontology proposal),
[Knowledge-Base #9](https://github.com/Pick-Your-AI/Knowledge-Base/issues/9) (frozen
dictionary epic),
[Knowledge-Base #12](https://github.com/Pick-Your-AI/Knowledge-Base/pull/12) (dictionary
gate, hand-back template),
[research #544](https://github.com/Pick-Your-AI/pick-your-ai-research/pull/544) (concept
glossary v0.1 draft),
[data-quality #7](https://github.com/Pick-Your-AI/pick-your-ai-data-quality/issues/7)
(glossary checks). Catalog-pipeline vocabulary issues:
[#120](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/120) (index),
[#121](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/121) (glossary),
[#122](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/122) (CODEOWNERS),
[#123](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/123) (dictionary),
[#124](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/124) (llms.txt).

## 1. Boundaries: what this proposal does and does not decide

- It proposes accepting the 13 `proposed` rules in
  [`src/directory/crosswalk.json`](../../src/directory/crosswalk.json) as the pipeline-side
  shared vocabulary. Until the receiving maintainer accepts them, the adapter keeps
  reporting them as `proposed` with `applied: null`, exactly as #116 specifies.
- It does **not** change contract v1. Adding a value to a v1 enum (for example a new
  modality) is a contract change and goes through research #40 governance, per #53.
  Unmapped source terms are therefore referred, not redefined here (section 4).
- It does **not** define Pricebook semantics. Recurring and one-time prices have no v1
  `billing_class` value; that mapping belongs to research #39.
- It does **not** accept the provisional cloud-agents producer shape. That acceptance
  belongs to the cloud-agents owners and this receiving repository, and the default stays
  quarantine (see #116, decision 6).
- It does **not** project directory records into v1 `catalog-item`s. Links stay candidate
  links, and `publication_eligible` stays `false`.

Acceptance is a maintainer decision, not a merge: oxfern (receiving maintainer, named in
#53) and CompleteDotTech (crosswalk author) accept by review. When they do, a follow-up
commit promotes the accepted rules from `proposed` to `exact` in `crosswalk.json`, and
the hand-back file in section 7 goes to Knowledge-Base with a `freeze_request`.

## 2. Frozen ground (verified, not proposed)

These facts were verified against the pinned upstream commits named in the crosswalk;
they are the ground this proposal stands on, not part of the decision.

| Fact | Evidence |
| --- | --- |
| The canonical builder vocabulary is **29 kinds**, frozen in contract v1. | `pick-your-ai-research` `contracts/v1/schemas/component-registry.json` at `01608126652bd67bafd61763039a2e2d9ffaf8e1`, `schema_version: 1.0.0`, "Canonical component-kind registry. All agent implementations MUST use these identifiers." The crosswalk pins the same commit and sha256 in `builder_registry`. |
| The 29 kinds are `workload, deployment_mode, model_provider, model, context_policy, hosting_platform, accelerator, compute_profile, inference_engine, storage, data_source, knowledge_base, embedding_model, vector_database, rag_pipeline, agent_framework, tool, mcp_server, memory_store, integration, training_framework, training_compute, training_dataset, fine_tuned_model, guardrail, evaluation_suite, deployment_target, monitoring_stack, cost_policy`. | Same registry file. `docs/ARCHITECTURE.md:95` in this repo: "The frozen builder contract is a consumer projection with 29 existing kinds." |
| The crosswalk links directory records to **13 of the 29 kinds**; the other 16 have no directory source. | `kind_links` (27 links) use `agent_framework, data_source, deployment_target, evaluation_suite, hosting_platform, integration, knowledge_base, mcp_server, memory_store, model, monitoring_stack, tool, training_dataset`. Never linked: `accelerator, compute_profile, context_policy, cost_policy, deployment_mode, embedding_model, fine_tuned_model, guardrail, inference_engine, model_provider, rag_pipeline, storage, training_compute, training_framework, vector_database, workload`. That is expected: directory records describe datasets, applications, papers and agent platforms, not hardware, compute or training runs. |
| v1 modalities are exactly five lowercase values: `text, image, audio, video, structured`. | `contracts/v1/schemas/catalog-item.schema.json` at the same pinned commit: the enum appears in `spec_data_source.modalities`, `spec_workload.modalities`, `spec_model.modalities_in/out`, `spec_knowledge_base.supported_modalities` and `spec_embedding_model.supported_modalities`. |
| Dataset modalities are **free-form strings** in the dataset schema, not an enum. Title Case is a data convention, not a schema rule. | `pick-your-ai-datasets` `schemas/dataset-record.schema.json` at `7b4622c874113367c0c4f4acbdd557ed44414c50`: `modalities` is an array of strings with `minLength: 1`. The 12 working terms (`Text, Code, Image, Video, Speech & Audio, Multimodal, Time Series, Tabular, Geospatial, Robotics, Scientific, Graph & Structured`) are the crosswalk's `modality` vocabulary, not a schema enum. |
| Wire values are lower_snake; Title Case is for display labels only. | Merged upper ontology proposal (Knowledge-Base #5, "Units and enumerations to standardise"): "Wire values are lower_snake. Title Case is for display labels only." This resolves the #53 example directly: dataset `Text` maps to v1 `text`, and the spelling difference is a casing convention, not a second vocabulary. |
| Application pricing has four amount states and seven billing periods. | `pick-your-ai-applications` `schemas/pricing.schema.json` at `96b3c6d8e504008eec63118183d0c169bba35171`: `amount_status` in `known, unknown, contact_sales, custom`; `billing_period` in `one_time, day, week, month, year, usage, null`. |
| Application claim `value_status` has six values; `evidence_grade` has four; relations have nine. | `pick-your-ai-applications` `schemas/application.schema.json` at the same commit: `value_status` in `known, unknown, not_disclosed, not_applicable, disputed, unsupported`; `evidence_grade` in `primary_documentation, vendor_claim, independent_measurement, estimate`; `relation` in `renamed_from, replaces, replaced_by, fork_of, member_of, sold_by, integrates_with, uses_model, discontinued_successor`. |
| The pipeline's 27 `entity_kind` values are a **different list** from the 29 builder kinds. | `schemas/v0.1/catalog-record.schema.json:24` (27 values, verified). The Knowledge-Base #5 report for this repo and the upper ontology proposal both record this; it is not a conflict, it is two vocabularies with a crosswalk between them. |
| The frozen-dictionary gate is merged. | Knowledge-Base #12 (merged 2026-12-08): `dictionary/upper.json` (16 upper classes), `dictionary/terms.json`, `vocab/_template.yaml`, `scripts/check_dictionary.py`, `dictionary-gate` and `handback` workflows are on Knowledge-Base `main`. A `frozen` concept cannot be changed or removed, only deprecated with `deprecated_by`. |

## 3. Recommended: accept the 13 proposed rules

Each rule below is in `crosswalk.json` with `match: "proposed"`. The recommendation is
to accept it as written. Rationale is grounded in the pinned upstream values in section 2.

### 3.1 Modality (3 rules)

| Source term | Proposed target | Rationale |
| --- | --- | --- |
| `Speech & Audio` | `audio` | v1 has `audio` and no `speech` value. Speech is audio content; `audio` is the covering v1 value. A finer `speech` value would be a v1 addition through #40, not a pipeline-side invention. |
| `Tabular` | `structured` | Tabular data is structured data; v1 `structured` is the covering value. |
| `Graph & Structured` | `structured` | Same covering value; the graph shape is a refinement v1 does not distinguish. |

### 3.2 Billing class (4 rules)

| Source term | Proposed target | Rationale |
| --- | --- | --- |
| `contact_sales` | `unknown` | No price is claimed, so no billing class can be derived. Pricing never defaults to `free`. |
| `custom` | `unknown` | Same: a custom arrangement states no classifiable price. |
| `known:usage` | `metered` | A known price with a usage meter (`billing_period: usage`) is metered billing. |
| `known:zero` | `free` | A known price of zero is free. This is the only rule that yields `free`, and only on an explicit zero amount, never by default. |

### 3.3 Value status (1 rule)

| Source term | Proposed target | Rationale |
| --- | --- | --- |
| `not_disclosed` | `unknown` | A value that exists but was not disclosed is unknown to the catalog. It is not `unsupported` (a different meaning, kept as `conflict`) and not `not_applicable`. |

### 3.4 Relation (5 rules)

The proposed targets below are **pipeline relation values** -- the crosswalk's
`relation` target is "pipeline relation (PR #114 draft and v0.1)"
(`src/directory/crosswalk.json`), matching the `relationships[].relation` enum
in `schemas/v0.1/catalog-record.schema.json`. They are not contract v1 relation
values; contract v1 defines no such relation enum here, and accepting these
rules changes no v1 contract (section 1).

| Source term | Proposed target | Rationale |
| --- | --- | --- |
| `subset_of` | `member_of` | A subset relation is membership in the pipeline relation vocabulary. |
| `translated_from` | `derived_from` | A translation is derived from its source. |
| `evaluates_with` | `evaluated_on` | Evaluating with a benchmark is evaluating on it, in the pipeline relation spelling. |
| `sold_by` | `offered_by` | A seller offers the item; the pipeline relation is `offered_by`. |
| `fork_of` | `derived_from` | A fork is derived from its upstream. |

## 4. Explicitly not decided here (referred, not redefined)

| Crosswalk entry | Match | Referral |
| --- | --- | --- |
| Modality `Code, Time Series, Geospatial, Robotics, Scientific` (5) | `unmapped` | **Research #40.** These need new v1 modality values, which is a contract change. The pipeline must not invent them. Until #40 decides, they stay unmapped and unapplied. |
| Billing `known:recurring`, `known:one_time` (2) | `unmapped` | **Research #39 (Pricebook).** Recurring and one-time prices have no v1 `billing_class` value. |
| Value status `disputed` (1) | `unmapped` | **Research #40 / glossary.** A disputed value is neither known nor unknown; it needs a shared status-scheme decision (upper ontology open decision 5: one `upper.Status` with a closed scheme per axis). |
| Relations `mirrors, renamed_from, integrates_with, uses_model, discontinued_successor` (5) | `unmapped` | **Owning producers / #40.** No pipeline relation value carries these meanings; do not force a match. `renamed_from` is an identity event, `integrates_with` and `uses_model` are capability facts, `mirrors` and `discontinued_successor` need a meaning decision first. |
| Value status `unsupported` (1) | `conflict` | **Stays conflict.** The applications spelling `unsupported` and the pipeline field state `unsupported` mean different things (see #116). Never map across a conflict. |
| Modality `Multimodal` (1) | `aggregate` | **Stays aggregate.** It is a marker for a list of component modalities, not one modality. The adapter lists the components separately. |

Also still open from #116, and unchanged by this proposal: builder roles for the
ambiguous dataset categories (needs `data_source_refs`, `data_classification`,
`metric_names` and `mode` from an accepted producer); whether finished applications get
a builder kind in a v1 successor (this draft keeps them pipeline-only); and the
cloud-agents `managed_runtime` / `hosted_tool` kind decisions (T2/T4/T6 owners).

## 5. Upper-ontology attachment

Every crosswalk vocabulary attaches to one of the 16 upper classes from the merged upper
ontology proposal (Knowledge-Base #5, seeded in Knowledge-Base #12 `dictionary/upper.json`).
Term IDs reuse the merged proposal's merge-candidate IDs where one exists, and the v0.1
glossary's IDs where one exists; three IDs are new proposals from this repo
(`term.data.modality`, `term.dataset.category`, `term.pipeline.entity_kind`).

| Term ID | Upper class | What it is here | Reuse / status |
| --- | --- | --- | --- |
| `term.component.kind` | `upper.Classification` | One of the 29 frozen builder kinds. | Merge candidate (KB #5). |
| `term.pipeline.entity_kind` | `upper.Classification` | One of the pipeline's 27 `entity_kind` values. Distinct from `term.component.kind`. | **New.** Proposed here; the ambiguous-labels table in KB #5 already proposes `term.pipeline.entity_kind` for this split. |
| `term.data.modality` | `upper.Classification` | A modality label: one dataset source term, or one v1 modality value. | **New.** Proposed here. KB #5 lists "Modality" under `upper.Classification` with no term ID. |
| `term.dataset.category` | `upper.Classification` | A dataset category label (`Training Corpus`, `Evaluation Benchmark`, ...). | Proposed in the KB #5 ambiguous-labels table (`kind / type / category` row). |
| `term.price.billing_class` | `upper.Offering` | A v1 billing class (`free`, `metered`, `unknown`, ...). | Merge candidate (KB #5). |
| `term.price.meter` | `upper.Measurement` | What a price is charged per (the pricing meter), distinct from a measurement unit. | Merge candidate (KB #5). The crosswalk's price claims put the meter in `unit`; the upper proposal says to add a `meter` field instead. |
| `term.evidence.class` | `upper.Evidence` | Evidence type, not a rank: Primary documentation, Vendor claim, Independent measurement, Estimate. | Merge candidate (KB #5). |
| `term.evidence.confidence` | `upper.Status` | Ordinal confidence (`Unverified, Low, Medium, High`), a separate axis from evidence class. Never merged with it. | Merge candidate (KB #5). |
| `term.evidence.claim` | `upper.Claim` | One scoped assertion (subject, field path, value or explicit unknown, unit, scope, evidence). | Merge candidate (KB #5). |
| `term.status.unknown` | `upper.Status` | Value not established. Never zero, false or pass. | Merge candidate (KB #5). |
| `term.evidence.verification_status` | `upper.Status` | Verification state of a claim or record. | Merge candidate (KB #5). |
| `term.evidence.review_state` | `upper.Status` | Review state (`unknown, source_checked, reviewed, independently_reproduced`). | Merge candidate (KB #5). |
| `term.evidence.receipt` | `upper.Evidence` | A dated receipt for a review, capture or approval. | Merge candidate (KB #5). |
| `term.evidence.source` | `upper.Evidence` | A cited locator / registered source / adapter. Sense varies per repo; this ID is the cited-locator sense. | Merge candidate (KB #5). |
| `term.rights.decision` | `upper.Rule` | A rights decision (`permit, deny, conditional, unknown, revoked` in the pipeline; `allowed, denied, unknown, unclear` in applications — the shared scheme is still open, see section 4). | Merge candidate (KB #5). |
| `term.benchmark.suite` | `upper.Artifact` | A benchmark definition (suite = dataset + scoring protocol). | Merge candidate (KB #5). |
| `term.dataset.dataset` | `upper.Artifact` | A dataset (dataset, version, split chain). | Merge candidate (KB #5). |

Notes on splits the proposal keeps: `source`, `evidence`, `model`, `context`, `memory`,
`price/cost`, `status/state`, `kind/type/category` and `claim` each carry several meanings
across the org (KB #5 ambiguous-labels table; the catalog-pipeline report lists 27 such
labels for this repo). This proposal does not merge them by label. Each row above names
one meaning; the other meanings keep their own IDs.

## 6. Corrections to the agent-extracted catalog-pipeline report

The vocabulary report for this repo (Knowledge-Base #5, comment 7499794377) is
agent-extracted and explicitly unverified. Checking it against this repo, as
catalog-pipeline #120/#121 ask:

- **Confirmed: `entity_kind` has 27 values** (`schemas/v0.1/catalog-record.schema.json:24`,
  verified by count). The report's number is right.
- **Confirmed: `entity_kind` is not the 29 builder kinds.** The report states this
  correctly, and section 2 above verifies it against the pinned registry.
- **Confirmed: no `term.*` IDs exist in this repo** (on main or on this branch). The
  report's gap note stands; section 5 is the first term-ID assignment for this repo.
- **Gap, not an error: the report predates #116.** It was extracted from main, reads no
  Python source, and does not cover `src/directory/crosswalk.json`,
  `src/directory/__init__.py`, `schemas/directory-crosswalk.schema.json` or this proposal.
  The hand-back draft's `index:` (section 7) fills that gap.
- **Confirmed: claim paths are free-form and units are free text.** The report's gaps
  stand: claim `path` values such as `spec.memory_gib` have no glossary link, and price
  `unit` is free text. Binding claim paths to `term.*` IDs is data-quality #7 stage 3
  work, not this proposal.
- **Not relied on:** the report's term meanings were not taken as verified facts. Every
  rule rationale in section 3 is grounded in the pinned upstream schemas in section 2,
  and the test in section 8 pins the crosswalk's own rule table, not the report.

The Pullfrog assessment on Knowledge-Base #5 (comment 7499822212) recommends the
separate-vocabulary option for now: keep the glossary's stable `term.*` concepts and
represent the upper layer as a small, evidence-linked crosswalk rather than merging terms
by label, and keep contract changes on the research #40 path. This proposal follows that
recommendation.

## 7. Hand-back draft

[`vocab-handback-draft.yaml`](vocab-handback-draft.yaml) is the draft of
`Knowledge-Base/vocab/pick-your-ai-catalog-pipeline.yaml`, filled from the
[Knowledge-Base #12 template](https://github.com/Pick-Your-AI/Knowledge-Base/blob/main/vocab/_template.yaml).
It is kept here as a **draft** so the vocabulary can be reviewed in this repo first; it is
not the hand-back itself. The hand-back is a PR to Knowledge-Base, opened only after the
vocabulary in sections 3-5 is accepted, with `handback: ready` and `Closes` lines for
catalog-pipeline #120-#124.

Its `freeze_request` is deliberately empty: nothing is frozen while the terms are
proposed. Freezing is requested only after acceptance, when the terms are published IDs
whose meaning never changes (enforced by the `dictionary-gate` check; later changes only
through deprecation with `deprecated_by`). Its `codeowners` names
`@Pick-Your-AI/lead-maintainers-catalog-pipeline`, the lead team named in #120-#124;
note that this repo's `.github/CODEOWNERS` on main currently names only `@CompleteDotTech`
and records that a repository-specific maintainer team "remains a CP-01.02 governance
decision", and that #53 names oxfern as lead maintainer while the vocab issues name the
team. Person-vs-team ownership is an open governance question for #122, not decided here.
Its `llms` section records the honest state: this repo publishes no site or API, has no
`llms.txt`, has no agent skills reading untrusted text, and has not adopted the
data-quality #9 inoculation block; the synthetic fixtures are listed as injection
candidates because the adapter reads outside records.

## 8. Verification

Run with `python -m unittest tests.test_shared_vocabulary_proposal -v`. The test pins:

- every `proposed` rule in `crosswalk.json` is recommended in section 3 (no silent drift);
- every `unmapped` and `conflict` rule is referred in section 4;
- the adapter still reports every non-exact rule as unapplied (`applied: null`) — this
  proposal changes no behaviour;
- the 29-kind registry is complete and every kind used by `kind_links` is one of the 29;
- the hand-back draft parses (skipped if PyYAML is unavailable), has the five issue
  links, lists only index paths that exist in this repo, uses well-formed `term.*` IDs
  attached to one of the 16 upper classes, and has an empty `freeze_request` with the
  reason recorded in `notes`.

Full suite: `python -m unittest discover -s tests`.
