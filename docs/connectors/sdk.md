# Connector SDK (CP-04.01, synthetic draft)

Status: draft. This SDK is local, synthetic engineering. It is not a deployed
ingestion service. It performs no retrieval and it grants no source right.

## Purpose

All adapters use the same bounded interfaces for request, parse, identity and
evidence. An adapter cannot publish, approve or review. It can only propose
candidate observations.

Code: `src/connectors/`. Manifest schema: `schemas/connector-manifest.schema.json`.
Tests: `tests/connectors/`.

## Open decisions

- **D-009** (first eligible source) is awaiting decision. The manifest schema
  accepts only synthetic manifests: `synthetic` must be `true`, all identities use
  `urn:pya:synthetic:`, and all hosts are under the reserved `example.invalid`
  domain. A real manifest needs an accepted source decision and a reviewed schema
  revision.
- **D-010** (worker runtime) is awaiting decision. The runtime is a plain library
  function. It has no scheduler, queue, store or network client. The caller
  injects the transport. Only in-memory test transports exist in this repository.
- **CP-03.01** (source-use decisions) is not merged. The runtime takes a rights
  check as a callable. Its request has the same shape as the draft evaluator in
  PR #135 (`src/policy/source_use.py`). The SDK does not import that module. It
  repeats the evaluator's reason codes and decision reference format, so a new
  code there must be added to `src/connectors/runtime.py` too. Two tests run
  against the module only when it is present on the branch, and they are skipped
  otherwise.

## Lifecycle

| Stage | Owner | What happens |
| --- | --- | --- |
| Discover | Adapter | `discover(scope)` returns start URLs. The runtime reads at most one more than `max_pages_per_scope`. |
| Fetch | Runtime | Checks the URL, asks the rights check, calls the transport, records a receipt. |
| Parse | Runtime, then adapter | The runtime parses bytes with `parse_untrusted_json`. The adapter gets a copy and returns items. |
| Emit | Runtime | The runtime checks each item and makes a frozen `CandidateObservation`. |
| Paginate | Adapter, then runtime | Only with the `paginate` capability. `next_page` gets the page and its final URL, after redirects, and proposes the next URL; the runtime fetches it through the same checks. A value that is not a string is refused as `destination_not_allowlisted`. |

## Manifest

A manifest declares, for one adapter:

- `connector_id`, `connector_version` and `parser_version`;
- `capabilities` (`discover`, `fetch` and `parse` are required; `paginate` is optional);
- `credentials`: references only (`credential_id`, `purpose`). A value is never
  in a manifest; the schema rejects unknown keys;
- `quotas`: requests per run, pages per scope, response bytes, timeout seconds,
  redirects and observations per run. All have upper limits;
- `scopes`: each with `product_id`, `source_id`, `material_id`, the exact
  `field_paths`, the allowlisted `destinations` (exact host and path prefix, and
  the optional `credential_ids` the transport may get for that destination) and
  the `credential_ids` the scope may use.

`manifest_errors()` also rejects duplicate scope, credential or destination
entries within a scope, a scope that uses an undeclared credential, a destination
that lists a credential its scope does not list, a destination `path_prefix`
with an empty or `.`/`..` segment, and a declared credential that no scope uses.

## Runtime rules

`run_connector(manifest, adapter, transport=..., rights_check=..., run_id=..., credentials=...)`

- **Rights before retrieval.** Before every request (start page, later page or
  redirect), the runtime sends a `retrieve` request for the scope's product,
  fields, source and material to the rights check. The request is built from the
  manifest only, never from source content. The runtime fetches only if the
  verdict has `allowed is True` and at least one decision reference. Each
  reference must be a decision id and a revision in the format of the PR #135
  evaluator: a `urn:pya:` id of at most 200 characters and a whole number from 1.
  `None`, an error, a truthy non-boolean or a permit with a missing or malformed
  reference is a denial. A failure keeps only reason codes of that evaluator.
  Other reason text is dropped.
- **Destinations.** Only `https`, an exact allowlisted host, no user info, no
  port, no fragment, and a path inside the allowlisted prefix. The prefix
  comparison runs on the percent-decoded path, with a trailing slash on
  `path_prefix` ignored. Empty segments (`//`) are refused. Each segment is
  decoded once and is refused when it is `.` or `..`, or when it decodes to text
  with `/`, `\` or a `;` path parameter (some origins strip these parameters
  before they resolve the path, so they could serve another destination than the
  one that was checked). Redirects are not followed by the transport. The runtime
  checks each redirect target with the same rules, rechecks rights, and stops
  after `max_redirects`.
- **Limits.** The runtime enforces the request, page, byte, redirect and
  observation quotas. A run takes at most 100,000 more parser items than
  `max_observations_per_run`, rejected items included, and then stops with
  `item_limit_exceeded`. A page that the scope already fetched is not requested
  again, also not after a redirect; the scope then stops with `pagination_loop`.
  The runtime passes `timeout_seconds` and `max_response_bytes` to the transport;
  the transport must enforce the timeout, because a library cannot stop a call
  that is in progress. For the same reason it cannot stop an adapter call that
  never returns.
- **Credentials.** `credentials` must match the declared ids exactly. The
  transport gets a read-only map with only the credentials of the most-specific
  matching destination being called, checked again on each redirect hop. A
  destination with no
  `credential_ids` gets none. The adapter
  never gets credentials. A URL that contains a credential value is refused
  before the request. An observation that contains a credential value is
  rejected, also when a number has its digits or equals it. A decision reference
  that contains one makes the permit a denial. Receipts and failures do not
  contain credential values. These checks also decode percent-encoding (and `+`
  as a space) for up to four rounds. Text that still decodes after four rounds is
  treated as if it holds a credential.
- **Parsing.** Bytes go through the bounded parser in
  `src/security/input_controls.py` (byte, depth and node limits, no duplicate
  keys, no NaN, exact decimals). Source text is data. It cannot change the
  manifest, the rights request or any review or release state, because the
  runtime holds none of these and the adapter gets copies and a frozen scope view.
- **Candidates only.** An item must have exactly `subject`, `field_path` and
  `value`. The field must be declared in the scope. The value must be text,
  integer, boolean or a finite decimal. The limits of the bounded parser apply:
  at most 64 digits, an exponent of at most 308, and valid Unicode text without
  NUL. Text has at most 10,000 characters. Null, floats and nested values are
  rejected, so an unknown stays unknown. An item that cannot be read is rejected
  as `observation_shape_invalid`, and the run continues. The result is a frozen
  `CandidateObservation` whose `state` is always `candidate`. It has no publish,
  approve or promote operation.
- **Receipts.** Each transport call makes a `RequestReceipt`: receipt id, run
  id, sequence, scope, URL, time, outcome, HTTP status, SHA-256 of the body,
  byte length, rights decision references, connector and parser versions, and
  `synthetic: true`. The SHA-256 is `None` when the transport fails or when the
  body is larger than `max_response_bytes`. The byte length of a body that is too
  large is still recorded. Request headers are not recorded. A hash identifies
  bytes; it does not establish reuse rights.
- **Failures.** Failures are fixed codes with a scope id and item index. They
  never include source text or exception messages.

## Not in scope

- A real source, a real transport, live retrieval or rate-limit evidence
  (CP-04.02, after D-009 and an accepted source decision).
- Durable jobs, checkpoints, retries and replay (CP-04.04; see PR #112).
- Manual and repository handoff intake (CP-04.03; see PR #136 for CP-02.02).
- Normalization, review and publication.

## Limits

Passing tests shows the synthetic conformance suite passes. It does not verify
a real source's terms, a deployed runtime, credential custody or independent
review.
