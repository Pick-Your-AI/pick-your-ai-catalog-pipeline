# Synthetic incident grouping, replay, and recovery queue (CP191-C, #194)

This is the offline incident-grouping and replay layer for [#191](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/191) and [#194](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/194). It consumes `#192` reference lists and `#193` `link_response` receipts using `#21` idempotent ledger/checkpoint semantics and `#38` deduplicated decision-queue entries.

## Boundary

- **Offline and synthetic only:** Accepts only `synthetic: True`, `publication_eligible: False`, `claim_confirmed: False`, `urn:pya:synthetic:...` identifiers, and `https://example.invalid/...` locators.
- **No live IO or scheduling:** Reads no system clock, opens no sockets, and never mutates upstream claims or rights decisions.
- **No automatic claim confirmation:** A `reachable` or `moved` check with `change_review_required: True` stays `review_needed` with an open `#38` queue entry (`content_changed_review_required`) for human review under `#54`.

## Behavior

- **One incident per source:** Multiple affected records citing the same source locator (including distinct `#fragments`, `source_revision`, and `observed_at` timestamps) share one incident (`urn:pya:synthetic:incident:<slug>`) and one `#38` queue entry (`urn:pya:synthetic:queue:<slug>`) while preserving every record reference separately.
- **Idempotent replay (`#21`):** Replaying the same `(source_id, observation_id)` with identical receipt and references returns `replayed: True` without duplicating queue entries or double-counting `consecutive_failures`. Conflicting payloads under the same `(source_id, observation_id)` fail closed with `LinkIncidentError`.
- **Retry threshold and escalation:** Retryable transient failures (`rate_limited`, `unavailable`, `timeout`) remain `retrying` below `threshold` (`default_failure_threshold` or per-source override) and escalate to `review_needed` + `#38` queue entry once reached. Non-retryable failures (`denied`, `absent`, `needs_review`, `policy_hold`) escalate immediately.
- **Recovery and partial-run safety:** A subsequent clean `reachable` or `moved` observation transitions an open incident to `recovered` and its queue entry to `resolved_recovered` while keeping historical `observation_ids`. Interrupted `run_batch()` calls checkpoint completed `source_id`s and preserve the prior complete summary without overwriting it until `remaining == 0`.
