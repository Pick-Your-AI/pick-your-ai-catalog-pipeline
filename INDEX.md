# Catalog Pipeline index

Repository-local entry point for [#120](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/120). Checked against main `103b632` on 2026-12-08. This index points to definitions; it does not establish a live catalog or change a contract.

| Location | Definitions and authority |
| --- | --- |
| [Record schema](schemas/v0.1/catalog-record.schema.json) | Draft entity kinds, claim values, evidence, source references, lifecycle and relationships. |
| [Source-use schema](schemas/v0.1/source-use-decision.schema.json) | Material/field scope and distinct retrieval, retention, display, redistribution, commercial-use and derivation decisions. |
| [Release schema](schemas/v0.1/release-manifest.schema.json) | Artifact digests, channel, approvals and publication eligibility. |
| [Schema inventory](schemas/README.md) | Draft contract boundaries and validation entry points. |
| [Evidence receipts](docs/evidence-storage.md), [receipt schema](schemas/evidence-receipt.schema.json) | Synthetic artifact verification, retention deadlines and public projection. |
| [Evidence assessment](schemas/evidence-assessment.schema.json), [evidence grades](docs/evidence-grades.md) | Separate evidence class, confidence, review state and reproduction. |
| [Provenance ledger](docs/provenance-ledger.md), [claim](schemas/claim.schema.json) and [observation](schemas/observation.schema.json) schemas | Synthetic draft: field claims traced to observations, digests and transformations. |
| [Freshness](docs/freshness.md), [policy schema](schemas/freshness-policy.schema.json) | Pinned versus current claims, timestamp roles, source-specific intervals and rights holds. |
| [Changes](docs/source-change-classification.md), [change schema](schemas/change-set.schema.json) | Source/normalizer changes, exact prices and review routes. |
| [Delivery](docs/change-delivery.md), [feed schema](schemas/catalog-change-feed.schema.json) | Release, correction and mandatory withdrawal events. |
| [Consumer compatibility](docs/support-policy.md), [matrix schema](schemas/v0.1/consumer-compatibility.schema.json) | Synthetic CP-12.04 draft: per-client compatibility outcomes; all-client support is always denied. |
| [Environment contract](docs/environment-contract.md) | Draft synthetic environment configuration checks; production is refused while D-010 and D-015 are open. |
| [Quarantine](docs/runbooks/quarantine.md), [disposition schema](schemas/disposition.schema.json), [audit chain](docs/audit-chain.md) | Refusal/re-entry states and artifact-identity receipts. |
| [Architecture](docs/ARCHITECTURE.md), [research handoffs](docs/RESEARCH_HANDOFFS.md) | Authority boundaries, claims, rights and consumer acceptance. |
| [Deployment decision packet](docs/deployment-decision-packet.md) | CP-01.04 workload, trust boundaries, options and prerequisites; D-010 and D-015 stay awaiting decision. |
| [Backlog](planning/project-backlog.json), [decisions](planning/decision-register.json), [coverage](planning/coverage-matrix.json), [release baseline](planning/release-manifest.json) | Stable local scope and decisions. Live issue state and ownership require GitHub readback. |
| [Examples](examples/), [tests](tests/), [tools](scripts/), [offline modules](src/) | Synthetic fixtures and implementation checks, not accepted source-use or production receipts. |
| [CES qualification](docs/pilots/ces-2027-source-qualification.md) | Dated source-specific no-fit evidence; not a feed approval. |
| [Glossary](GLOSSARY.md), [roadmap](ROADMAP.md), [agent entry point](llms.txt) | Local vocabulary reading guide, milestone rollup and agent-readable navigation. |

The [agent-extracted report](https://github.com/Pick-Your-AI/Knowledge-Base/issues/5#issuecomment-7499794377) is a discovery aid. The record-kind and evidence-axis entries checked here match the cited draft schemas. Its summary of synthetic identifiers is too broad: the record schema uses `urn:pya:synthetic:*` examples, while the evidence-assessment schema uses `synthetic:*`. Keep namespace checks specific to each schema.

[PR #125](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/125) at `cfd8e46e57da3c4911669ca26ca80e8141c8d15f` supplies the existing shared-vocabulary proposal and draft hand-back, stacked on [#116](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/116). Its directory crosswalk paths are proposed branch content, not main-branch definitions. Follow that proposal for modality, dataset category and billing mappings; this foundation does not duplicate or accept those rules.
