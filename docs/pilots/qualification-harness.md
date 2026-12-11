# Bounded-pilot qualification checklist

**Status: offline and synthetic only. This checklist does not select a pilot.**

[CP-16.01](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/78) and [CP-16.02](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/79) need a pilot candidate to pass several gates before it can enter a bounded pilot. Decision D-009 (first eligible source and pilot) is **awaiting decision** in [`planning/decision-register.json`](../../planning/decision-register.json). The checklist in [`src/pilots/qualification.py`](../../src/pilots/qualification.py) reads that register and does not change it. It takes one candidate record and reports, gate by gate, what is still missing. It names the responsible role for each open gate. It does not name, rank or recommend a source.

## How to run

```bash
python -m src.pilots.qualification tests/pilots/synthetic-candidate.json
```

The command uses the repository decision register. It has no source-use, review or receiving check wired in, so those gates report `unknown`. The exit code is 0 only when every gate is met. While D-009 is awaiting decision, every candidate exits with code 1.

From code, call `qualify(candidate, decision_register=..., rights_check=..., review_check=..., consumer_check=...)`.

## Candidate record

| Key | Meaning |
| --- | --- |
| `candidate_id`, `revision` | Exact candidate identity. A synthetic candidate must use `urn:pya:synthetic:*`. A non-synthetic candidate must not. |
| `synthetic` | `true` or `false`. A synthetic candidate can reach only `synthetic_rehearsal_gates_met`. |
| `slot` | `model_offering` (CP-16.01) or `non_model` (CP-16.02). |
| `domain` | `model_provider` for the model slot; `hardware_runtime` or `agent_tool` for the non-model slot. |
| `product_id`, `as_of` | Product scope and evaluation time (UTC, `...Z`) for source-use requests. |
| `sources` | Each source: `source_id`, `material_id`, `locator`, `pinned_revision`, `accessed_at`. |
| `fields` | Each field: exact `path` (no wildcards), contributing `sources`, requested `operations`, and `withheld`. |
| `artifact_digest` | `sha256:<hex>` of the candidate artifact, or `null` when no artifact exists yet. |
| `consumer` | The receiving consumer, for example `website`. |

Operations use the names of the draft source-use registry: `retrieve`, `store`, `internal_use`, `commercial_display`, `cache`, `export`, `redistribute`. A withheld field (for example a price that is not cleared) cannot request `commercial_display`, `export` or `redistribute`.

## Gates

| Gate | Met when | Responsible role |
| --- | --- | --- |
| `shape` | The record is well formed. Otherwise no other gate runs. | Contributor |
| `selection_decision` | The D-009 record has status `Accepted`, approvers, evidence, and a `selected_pilots` entry with this exact `candidate_id`, `revision` and `slot`. | Relevant domain owner, source-rights decision maker and website receiving owner (D-009) |
| `slot_domain` | The domain fits the slot. A non-model record is not forced into the model slot. | Research/domain owner |
| `source_exclusion` | No source is excluded. GPUs.io (`urn:pya:source:gpus-io`) is always excluded. | Source-rights decision maker |
| `provenance_pin` | Each source has a 40-hex commit or `sha256:` digest, an `https` locator with no credentials, query or fragment, and an access time no later than `as_of`. Each field names only declared, pinned sources. | Pipeline maintainer |
| `field_rights` | For each operation, the injected source-use check permits every field and every contributing source, with a decision reference. | Source-rights decision maker |
| `review` | The injected review check returns `("accepted", review_ref)` for this exact revision. | Independent reviewer (CP-08) |
| `consumer_acceptance` | The injected receiving check accepts this exact artifact digest with a receipt reference. | Receiving consumer |

A missing check is `unknown`. `unknown` is never `met`. A check that raises an error is `unmet`. Reason codes are fixed text with indexes such as `field[0]:source_not_pinned`. They never repeat caller text.

For a non-synthetic candidate, any `urn:pya:synthetic:` value in the decision record, a permit reference, a review reference or a receipt reference keeps the gate unmet. A register marked `"synthetic": true` never satisfies a non-synthetic candidate.

`publication_authority` is always `false`. Even `all_gates_met` only says that the listed gates have receipts. Publication still needs the release, signing and channel gates of other work packages.

## Fit with other draft work

- **Source-use registry ([PR #135](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/135), CP-03.01).** `rights_check` receives one request per operation in the shape of `evaluate(registry, request)` and reads `allowed` and `decision_refs` from the verdict. `production` is `true` only for a non-synthetic candidate. A test runs against that evaluator when it is on the branch and is skipped otherwise. This change does not import or depend on #135.
- **Connector SDK ([PR #140](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/140), CP-04.01).** The SDK asks for a `retrieve` permit before each request. This checklist asks for every requested operation before a pilot, so a pilot cannot pass with retrieval rights alone.
- **Review queue ([PR #137](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/137), CP-08.01).** `review_check` can return the derived case state of that queue. Only `accepted` passes.
- **Consumer receipts ([PR #113](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/113), CP-12.01).** `consumer_check` can be backed by a receipt packet checker that binds the consumer to exact artifact bytes.

## Limits and gaps

- [gap] The register has no defined status value for a newly accepted decision. The checklist accepts only the exact value `Accepted` and fails closed on any other value.
- [gap] The register has no field that names the selected pilot candidates. This checklist proposes `selected_pilots` (a list of `candidate_id`, `revision`, `slot`) on the accepted D-009 record. The decision owner must accept or replace that shape when D-009 is recorded.
- Approver and evidence values are not authenticated. Real identity and authority are CP-08.02 and CP-13.01.
- The checklist does not fetch sources, check that a locator resolves, or verify a digest against bytes.
- It does not check evidence grades, freshness, price semantics or notices. Notices from a permit are carried by CP-03.03.
- The required CP-16.01 outputs (`docs/pilots/model-offering.md`, `docs/audits/model-pilot.json`) and CP-16.02 outputs are not created. They need an accepted D-009 decision first.
