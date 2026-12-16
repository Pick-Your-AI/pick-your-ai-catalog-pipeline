# Synthetic link response and retry classification (CP191-B, #193)

This is the offline response classifier for the evidence-link work in [#191](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/191). It builds on the vocabulary in [evidence-link-inventory.md](evidence-link-inventory.md) from [#192](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/192). The code is `src/reconciliation/link_response.py` and the tests are `tests/reconciliation/test_link_response.py`. It is not a fetcher, scheduler, rights decision, incident queue or claim assessment, and no live adapter exists.

## Boundary

- Every probe goes through an injected `FixtureTransport`, which replays recorded fictional responses keyed by method and URL. The classifier accepts that exact class and nothing else, so a subclass, a callable or a live client is rejected before any probe.
- Targets and redirect destinations are `https://example.invalid/` paths, as in #192. The classifier probes only the given target and redirect destinations that pass the destination policy. It never reads links out of response text.
- A target whose enrollment is anything other than `fixture_only` (the #192 fixture outcome) is held with `not_enrolled`, and the transport is never called.
- The caller supplies `observation_id` and `checked_at`. The classifier reads no clock and never sleeps.

## Configuration

Every field is required and must be inside its finite range. There are no defaults, and a missing, extra or out-of-range field fails closed.

| Field | Range | Meaning |
| --- | --- | --- |
| `max_redirects` | 0 to 10 | Redirect hops followed in one check. |
| `max_retries` | 0 to 5 | Retries of transient outcomes in one check, shared across hops. |
| `max_retry_after_seconds` | 0 to 86400 | Largest numeric `Retry-After` honored within the check. |
| `max_response_bytes` | 1 to 10485760 | Largest declared body accepted. |
| `timeout_seconds` | 1 to 120 | Recorded budget. Fixture timeouts are declared, not measured. |
| `allow_get_fallback` | boolean | Whether one GET may replace a rejected HEAD. |
| `allowed_destinations` | up to 32 prefixes | Fixture URL prefixes ending in `/` that a redirect may reach. An empty list follows no redirect. |

These ranges bound the fixture model. They are not an approved service budget.

## Result classes

The #192 proposal listed `reachable`, `moved`, `denied`, `rate_limited`, `timeout`, `absent` and `policy_hold`. This slice adds `unavailable` for the temporary outages that #191 asks to distinguish, and `needs_review` for responses a person has to look at.

| Response | Result | Reason | Retried in the check | `retry_eligible` |
| --- | --- | --- | --- | --- |
| 2xx | `reachable` | `ok` | no | false |
| 2xx after a permanent redirect (301, 308) | `moved` | `permanent_redirect` | no | false |
| Permitted temporary redirect (302, 303, 307) | follows it | | no | |
| Redirect to a destination outside the policy, with credentials, another host, scheme or port, or `..` | `policy_hold` | `disallowed_destination` | no | false |
| Redirect revisiting a URL already seen | `needs_review` | `redirect_loop` | no | false |
| Redirect past `max_redirects` | `needs_review` | `redirect_budget_exceeded` | no | false |
| Redirect without a location | `needs_review` | `redirect_without_location` | no | false |
| HEAD answered 405 or 501, fallback allowed | one GET to the same URL | | no | |
| HEAD answered 405 or 501, fallback not allowed | `policy_hold` | `head_rejected_no_fallback` | no | false |
| 401, 403 | `denied` | `access_denied` | no | false |
| 404 / 410 | `absent` | `not_found` / `gone` | no | false |
| 429 with numeric `Retry-After` above the budget | `rate_limited` | `retry_after_exceeds_budget` | no | true |
| 429, 5xx or timeout | retried while `max_retries` lasts | | yes | |
| Still 429, 5xx or timeout when retries run out | `rate_limited` / `unavailable` / `timeout` | `retry_budget_exhausted` | | true |
| 2xx whose path segment is a login path, or whose text asks to sign in with a password | `needs_review` | `login_page` | no | false |
| 2xx whose text reads as a missing page | `needs_review` | `soft_404` | no | false |
| 2xx declaring a body above `max_response_bytes` | `needs_review` | `response_too_large` | no | false |
| Any other status | `needs_review` | `unexpected_status` | no | false |

`retry_eligible` says a later check may try again. It is not an instruction to retry, and the persistent-failure threshold belongs to [#194](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/194). A `Retry-After` given as an HTTP date is recorded as unknown (`null`), never as zero. Soft 404 and login detection needs response text, so a HEAD-only success cannot detect them.

## Receipt

A receipt carries `synthetic: true`, `publication_eligible: false` and `claim_confirmed: false` every time. It records the original target URL unchanged, the result and reason, the final status, the hop count, the last permitted redirect destination, whether a GET fallback was used, each attempt's method, status and outcome, retries used, `retry_eligible` and the last `Retry-After` value.

- A redirect destination is recorded only when it is permitted. Its query, fragment and user information are dropped, and `query_redacted` says whether a query was removed. A disallowed destination is never recorded or probed. Attempts carry no URLs.
- Error messages are fixed text and never repeat the rejected input.
- When the caller passes `expected_sha256` and the fixture response carries a different digest, `change_review_required` is true and the result stays `reachable` or `moved`. A changed source goes to change review under [#54](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/54). A matching digest does not confirm the claim either.
- `recovered` is true when the caller's `previous_result` was a failure class (`denied`, `rate_limited`, `unavailable`, `timeout`, `absent` or `needs_review`) and this check is `reachable` or `moved`. A previous `policy_hold` is not a network failure, so leaving it is not a recovery. Grouping incidents and closing them on recovery belong to #194.

The receipt describes one target. Attaching it to each affected record reference, deduplicating targets and resuming batches are later slices of #191.
