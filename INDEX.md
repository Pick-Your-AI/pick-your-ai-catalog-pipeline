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
| [Consumer compatibility](docs/support-policy.md), [matrix schema](schemas/consumer-compatibility.schema.json) | Synthetic CP-12.04 draft: per-client compatibility outcomes; all-client support is always denied. |
| [Access model](docs/security/access-model.md), [service role schema](schemas/service-role.schema.json) | Draft service roles, grants and redaction; deny by default. |
| [Artifact delivery](docs/artifact-delivery.md), [delivery index schema](schemas/delivery-index.schema.json) | Exact-version index, hash and range checks; no pointer or mirror. |
| [Environment contract](docs/environment-contract.md) | Draft synthetic environment configuration checks; production is refused while D-010 and D-015 are open. |
| [Quarantine](docs/runbooks/quarantine.md), [disposition schema](schemas/disposition.schema.json), [audit chain](docs/audit-chain.md) | Refusal/re-entry states and artifact-identity receipts. |
| [Architecture](docs/ARCHITECTURE.md), [research handoffs](docs/RESEARCH_HANDOFFS.md) | Authority boundaries, claims, rights and consumer acceptance. |
| [Deployment decision packet](docs/deployment-decision-packet.md) | CP-01.04 workload, trust boundaries, options and prerequisites; D-010 and D-015 stay awaiting decision. |
| [Backlog](planning/project-backlog.json), [decisions](planning/decision-register.json), [coverage](planning/coverage-matrix.json), [release baseline](planning/release-manifest.json) | Stable local scope and decisions. Live issue state and ownership require GitHub readback. |
| [Examples](examples/), [tests](tests/), [tools](scripts/), [offline modules](src/) | Synthetic fixtures and implementation checks, not accepted source-use or production receipts. |
| [CES qualification](docs/pilots/ces-2027-source-qualification.md) | Dated source-specific no-fit evidence; not a feed approval. |
| [Glossary](GLOSSARY.md), [roadmap](ROADMAP.md), [agent entry point](llms.txt) | Local vocabulary reading guide, milestone rollup and agent-readable navigation. |

The [agent-extracted report](https://github.com/Pick-Your-AI/Knowledge-Base/issues/5#issuecomment-7499794377) is a discovery aid. The record-kind and evidence-axis entries checked here match the cited draft schemas. The v0.1 record examples use `urn:pya:synthetic:*` identifiers. The evidence-assessment schema uses `synthetic:*` identifiers. The [glossary](GLOSSARY.md) records proposed `term.*` bindings.

Use the [model fixture](examples/synthetic-model.json#L12) for `spec.context_tokens`, the [hardware fixture](examples/synthetic-hardware.json#L12) and its [unit field](examples/synthetic-hardware.json#L33) for `spec.memory_gib` and `GiB`, and the [paper fixture](examples/synthetic-paper.json#L12) for `metadata.title`. The [hardware fixture's unknown claim](examples/synthetic-hardware.json#L37-L39) shows `evidence.independent_result`.

[PR #125](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/125) at `cfd8e46e57da3c4911669ca26ca80e8141c8d15f` supplies the existing shared-vocabulary proposal and draft hand-back, stacked on [#116](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/116). Its directory crosswalk paths are proposed branch content, not main-branch definitions. Follow that proposal for modality, dataset category and billing mappings; this foundation does not duplicate or accept those rules.

## Additional definition sources

These links and the fixture citations above were checked against main `c5e8d28` on 2026-12-12.

- The [CP-10.01 snapshot-build manifest schema](schemas/release-manifest.schema.json) defines the synthetic build identity, source-set digest, component revisions and output hashes used by the [snapshot builder](src/publication/build/). The [v0.1 release schema](schemas/v0.1/release-manifest.schema.json) defines release channels, approvals and publication eligibility.
- The [CP-02.02 research handoff schema](schemas/research-handoff.schema.json) defines the synthetic proposal, artifact bindings and decision references. The [offline mapping rehearsal](docs/RESEARCH_HANDOFFS.md#offline-mapping-rehearsal-proposal-cp-0202) describes how the [synthetic handoff fixture](examples/synthetic/handoff.json) binds exact artifact bytes.
- The [planning backlog schema](schemas/planning/project-backlog.schema.json) defines work-item levels, status and dependency enums. The [coverage matrix schema](schemas/planning/coverage-matrix.schema.json) defines coverage states.

## Definition sources added since #186

These entries were checked against main `c98d7ea` on 2026-12-16. Each schema is a synthetic or planning draft, not an accepted pipeline contract. The `tests/test_vocabulary_index.py` check keeps every local link and line citation in this file resolvable.

| Location | Definitions and authority |
| --- | --- |
| [Strict admission](docs/admission.md), [validation report schema](schemas/validation-report.schema.json) | CP-07.01 structural report: schema, semantic and evidence gate results, `structural_result` and finding codes. A pass never means rights clearance, accuracy, review or publication. |
| [Coverage report](docs/coverage-report.md), [coverage ledger schema](schemas/coverage-ledger.schema.json) | CP-07.04 inventory accounting: record kinds, pipeline stages (`candidate` through `published`), exclusion, rights, evidence class, review, freshness and consumer states. Separate from the planning coverage matrix. |
| [Entity lifecycle](docs/entity-lifecycle.md), [entity event schema](schemas/entity-event.schema.json) | CP-05.04 entity kinds, relationship types, lifecycle states and reason codes, with code in `src/identity/lifecycle/`. |
| [Entity resolution](docs/identity-resolution.md), [resolution decision schema](schemas/resolution-decision.schema.json) | CP-05.02 append-only `merge`, `split` and `undo` decisions. A synthetic decision is not an independent review. |
| [Comparison qualification](docs/comparison-qualification.md), [comparison eligibility schema](schemas/comparison-eligibility.schema.json) | CP-09.04 comparison verdicts, relations, ranking scope, metric direction and display use for two synthetic measurements. Not a benchmark result or public ranking. |
| [Release promotion](docs/releases.md) | CP-10.02 order of promotion steps for a synthetic release. Not a publisher or signer. |
| [Evidence link inventory](docs/reconciliation/evidence-link-inventory.md) | CP-11.03 proposed evidence-link and reachability vocabulary at the draft schema boundary. |
| [Link response classification](docs/reconciliation/link-response-classification.md) | CP191-B offline result classes, reasons and retry bounds for synthetic evidence-link responses, with code in `src/reconciliation/link_response.py`. |
| [Source outage runbook](docs/runbooks/source-outage.md) | Synthetic scan assessment and source-health terms for CP-11.03. |
| [Threat model](docs/security/threat-model.md), [privacy boundaries](docs/security/privacy.md), [incident runbook](docs/runbooks/security-incident.md) | CP-13.02 untrusted-source boundary and CP-13.04 privacy, abuse and disclosure terms. Drafts, not security acceptance. |
| [Performance envelope](docs/performance-envelope.md), [capacity runbook](docs/runbooks/capacity.md) | CP-15.03 declared structural limits and how to recheck them. |
| [Contract conformance](docs/testing/contract-conformance.md), [normalization binding](docs/testing/normalization-binding.md) | CP-15.01 and CP-15.02 offline checks against the draft contracts and field bindings. |
| [Decision register schema](schemas/planning/decision-register.schema.json), [release plan schema](schemas/planning/release-manifest.schema.json) | Decision statuses, release gates (`Bootstrap` through `Expansion`) and phase states used by the planning sources. |
| [Charter](docs/charter.md), [governance](docs/GOVERNANCE.md), [agent data boundary](docs/agent-data.md) | Mission, policy inheritance and what agents may read. |
| [Dependencies](docs/DEPENDENCIES.md), [delivery plan](docs/DELIVERY_PLAN.md), [operations plan](docs/OPERATIONS.md) | Generated hierarchy and handoff views and the planned operating model. No service is deployed. |
| [Research packet intake](docs/intake.md), [manual-submission schema](schemas/manual-submission.schema.json), [intake implementation](src/intake/research_packet/) | CP-04.03 synthetic packet shape and receipt states (`queued_for_review`, `duplicate`, `rejected`); valid intake records a metadata-only receipt, not rights clearance or review completion. |
| [Conflict and anomaly detection](docs/anomalies.md), [conflict schema](schemas/conflict.schema.json), [anomaly implementation](src/validation/anomalies/) | CP-07.03 synthetic unadjudicated conflicts retain candidates; scope differences are variations, while defined change rules produce review flags. Thresholds are caller supplied and have no approved defaults. |
