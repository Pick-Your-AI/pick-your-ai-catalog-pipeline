# Rollback and withdrawal runbook (CP-10.03 draft)

Status: proposal and rehearsal. Everything here is synthetic. It is not an operating procedure, an on-call duty or a deployed tool. No operator has accepted it. Use it only to review the draft behavior in `src/publication/lifecycle/`.

## Release states

| State | Meaning | Payload discoverable | Audit metadata discoverable |
| --- | --- | --- | --- |
| `current` | Served on a channel. | yes | yes |
| `superseded` | Replaced by a newer release. Valid, and may be rolled back to if eligible now. | yes | yes |
| `faulty` | Found to be wrong or corrupted. Not a rights matter. | no | yes |
| `withdrawn` | Fields removed on purpose. The fields stay withdrawn. | no | yes |
| `legally_restricted` | Held for a legal or rights reason. | no | no (minimal record kept) |

Payload and audit metadata have separate rules. No retention period is chosen here. Periods are [gap] until accepted.

## Rehearsal steps

1. Mark the bad release (`mark`). If it was current, the channel has no current release. The audit list keeps the release and the reason.
   - To withdraw only some fields, give `field_ids` with `withdrawn` or `legally_restricted`. Only those fields go to the withdrawal ledger. The release keeps its state, the channel keeps its current release, and the surviving fields continue to be served via filtered reads (`servable_fields`). However, the same ledger entry disqualifies every older snapshot containing any withdrawn field during step 2 `rollback` selection. A field subset cannot be marked `faulty`. Do not run `rollback` after a field-level withdrawal while the channel still has a current release.
2. Run `rollback` for the channel. Unlike filtered serving reads, `rollback` performs whole-snapshot selection over older releases, newest first. Each candidate snapshot must be `superseded`, contain no withdrawn field (even from an earlier field-level withdrawal), pass the integrity check and pass a rights check made now. The newest release that passes becomes current.
3. If none passes, the channel stays empty. It never keeps a bad release.
4. Read the audit entry. It lists affected channels, withdrawn field IDs with per-field channel associations, and a consumer acknowledgement duty (including per-channel acknowledgement scope) with status `pending`. The draft never records an acknowledgement.

## Rules

- A faulty, withdrawn or restricted release never becomes current again. A fix needs a new release.
- The newest valid release can be ineligible after a rights change. Rollback may skip it.
- A withdrawn field cannot return in a new release, and cannot be served from a cache, archive, replay or consumer fallback. All paths use one check (`servable_fields`).
- The withdrawal ledger has no remove or restore operation.

## What this does not do

It deletes no real object, signs nothing and notifies no consumer. The rights and integrity checks are inputs from the caller. The current pointer contract (D-012) and signing custody (D-011) stay open. A real rollback needs the accepted release owner and an independent reviewer. Promotion is CP-10.02 (draft PR #168).
