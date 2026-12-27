# Draft pipeline contracts

`v0.1/` is a **proposal**, version `catalog-pipeline-draft-0.1.0`.
It is independent of the research repository's frozen builder contract 1.0.0.
No consumer adoption or real-data publication follows from these schemas.

The draft illustrates entity identity, field-level claims, source/use decisions,
and immutable release metadata across multiple research domains. Schemas reject
unknown properties so accidental fields require an explicit reviewed change.
The example validator adds reference, rights-scope and synthetic-boundary checks
that JSON Schema alone cannot establish.

All initial examples are synthetic and use fictional identities and reserved
`example.invalid` URLs. They are never fetched. Real source material, rights
decisions, review receipts, signatures and consumer approvals require the future
implementation work and accepted authority in the backlog.

`source-use-decision.schema.json` (top level) is the separately versioned
CP-03.01 source-and-use decision registry draft,
`catalog-pipeline-source-use-registry-draft-0.1.0`. Schema validity grants
nothing; the deny-by-default evaluator in `src/policy/source_use.py` decides.
See [docs/source-governance.md](../docs/source-governance.md).

`planning/` validates repository planning files, not catalog records. A Project
field such as Evidence Confidence is a summary of a work item and is not the
claim-level evidence grade in the catalog contract.

Run `python scripts/validate_examples.py` after installing
`requirements-validation.txt`. The validator is an offline bootstrap check,
not a production policy engine, cryptographic signature verifier or publisher.

## Synthetic snapshot build manifest (CP-10.01 draft)

`release-manifest.schema.json` is a separate draft,
`catalog-pipeline-snapshot-manifest-draft-0.1.0`, for the output of
`src/publication/build/`. It binds the build identity, the source-set digest,
separate catalog snapshot, pricebook, ruleset and dependency-graph revisions,
schema versions, record revisions with provenance, rights-projection
references and notices, included decisions, the excluded candidate count and
the hashes of each output. The schema only accepts `synthetic: true`,
`publication_eligible: false` and `signature: null`. Signing custody (D-011)
and current-pointer or public-mirror semantics (D-012) are open decisions; this
draft does not represent them. It does not replace `v0.1/release-manifest.schema.json`.
