# Synthetic strict admission (draft)

Refs [CP-07.01, issue #33](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/33). Partial, offline and synthetic. It is not an accepted admission service.

`src/validation/admission.py` has one function, `admit(raw_bytes, as_of=..., known=...)`. It returns a structural report that matches `schemas/validation-report.schema.json`. It checks one draft catalog record (`schemas/v0.1/catalog-record.schema.json`).

## Order of checks

1. Raw bytes pass the bounded parser in `src/security/input_controls.py` first: UTF-8, size, depth, node count, duplicate keys, non-JSON constants.
2. Any fraction or exponent number is rejected. Exact decimals must be strings. No number becomes a binary float.
3. Control characters in any key or text are rejected. The draft schema patterns use `$`, which would accept a final newline.
4. The wire version must be `catalog-pipeline-draft-0.1.0`. Unknown fields fail the schema.
5. Local semantic checks: duplicate claim paths and identities, a decimal claim without a unit, source times after `as_of`, self references, and relationship targets. Targets are checked only when the caller passes `known` (ID to kind and revision). Without it the semantic gate is `unknown`, not `pass`. Wrong-kind rules exist only for `supersedes` (same kind) and `cites` (target is a paper). Other relation kinds are not checked.
6. Evidence structure: evidence `basis` is non-blank, synthetic records cannot claim `independently_reproduced` (matching the synthetic fixture rule) and any synthetic `receipt_ref` stays in `urn:pya:synthetic:`, and `unknown` claims remain `Unverified`. This does not grade or verify evidence.

## Report

Gates are separate: `schema`, `semantic`, `evidence`, `rights`, `acceptance`. `rights` and `acceptance` are always `not_evaluated`. `catalog_authority` is always `none` and `publication_eligible` is always `false`. A `pass` means shape and local checks passed. It never means rights are cleared, the source is accurate, a review happened or the record can be published. Findings hold codes and structural paths only. They never repeat submitted values. At most 25 are kept.

## Tests

`tests/admission/test_admission.py` covers duplicate keys, bad UTF-8, truncated, deep and oversized input, NaN, fraction and exponent numbers, wrong version, unknown fields, malformed decimals, wrong entity kinds, conflicting references, future times, unresolved targets, no value echo and bad call shapes.

## Not done (issue #33 stays open)

- A pipeline contract for non-builder resources (CP-02.01), unit and date normalization (CP-05.03) and the provenance ledger (CP-06.01) are not accepted here.
- No currency or meter model exists in the draft record schema, so currency/meter consistency is not checked.
- No other entity wire formats (release manifests, source-use decisions) are covered.
- No independent review, no consumer receipt.
