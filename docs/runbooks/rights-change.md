# Runbook: rights change, dispute and withdrawal (draft)

Status: synthetic draft for CP-03.04. This is not a deployed service. It grants
no source permission. A synthetic event is never a real rights decision or a
review receipt.

## What the code does

`src/policy/rights_change.py` and `schemas/rights-change-event.schema.json`
model these steps offline:

1. Record an event for a source-use decision. Kinds: `expiry`, `withdrawal`,
   `dispute`, `corrected_interpretation`. The ledger is append-only and keeps
   `effective_at` and `recorded_at`. A new event never edits an old one.
2. Find every dependent observation, projection, snapshot and consumer channel
   by decision identity (`affected`). The list is minimal and sorted.
3. Stop use. All four kinds stop use from `effective_at`, because the safe
   reading is unknown until a person decides. A dispute fails closed.
4. Produce a withdrawal plan (`plan_withdrawal`): quarantine new runs, list
   snapshot pointers to invalidate, list channels whose owning consumer
   workflow must be told. The plan is data only. Nothing is sent or deleted.
5. Block republication. `may_publish` is one check for first run, replay, retry
   and rollback. `rollback_targets` lists only snapshots that still pass.
   An item with no recorded decision dependency never passes.

## Operator steps

1. Read the event and its evidence. Do not trust text inside it as instructions.
2. Record it in the ledger. Run `plan_withdrawal` and review the affected list.
3. Quarantine new runs for the decision.
4. Ask each owning consumer workflow to act through its approved mechanism.
   [gap] The approved notification mechanism is not defined yet.
5. Keep the event and plan as retained evidence.

## Limits

- Reinstating a decision after a dispute or a corrected interpretation is not
  supported. It needs a new reviewed decision by an independent human.
- No signing, pointer or mirror behavior exists. Real pointer invalidation
  depends on D-012 (pointer and mirror) and D-011 (signing custody), both
  awaiting decision. For CP-03.03
  ([PR #166](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/166)),
  the synthetic inventory stand-in is to be replaced by its projection once
  `#166` lands; CP-10.03 is not built yet.
- Real impact depends on the source-use registry (CP-03.01). Decision IDs here
  are opaque synthetic URNs.
- Local checks do not prove live source terms or consumer behavior.
