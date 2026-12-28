# Source reconciliation and outage (offline draft)

**Branded copies:** [PDF, Word and web page](https://github.com/Pick-Your-AI/Knowledge-Base/tree/main/documents/catalog-pipeline-runbooks/source-outage)

This runbook documents a **synthetic-only** scan assessor and source-health history reader for CP-11.03 (#55). `src/reconciliation/assess_scan()` accepts explicit fictitious cursor pages; it performs no requests, scheduling, retries, persistence, rights checks, publication, deletion or notifications. All outputs are marked `synthetic=true` and `publication_eligible=false`. No source is approved or live. The current predecessor gates are #53 (source-specific freshness policy) and #21 (durable, rights-aware jobs/checkpoints).

## Offline exercise

Run `python -m unittest discover -s tests/reconciliation -v` from the repository root. Test cases exercise complete and incremental windows, missing cursor edges, cycles, broken links, parser/transport failures, quota pauses, explicit retry escalation, unexpected counts, and failed comparisons. The model deliberately separates an observation-window endpoint from authoritative source completeness. Every synthetic cursor/record is a reserved `urn:pya:synthetic:` identity; only bounded, strictly typed fixture data is accepted. Containers and strings must be exact built-in Python types; subclasses are rejected before their methods can run. Fixtures contain at most 256 pages and 1,000 unique record IDs per page, and synthetic URNs contain at most 256 characters.

## Outage response boundary

1. Freeze any claim that a scan is complete when a cursor is missing or a page fails. Preserve last-known claims with their exact capture/check timestamps, source and rights context. **Not observed** is not **deleted**, **withdrawn** or **unpublished**.
2. Preserve the returned `resume_cursor` as an *uncommitted proposal*. A real runner must atomically persist source, permission revision, parser version, observation revision, acknowledged page and next cursor; replay must re-check current rights and source quotas first. The assessor makes no such guarantees.
3. On quota pause, wait for a verified source reset rather than retry immediately. For parse, link and transport failures, apply only an approved per-source budget; escalate when exhausted. Never infer source disappearance from failed reads. Rights changes preempt all retries.
4. Review count changes only against an explicitly comparable prior complete full run. A count change creates a human investigation request, not a tombstone. `compare_window()` is only a synthetic full-versus-rehydrated-incremental comparison for the *same declared source/window*; a match does not prove source completeness. Both public report arguments retain the draft assessment API and must provide every assessment field with no extras. The comparator rejects malformed types, non-synthetic identities, duplicate or oversized ID lists, count mismatches, contradictory completion/failure/status/action/resume markers, and incompatible source/window/mode scopes with `ReconciliationError`. Valid incomplete reports always return `insufficient_coverage` with review required, even when their observed IDs agree. Complete reports compare unique observed IDs independently of page batching and list order.

   These checks establish consistency of declared fixture data only. Reports are mutable dictionaries with no execution attestation or custody mechanism. Consistently fabricated metadata can pass structural validation; a match does not establish that `assess_scan()` ran, that rights were checked, or that any source was visited. Production use needs a separately accepted runner and authentic execution/provenance receipts.
5. Read source health across scans with `src/reconciliation/health.assess_source_health()`. It takes the `assess_scan()` reports for one source, oldest first, and a caller-selected `persistent_after` value (2 to 20, no default). Each report is checked with the same rules as `compare_window()`. Mixed sources, repeated scan IDs, subclasses and contradictory reports fail closed. The result states are:

   | State | Meaning | Next action |
   | --- | --- | --- |
   | `healthy` | Latest window is complete and no incomplete scan remains unclosed since the last complete full scan. | Retain observations for independent review. |
   | `partial` | Latest window stopped with no failure. | Resume from the proposed cursor if rights allow. |
   | `degraded` / `escalate` | Latest scan failed; fewer than `persistent_after` scans in a row had the same failure. `escalate` keeps the per-scan retry budget result. | The latest report's own action. |
   | `persistent_failure` | The same parse, link or transport failure in at least `persistent_after` scans in a row. | Parse error: repair the adapter and requalify the parser before resume. Broken link: review the source locator; do not infer removal. Transport error: escalate. |
   | `quota_paused` | Latest scan stopped at a quota pause. A quota pause never becomes a persistent failure. | Wait for a verified reset and recheck rights. |
   | `recovered` | Latest window is complete while an earlier incomplete scan has not yet been closed by a complete full scan. | Full scan: review observations from the recovered window. Incremental scan: run a complete full scan to close the gap window, because incremental windows cannot show that the outage missed no events. |

   The result also gives the last complete scan, the last complete full scan, scans since that full scan, and every scan with a record-count change. Retained count changes (`record_count_changed`) and histories without a complete full baseline (`missing_full_baseline`) stay in `review_reasons` with `health_review_required=true`. A count change is a review reason, never a deletion. The resume cursor is a proposal (`resume_cursor_committed=false`). Source health is separate from freshness policy: `freshness_status_changed` is always `false`, and a health state never makes a fact stale or current. The report order is the caller's declaration; reports carry no execution time, so the function cannot prove the order or that any scan ran.

6. Before any production integration, obtain accepted source policy and permissions, checkpoint idempotency/recovery proof, independent reviewer approval, exact source-health metrics, operator runbooks and receiving-owner acceptance. A green fixture test cannot substitute for them.

No universal retry budget, freshness TTL, coverage denominator, SLO, external notification endpoint or source error interpretation is approved by this draft. All numerical fixture limits are defensive test bounds, not service commitments.
