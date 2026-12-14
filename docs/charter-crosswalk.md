# CP-01.01 charter crosswalk and denominator replay

Partial charter crosswalk for [catalog pipeline #3](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/3). The crosswalk reads the exact catalog tree `c5e8d28a5081c25f3862945bf87a6e1a466e5f0c` (`ea872243726b3be637fb51fdde2701e638ed1d55`). The fixture labels and counts are synthetic. [Work package][work] · [Pinned charter][charter] · [Coverage matrix][coverage]

The latest same-scope writer change found in cached history is Timothy's `1f881c8763df933a4072729bd08fb924b93622dd`, merged through [PR #90](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/90) at `cc93475471169f85f6838b6c90b9391b9ea91d1b`. The pinned base already includes its research #47 wording. The crosswalk supplements that work. [Writer commit][writer] · [Merge commit][merge]

## Responsibility and handoff

| Existing work | Canonical owner boundary and pipeline responsibility |
| --- | --- |
| G04 and reference breadth | Research #509 owns the broader gap audit. The pipeline maintains shared source governance, acquisition, identity, normalized claims, provenance, validation, review workflow, immutable releases, freshness, corrections and delivery. Domain owners supply accepted findings and mappings. [Research #509][research-509] · [Charter scope][charter-scope] · [Responsibility matrix][governance] |
| Accepted research at the dated handoff | T0–T6 and research [#39][research-39], [#40][research-40], [#41][research-41], [#42][research-42] and [#60][research-60] provide reviewed inputs. Preserve exact prices, meters, currencies, regions and unknowns, the frozen v1 contracts and successor process, evidence grade and provenance, the exact saved-build artifact tuple, and source decisions by material and use. The pipeline records exact upstream revisions and applies reviewed projections. [Accepted upstream foundations][research-foundations] |
| Open empirical work at the dated handoff | Research #61 owns pinned runtime/GPU-sizing measurements and #62 owns benchmark comparability and harness qualification. Pipeline parsers and manifests carry qualified observations, conditions and gaps. Benchmark methodology, measurement campaigns and empirical acceptance belong to research. [Research #61][research-61] · [Research #62][research-62] · [Dated handoff][research-foundations] |
| Product validation | Research #47 owns the adopted **NARROW** comparison of one coherent, nonsensitive, single-user text-inference workload, a dense single-device local alternative and a separately identified API alternative. It uses the best applicable substitute and a README/manifest baseline. Research and its existing participants own coordination, demand and empirical gates. The reference catalog can represent many domains under G04. The scope statement here comes from the pinned pipeline charter and its link to the reviewed synthesis. [Research #47][research-47] · [Pinned reviewed synthesis][narrow] · [Pinned product boundary][product-boundary] |
| Contract and identity | Catalog #8 (CP-02.01) owns the separately versioned cross-domain envelope. Frozen builder v1 has 29 component kinds and accepts only reviewed projections through research #40. Catalog #23 (CP-05.01) owns canonical keys, regional offering routes, alias handling and exact revisions. The fixture exercises declared bindings to these existing boundaries. [Catalog #8][catalog-8] · [Envelope work package][envelope] · [Catalog #23][catalog-23] · [Identity work package][identity] |
| Source eligibility | The source-rights decision maker retains D-003, the existing GPUs.io retrieval/display/export exclusion and every source's exact material, field, product and operation rules. Retrieval, retention, display, redistribution, commercial use and derivation each require their own decision. Withhold unclear, denied, conditional-without-evidence or revoked uses, including mixed-source fields with a restricted contributor. [Decision register][decisions] · [Publication eligibility handoff][rights] |
| Website and the shared planner service | The website owns public browse/search, accessibility, editorial presentation and verification of exact eligible deliveries. Its existing work is [#15][website-15], [#16][website-16], [#17][website-17] and [#18][website-18]. Android #35 places the shared planner API in the website's `services/planner-api`, with the existing build, evaluation, authentication and cost-estimation authority. The pipeline supplies immutable qualified inputs and exact version/hash/rights information. [Receiving handoff][consumer-baselines] · [Android #35][android-35] |
| Mobile, domain editorial work and funding | Apple and Android own their clients, receiving tests and exact adoption receipts. Scholarly, application, dataset and learning editorial work belongs to the respective domain owners. The leaderboard owns contributor recognition and sustainability owns funding/nonprofit research. Pipeline work connects acceptable artifacts through these handoffs. [Charter exclusions][exclusions] · [Consumer responsibilities][consumers] · [Repository boundaries][boundaries] |

## Reference denominator

For any measured slice, record the scope and source snapshot, entity kind, version/route policy, modalities, geographic scope, time or effective interval and intended product/use. Bind candidates to exact revisions with retained lineage. Retain exclusions and withheld reasons at the stage where they apply. An unmeasured slice stays unknown. Breadth, depth, freshness, rights, independently measured evidence and consumer delivery are separate measures. [Coverage matrix][coverage] · [Record and claim scope][architecture] · [Coverage work package][coverage-work]

The table pairs the 14 existing coverage domains with the 27 current draft `entity_kind` values for this replay. These are local counting bindings. The schema and draft work package own their versioned meaning. [Coverage matrix][coverage] · [Draft entity-kind enum][kinds]

| Planning domain | Draft record kinds | Scope to retain |
| --- | --- | --- |
| `model` | `model_family`, `model_release`, `model_artifact` | Separate families, versions and checkpoints, with workload/modality evidence. |
| `offering` | `provider`, `provider_offering` | Exact publisher/operator/route, plan, region, dated price and retirement where relevant. |
| `hardware` | `hardware`, `device` | Exact SKU/version and conditions across accelerator and edge categories. |
| `runtime` | `runtime` | Exact engine, driver, OS, framework and deployment conditions. |
| `dataset` | `dataset`, `dataset_release` | Exact release and split/scoped metadata, with distinct access terms for raw records. |
| `benchmark` | `benchmark_suite`, `benchmark_run` | Suite/run identity, configuration, workload, uncertainty and comparability evidence. |
| `application` | `application`, `service` | Exact end-user product or service identity and reviewed integration scope. |
| `agent_tool` | `agent_framework`, `tool`, `mcp_server`, `integration`, `memory_store` | Exact versions, transport, side effects, authentication scope and observed interoperability. |
| `paper` | `paper`, `method` | Exact paper revision or method metadata, scoped links and correction/retraction. |
| `organization` | `organization` | Sourced organizational identities and roles, with minimized person metadata. |
| `use_case` | `use_case` | Stated industry, language and geographic scope, with evidence for any suitability claim. |
| `trust` | `trust_attribute` | Dated and scoped trust, security, privacy and governance observations. |
| `cost_energy` | `cost_observation`, `energy_observation` | Separate rates, estimates and measurements, with units, currency, region and lifecycle assumptions where relevant. |
| `learning` | `learning_resource` | Guide, glossary and educational metadata with editorial ownership and source obligations. |

Use the existing model breadth descriptions for language, vision, audio and multimodal coverage and retain retrieval, robotics, forecasting and scientific task-family tags as applicable. Keep a multi-valued tag on the same exact revision. An overlap can appear in each applicable slice and still count once in the aggregate. Preserve sourced regions at the offering/claim level, including exact route distinctions. Report unknown region with its reason and count regional availability only when evidence establishes that scope. The fixture uses two fictional regions and leaves absent region claims explicit. The actual list of included sources, modalities, regions and operational exclusions needs a bounded scope decision before live measurement. Withhold unapproved full text or raw datasets, unqualified claims and unsupported consumer projections under existing rules. [Coverage matrix][coverage] · [Identity work package][identity] · [Rights boundaries][rights]

| Replay stage | Auditable count |
| --- | --- |
| Candidate | **15** unique synthetic capture or lead IDs, including an alias capture and three withheld leads. A product-excluded lead records only its disposition. |
| Normalized | **11** distinct resolved `(record ID, revision)` pairs that pass the draft record schema. The alias maps to the same revision. Historical and current revisions, families, checkpoints and regional routes keep their own identities. |
| Reviewed | **10** normalized revisions with an explicit synthetic disposition. This includes a rejection and a historical reviewed revision later withdrawn. A pending dataset remains normalized. |
| Eligible | **5** exact revisions with synthetic review acceptance, nonwithdrawn lifecycle, supported preview projection and independently evaluated `display` and `redistribute` permissions for every claim material. |
| Published | **3** exact revisions read back from the verified local synthetic snapshot manifest. Two eligible revisions were outside the selected snapshot. The builder marks its manifest synthetic and unsigned, with `publication_eligible: false`. |

All transitions reconcile within seven observed fixture domains. The other seven have null stage counts, while measured fixture stages can have zero. Candidate counts use capture/lead IDs, later stages use exact record revisions, and any future entity-only total needs its own explicit unit and version policy. Report coverage only for explicitly bounded slices. [Coverage matrix][coverage] · [Coverage work package][coverage-work] · [Pinned offline rights gate][validator] · [Pinned synthetic snapshot builder][builder]

A local synthetic replay exercised alias lineage, regional offers, source-use restrictions, withdrawal and snapshot membership against the pinned source. It counted 15 candidate captures, 11 normalized revisions, 10 reviewed, 5 eligible and 3 in a synthetic snapshot. These fixture values are illustrative.

## Remaining decisions and receipts

CP-01.01 needs acceptance of the charter boundary and chosen denominator scope from an actual pipeline author/assignee and affected research/domain and consumer maintainers. Keep D-008 envelope review and #23 exact identity design in their existing lanes. A real D-009 pilot still needs the accepted source/material/use and bounded field scope. D-016 expansion remains a separate decision. An exact proposed artifact revision requires independent review. Any real handoff needs an exact producer/source and rights packet plus receiving-owner acceptance of the exact projection and use. Publication and production have their own release receipts. The replay supplies local fixture evidence for the #3 crosswalk and denominator only. [Work package][work] · [Decision register][decisions] · [Acceptance rules][acceptance] · [Handoff packet][handoff-packet]

[work]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/planning/issues/CP-01.01.md
[charter]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/charter.md
[charter-scope]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/charter.md#in-scope
[product-boundary]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/charter.md#product-validation-boundary
[exclusions]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/charter.md#exclusions
[coverage]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/planning/coverage-matrix.json
[coverage-work]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/planning/issues/CP-07.04.md
[architecture]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/ARCHITECTURE.md#L51-L53
[envelope]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/planning/issues/CP-02.01.md
[identity]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/planning/issues/CP-05.01.md
[kinds]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/schemas/v0.1/catalog-record.schema.json#L24-L53
[decisions]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/planning/decision-register.json
[governance]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/GOVERNANCE.md#responsibility
[acceptance]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/GOVERNANCE.md#acceptance-and-completion
[boundaries]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/README.md#boundaries
[research-foundations]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/RESEARCH_HANDOFFS.md#accepted-upstream-foundations
[rights]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/RESEARCH_HANDOFFS.md#publication-eligibility-boundary
[handoff-packet]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/RESEARCH_HANDOFFS.md#handoff-packet
[consumers]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/RESEARCH_HANDOFFS.md#consumer-responsibilities
[consumer-baselines]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/docs/RESEARCH_HANDOFFS.md#existing-receiving-contracts-and-service-placement
[validator]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/scripts/validate_examples.py#L159-L253
[builder]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/blob/c5e8d28a5081c25f3862945bf87a6e1a466e5f0c/src/publication/build/__init__.py#L238-L370
[writer]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/commit/1f881c8763df933a4072729bd08fb924b93622dd
[merge]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/commit/cc93475471169f85f6838b6c90b9391b9ea91d1b
[catalog-8]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/8
[catalog-23]: https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/23
[research-39]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/39
[research-40]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/40
[research-41]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/41
[research-42]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/42
[research-47]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/47
[research-60]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/60
[research-61]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/61
[research-62]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/62
[research-509]: https://github.com/Pick-Your-AI/pick-your-ai-research/issues/509
[narrow]: https://github.com/Pick-Your-AI/pick-your-ai-research/blob/5dd6e1c2174033a279325eb8fb445a0c4a694587/research/market/synthesis.md
[website-15]: https://github.com/Pick-Your-AI/pick-your-ai-website/issues/15
[website-16]: https://github.com/Pick-Your-AI/pick-your-ai-website/issues/16
[website-17]: https://github.com/Pick-Your-AI/pick-your-ai-website/issues/17
[website-18]: https://github.com/Pick-Your-AI/pick-your-ai-website/issues/18
[android-35]: https://github.com/Pick-Your-AI/pick-your-ai-android/issues/35
