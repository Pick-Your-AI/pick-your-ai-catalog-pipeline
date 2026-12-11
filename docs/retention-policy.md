# Retention and acquisition policy (draft, synthetic)

Work item: CP-03.02. This is a draft for offline code. It is not a real retention schedule and grants no source right. Every rule in tests is synthetic.

## Gate order

`src/policy/acquisition_gate/` checks a request in this order. The first failure denies it and no outbound call is made.

1. The request has the exact fields, an `https` URL, no user name or password, no query and no fragment.
2. A rule exists for the source and material, and a synthetic rule is not used for a production request.
3. The URL path has no `.` or `..` segment and no backslash, also in percent-encoded form. A backslash is out of scope because some servers treat it as a path separator. The URL is inside the rule's exact URL prefixes and the data category matches. The checked URL is the URL passed to `fetch`.
4. The request is not credentialed. Credentialed account access is denied until a rule can state it. [gap]
5. The source-use decision allows `retrieve`. An error from the decision check is a denial.
6. If the request asks to store: the rule names a storage class, an access role and a positive retention time, and the decision allows `store`.
7. The rule's request limit for the window has room.

After the gate sends a request, a `fetch` error gives a denial with the fixed code `fetch_failed`. A sink error gives a denial with the fixed code `store_failed` and no evidence, and the gate tries to delete the key. The exception text is not logged. A failed attempt still counts as an outbound call and uses its request-limit slot, because it may have reached the source.

## Storage and logs

- Raw bytes go to an injected sink with the storage class, access role and expiry. They never go to Git or to a log.
- The log keeps fixed codes, source id and material id only. It has no body, header, credential, query string or full URL.
- `purge_expired` deletes evidence at or after its expiry.
- Queued work is checked again when it runs. `cancel_source` drops queued work for a source whose decision changed.

## Limits

- The decision check is injected. It fits the CP-03.01 evaluator (draft PR #135) through `functools.partial`. This change does not import it. CP-03.02 should not be accepted before CP-03.01.
- Attribution and cache flags are recorded with the evidence and passed to the sink. The gate does not enforce them, and a sink must not treat them as a grant. Enforcing them on later reads and releases belongs to CP-03.03.
- The directory name in the issue is `acquisition-gate`. A hyphen cannot be imported in Python, so the code is in `acquisition_gate`.
- No real retention period, storage location or personal-data rule is set here. [gap] A real source decision must provide them.
