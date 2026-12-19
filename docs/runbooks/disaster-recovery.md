# Backup, restore and recovery (offline draft)

Refs [CP-14.04, issue #71](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/71).
This is a **partial, synthetic-only** draft. Backup and operator drill receipts
are [gap]. Approved recovery objectives are [gap]
(`RPO = [gap]`, `RTO = [gap]`). Storage selection depends on the pending runtime
decision (D-010).

## Backup scope (T1.S1, requirement)

Metadata, audit receipts, permitted evidence, configuration and immutable
manifests. Restricted or personal source content is in scope only where an
accepted retention rule allows it; a hash proves identity, not the right to keep
the bytes (see [privacy and operations](../OPERATIONS.md)). Key recovery,
access control and retention are [gap] until a runtime and owners are accepted.

## Restore order (T2, requirement)

1. Restore into an isolated environment. Do not restore over a serving one.
2. Check every object hash against the manifest, and every reference resolves.
3. Reconcile current rights and withdrawal decisions. Apply every tombstone and
   revocation. A restored item that is withdrawn must not be served.
4. Reconcile consumer release state: which release is current for each consumer.
5. Only then may publication resume. Switching traffic needs an authorized
   operator and independent review. This page does not give that authority.

## What exists offline

`src/recovery/` has `verify_restore`, which compares fictional restored bytes
with a manifest and reports `missing_object`, `hash_mismatch`,
`dangling_reference`, `unexpected_object`, `reference_to_withdrawn` and
`withdrawn_item_restored`. A withdrawn manifest entry is expected to be absent
from the readback, so its presence and hash checks are skipped; if it appears
in the readback, `withdrawn_item_restored` is reported (including for extra
restored objects outside the manifest). A reference outside the manifest is a
`dangling_reference`. A non-withdrawn manifest entry that references a withdrawn
manifest entry reports `reference_to_withdrawn` so the resume gate stays closed.
`ready_to_resume` stays false unless there are no problems and rights and
withdrawals are both reconciled (exactly `True`). Verify consumer release state
separately before resuming publication. Tests are in `tests/recovery/`.
They do not read storage, restore data or exercise credentials.

## Not done

The T3 drill (lost metadata, corrupted objects, unavailable credentials),
measured duration and data loss, approved objectives and the operational
handoff. See [operations ownership](../operations-ownership.md). Prerequisites
CP-14.02, CP-14.03 and CP-03.04 are not accepted.
