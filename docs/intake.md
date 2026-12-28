# Manual and repository research packet intake (draft)

Status: synthetic draft for CP-04.03. Not a deployed service. A packet is a claim
by a submitter. It is not clearance, a review receipt or a rights decision.

`src/intake/research_packet/` reads one packet as bytes and returns a receipt.
The packet shape is `schemas/manual-submission.schema.json`. The path in the
issue is `src/intake/research-packet/`; a hyphen cannot be imported in Python,
so the package uses an underscore.

## What a packet must name

- Submitter authority id and claimed role (a claim, not verified here).
- Source repository, exact 40-character commit and each file path, sha256 and size.
- Intended use, a source-use decision reference, and evidence limitations.
- `metadata_only`. The code never downloads upstream material.

## Receipt states

- `queued_for_review`: shape is valid. Rights and review gates are still open.
  `rights_cleared` and `review_complete` are always false.
  The receipt includes the packet SHA-256, submission ID, metadata-only flag
  and intended use. The caller retains the exact packet bytes and uses the
  receipt's SHA-256 to recover the packet for review, including its evidence
  limitations and claimed source metadata.
- `duplicate`: same bytes seen before. The original submission id is kept.
- `rejected`: fixed error codes, for example `missing_field:source.commit`,
  `missing_authority:source_use_ref`, `forged_clearance`, `unknown_field`,
  `unsafe_path`, `duplicate_path`, `oversized_archive`, `invalid_schema`,
  `invalid_bounded_json`, and `invalid_payload_size`. An omitted or null
  source-use reference receives the same missing-authority code. The receipt
  lists missing fields in supplied nested objects even when required top-level
  fields are absent. Other malformed field values receive `invalid_schema`.
  `duplicate_path` also covers names that differ only in upper and lower case,
  and a file whose path is a folder in another entry, such as `docs/spec` and
  `docs/spec/a.json`.
  Error codes exclude submitted values.

## Synthetic example

The fixture includes the example packet, its referenced metadata and the
expected queue receipt. The repository and commit are fictional. The test
checks the metadata file's size and SHA-256 and verifies the full receipt
against the exact bytes of `packet.json`.
[Open the synthetic fixture](../tests/intake/research_packet/fixtures/).

```bash
python -m unittest tests.intake.research_packet.test_research_packet -v
```

## Limits

- Offline only. Paths are checked as text and never opened. Links are never fetched.
- The submitter, commit and hashes are not verified against the research repository.
  That needs the exact-byte handoff check merged in #136 (CP-02.02) and the
  source-use registry in #135 (CP-03.01); this module does not duplicate them.
- No durable store: `seen` is supplied by the caller. D-010 (runtime) is open.
- A synthetic packet never satisfies a real gate.
