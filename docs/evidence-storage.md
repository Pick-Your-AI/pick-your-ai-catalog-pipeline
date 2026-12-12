# Evidence receipts and storage boundaries (synthetic CP-06.03 draft)

Offline, synthetic draft for issue #30. It is not a deployed evidence store, an accepted research receipt, a source-use grant or a custody system. Schema: `schemas/evidence-receipt.schema.json`. Code: `src/evidence/receipts/`. Tests: `python -m unittest discover -s tests/evidence/receipts -t .`. The mandatory context is the research [publication eligibility handoff](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/main/docs/PUBLICATION_ELIGIBILITY_HANDOFF.md). Frozen builder v1 is unchanged.

## Packet boundaries

Each artifact in a receipt has one visibility: `public_reference`, `protected` or `transformation_receipt`. It also has a SHA-256, a size, a retention status (`retained`, `expired`, `unavailable`, `not_retained`), an allowed-until date for retained items, and a redaction flag. The receipt names the research commit (40 hex characters), the observation IDs and an access path. It never holds content. Every string field is a synthetic ID, a hex digest, a date or an enum, so free text, URLs with credentials, tokens and previews cannot be carried.

## Verify

`verify_receipt(receipt, supplied_bytes, as_of)` compares the exact bytes of supplied artifacts. Results per artifact: `verified`, `hash_mismatch`, `size_mismatch`, `expired`, `unavailable`, `not_retained`, `not_supplied`. The date is passed in, so no clock is read. Missing or expired evidence is reported, never rebuilt. `complete` is true only if every artifact is `verified`. A matching hash shows artifact identity, not reuse rights.

`as_of` and `allowed_until` use calendar dates in `YYYY-MM-DD` form. The retention deadline includes the `allowed_until` date.

## Public projection

`public_projection(receipt)` keeps the research commit, observation IDs, access path and IDs. It withholds the hash and size for protected artifacts and for any artifact marked `redaction_required`. The hash of a small or guessable input can reveal it. Both result types omit content.

## Access path

`unknown` is the default. A retained protected artifact is rejected unless the access path is explicit. The only explicit value here is `synthetic_local_fixture`. This draft does not choose a pointer or mirror design (decision D-012, awaiting decision) and does not decide retention terms for any real source.

## Limits

No fetching, storage, custody authentication or signing. Retention dates and redaction flags are inputs, not decisions. Needs the claim ledger (CP-06.01, PR #132) and source-use limits (CP-03.02) before real use; IDs are opaque so this does not import them. Keep issue #30 open if this slice merges.
