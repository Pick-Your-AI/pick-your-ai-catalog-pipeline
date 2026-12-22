# Artifact delivery index and integrity checks — synthetic draft CP-10.04

This is a **proposed offline contract only**. It is not a hosted channel, a mirror, a signed release, a rights grant or an accepted production delivery. Partial implementation of [#51](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/51). The frozen builder v1 contract is unchanged.

## What exists

`schemas/delivery-index.schema.json` describes an index of immutable artifact versions. Each entry pins the artifact ID, revision, release manifest ID, a relative object path under `versions/<revision>/`, the SHA-256 hash, the exact size, a media type, attribution and a field-eligibility marker. The marker is always `synthetic_not_a_rights_grant`. Entries carry no URL and no credential.

`src/delivery/artifact_index.py` checks bytes that a caller already holds. It reads only its packaged local schema file and performs no network or object I/O.

- `lookup` returns one exact version. An unknown or withheld version is unavailable.
- `etag` gives a strong ETag from the content hash only.
- `verify_object` accepts a complete object only when the size and hash match. A corrupt, truncated or oversized object is denied.
- `verify_ranges` joins partial downloads. It accepts them only if they are gap-free, do not overlap and the whole object then passes `verify_object`.
- `check_single_manifest` denies a client set that mixes records from different release manifests.

Errors never contain submitted values.

## Boundaries kept closed

- The index allows one channel name: `authenticated_v1_handoff`. This stands for the frozen bearer-authenticated `/v1` read path that stays in the canonical planner-api service. This repository does not implement that service.
- `current_pointer` and `public_mirror` must both be `not_authorized`. Current or latest aliases and anonymous public mirrors need a separately accepted contract and rights decision (D-012, awaiting decision). This draft does not decide it.
- Export, API and browser-bundle use each need their own source-use assessment. No export format is added here.
- Immutable artifact hosting is kept apart from dynamic evaluate, estimate or build services. Nothing here calls them.
- The result of a check says `delivery_authorized: false` and `publication_eligible: false`. A passing hash check shows byte identity only. It does not show reuse rights.

## Not complete

Predecessors CP-10.02 (verified current release) and CP-02.03 (reader and migration evidence) are not accepted. Real hosting, cache headers on a live service, public-explanation and attribution projections for real sources, receiving-owner acceptance and independent review are absent. Issue #51 stays open.

## Offline verification

Run `python -m unittest discover -s tests/delivery-index -v`, or the full suite with `python -m unittest discover -s tests -v`. Passing tests are not evidence of a deployed channel.
