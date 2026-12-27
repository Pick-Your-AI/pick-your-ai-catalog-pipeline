# Synthetic correction events (draft)

Refs [CP-06.04, issue #31](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/31). This is a partial, offline, synthetic draft. It is not an accepted audit service. It does not prove who did what.

`src/audit/corrections.py` adds typed decision and correction events on top of the offline hash chain in [audit-chain.md](audit-chain.md). The wire shape is `schemas/audit-event.schema.json` (`audit-event-draft-0.1.0`). All identities must start with `urn:pya:synthetic:`. Every event carries `synthetic: true` and `publication_eligible: false`.

## What an event records

- `kind`: review, rights, identity, publication or correction.
- `stage`: planned, attempted, accepted or released. These are separate states. A later stage needs an earlier successful stage for the same object hash and kind. `accepted` must name the role `reviewer` and cannot reuse the actor of the attempt. `released` here means a synthetic release record only. A stage cannot take effect before the stage it advances from (`effective_from` at or after the prior stage). If several earlier stages match, the one with the latest `effective_from` counts, and on a tie the one recorded last. The start check and the reviewer check both use that one event.
- `outcome`: succeeded, failed or withdrawn. Failed and withdrawn events need a reason.
- `actor`: a reference, a role, the claimed authority scope and `authenticated: false`. The label is not a login, a signature or an accepted authority.
- `subject`: the object ID and the SHA-256 of the exact object bytes. The caller supplies the bytes. They must match the hash.
- `supersedes`: the event ID and the SHA-256 of the exact bytes of an earlier event in the chain. It needs a reason. The initial correction event (`kind: correction`) and a withdrawal both need it; subsequent stage-advancement events (`accepted`, `released`, or `attempted` after `planned`) for the same unsuperseded correction subject may omit `supersedes` while still enforcing stage order and reviewer separation.
- `effective_from` and optional `effective_until`: UTC instants.

## What a correction does

A correction is a new appended event. It cannot edit or delete an earlier one. The rules are:

- The target must be in the chain, with matching bytes, for the same object ID.
- An event can be superseded once. A later change supersedes the latest event.
- A correction cannot start before the event it supersedes.
- A correction must change the object hash or the outcome.
- A correction to other bytes replaces the correction before it, even when the new one is only planned or has failed. No stage can advance from a replaced correction. Going back to its bytes needs a new correction with its own stages.

`history()` returns every event for an object, including superseded ones and failed or withdrawn ones. A superseded event keeps its original object hash and outcome. Its effective interval ends where its successor starts. Each row shows the event's own `reason` and, for a superseded event, the reason of its successor as `supersession_reason`. Only the event named in `supersedes` is marked as superseded. The earlier stages of a replaced correction stay in the result with their own dates.

`record()` and `history()` need a typed snapshot: every event in it must match `schemas/audit-event.schema.json`. The chain accepts any JSON object as an event, so a snapshot like the example in [audit-chain.md](audit-chain.md) is refused with `CorrectionError`. This checks the shape of the retained events only. It does not apply the stage and correction rules to them again.

## Tests

`tests/test_audit_corrections.py` covers stage order, the choice between several attempts, self-acceptance, failed attempts, hash mismatch, duplicate IDs, schema rejection, correction rules, replaced corrections, double supersession, withdrawal, untyped snapshots, and changed, removed, truncated or reordered chain entries.

## Not done (issue #31 stays open)

- Actor identity and authority: no authentication. Signing custody is open decision D-011 and is not touched.
- Access, retention and privacy projection rules. Events hold actor references and free-text reasons. No projection is defined.
- Durable storage, trusted checkpoint custody, crash recovery.
- Integration with the provenance ledger (CP-06.01, draft PR #132), rights, review, identity and publication decisions.
- Prerequisites CP-06.01 and CP-01.02 are not accepted. No independent review has happened.
