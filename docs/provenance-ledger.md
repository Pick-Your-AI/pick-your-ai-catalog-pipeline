# Claim provenance ledger — synthetic CP-06.01 draft

This is an **offline proposal** for issue #28. It is not a deployed evidence store, a source-checked catalog, a source-use grant, an authorized review or a production release. The frozen builder v1 contract is unchanged. Accepted research policy #41 and the publication eligibility handoff stay authoritative.

## What the draft records

- **Observation** ([schema](../schemas/observation.schema.json)): one capture of source material. The source locator (`source.locator`) is kept separate from the evidence identity (`observation_id`, `content_sha256`, `captured_at`). Two captures of one URL with different bytes are two observations. Storage can only be `not_retained` or `synthetic_fixture`. Real retention permission belongs to CP-03.02. `source_use_decision_id` is a reference or `null`; neither value grants a right.
- **Claim** ([schema](../schemas/claim.schema.json)): one value for one record field (`record_id`, `path`). Values use the v0.1 record rules: `unknown` needs `unknown_reason` and has no value. The basis is either one observation (`copied_fact`, `vendor_claim` or `reproduced_observation`) with its source and digest, or a `calculation` with a rule ID, rule version and input claims. The review trace is `unreviewed` or a synthetic review receipt.
- **Release field**: a release ID, record ID and path that point to exactly one claim.

## Evidence class and confidence

The claim stores one research grade: **Primary documentation**, **Vendor claim**, **Independent measurement** or **Estimate**. The grade is a provenance type, not a rank. The claim does not store confidence. Confidence and review state are the separate CP-06.02 assessment axis ([evidence grades](evidence-grades.md)). Every trace reports `confidence: not_assessed`.

Draft consistency rules:

- A direct claim has the same grade as its observation.
- `vendor_claim` must be Vendor claim. A copied fact cannot be Vendor claim.
- `reproduced_observation` must be Independent measurement. A copied document is not a reproduction.
- A calculation is Estimate, or it has the one grade that all its inputs share. A calculation cannot turn a vendor claim into primary documentation or a measurement.
- A calculation graded Independent measurement must trace to at least two distinct observations. Two claims over one observation do not count.
- A copied fact is Primary documentation or Independent measurement. It is never Estimate.
- A calculation with an unknown input must stay unknown. Unknown never becomes zero, false or a guess.

These are minimal synthetic checks. They are not an accepted evidence policy.

## Traversal

`src.evidence.ledger.load(bundle).trace(release_id, record_id, path)` returns, for one release field: the claim, its value or unknown reason, its grade and reference kind, every transformation step (rule, version, inputs), every source observation (source, locator, revision, digest, capture time, storage, source-use reference), the review trace of each claim in the chain, and the other claims for the same field. Conflicting claims are kept and listed. They are not merged or discarded.

The loader rejects: a missing observation, a wrong source, a mismatched digest, a missing input claim, a self-reference or cycle, a lineage deeper than 16 steps, duplicate identities, a release field that points to a missing claim or a claim for another field, non-synthetic identities and non-`example.invalid` locators. Error messages are fixed text and contain no submitted values.

Every output is `synthetic: true`, `publication_eligible: false` and `rights_cleared: false`. `rights_status` is `unknown` when any observation in the chain has no source-use decision reference. Otherwise it is `synthetic_decision_referenced`, which is still not a grant.

## Limits

- No bytes are fetched or verified. A digest identifies content; it does not prove truth or reuse rights. Byte verification and receipts belong to CP-06.03.
- Review and decision events are references only. Tamper-evident event storage belongs to CP-06.04 ([audit chain](audit-chain.md)).
- The prerequisites CP-02.01 (pipeline contract) and CP-03.01 (source grants) are not accepted. This draft keeps both open: it adds no v0.1 record field and grants no source right.
- Inputs are bounded: 256 observations, 512 claims, 256 release fields, 16 inputs per calculation.

**Remaining acceptance for #28:** accepted pipeline contract and source grants, real evidence storage, owner and consumer review, independent GitHub approval and receiving test evidence. Keep issue #28 open if this slice merges.

Local tests: `python -m unittest discover -s tests/evidence/ledger -t . -v`.
