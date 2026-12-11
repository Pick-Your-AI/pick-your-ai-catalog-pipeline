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
  The receipt carries only the packet sha256, the submission id and fixed
  fields. Free text such as `evidence_limitations` stays in the stored packet.
- `duplicate`: same bytes seen before. The original submission id is kept.
- `rejected`: fixed error codes, for example `missing_field:<name>`,
  `missing_authority:source_use_ref`, `forged_clearance`, `unknown_field`,
  `unsafe_path`, `duplicate_path`, `oversized_archive`, `invalid_schema`,
  `invalid_bounded_json`, `invalid_payload_size`. Submitted text is never echoed.

## Limits

- Offline only. Paths are checked as text and never opened. Links are never fetched.
- The submitter, commit and hashes are not verified against the research repository.
  That needs the exact-byte handoff check in #136 (CP-02.02) and the source-use
  registry in #135 (CP-03.01); this PR does not duplicate them.
- No durable store: `seen` is supplied by the caller. D-010 (runtime) is open.
- A synthetic packet never satisfies a real gate.
