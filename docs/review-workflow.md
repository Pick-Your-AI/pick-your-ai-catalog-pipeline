# Synthetic review queue and scoped decision states

Refs [CP-08.01, issue #38](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/38). This is an **offline, partial** prototype. It is not a deployed review service, an authorized review, a rights decision or a publication gate. Every output is synthetic and carries `satisfies_real_gate: false`.

## What the draft does

`src/review` keeps one **case** per candidate. A case holds the candidate revision, its field values, the SHA-256 digest of its evidence packet and the result of its [quarantine](runbooks/quarantine.md) attempt for that revision. Reviewers append **decisions**. Each decision ([schema](../schemas/review-decision.schema.json)) has:

- a **scope**: `evidence` or `rights`;
- an **outcome**: `approve`, `reject` or `needs_input`;
- the **fields** it covers;
- the exact **candidate revision**, the **digest of the covered field values** and the **evidence packet digest** at the time of the decision.

The case state is derived from the decisions that are still valid. It is never stored.

| State | Meaning |
| --- | --- |
| `needs_input` | The quarantine attempt for this revision is `quarantined`, or a current decision asks for input. |
| `evidence_review` | Some fields have no current evidence approval. |
| `rights_review` | Every field has an evidence approval; some fields have no current rights approval. |
| `needs_resolution` | A current approval and a current rejection overlap on a field in the same scope. |
| `rejected` | A current rejection, with no conflict. |
| `accepted` | Every field has current evidence and rights approvals. Synthetic only; never publication authority. |

## Transition rules

- A review starts only when the quarantine attempt for the same candidate and revision is `needs_independent_review`. A quarantined revision cannot be reviewed.
- Rights decisions need a current evidence approval of every field first.
- The candidate author cannot record a decision on the candidate (accepted boundary D-007).
- An actor of kind `automation` cannot record any decision. Optional enrichment (D-014) is deferred, so this draft gives automation no review role.
- A decision must name the current revision and the current evidence packet digest. A decision for an older revision or another packet is refused as stale.
- A conflict stays visible until a resolution. A resolution is a decision that names the conflicting current decisions and replaces them only on the fields it covers. On every other field a named decision stays current (for example, a decision that approves `spec.name` and `spec.open_weights` and is resolved on `spec.name` alone stays a current approval of `spec.open_weights`). It must name both decisions of every conflict pair it touches, and its fields must cover every field that the pair has in common. The resolver must not be a party to any pair that the resolution touches. When one reject conflicts with several approvals (for example A1 approve, R2 reject and A3 approve on one field), a resolution that names the reject touches every one of those pairs. So it must name every pair (A1, R2 and A3), and only an independent reviewer, who recorded none of these decisions, can resolve the case. The same applies to one approval that conflicts with several rejects. A resolution names at most 16 decisions, so a conflict group with more than 16 decisions cannot be resolved in this draft. The replaced decisions stay in the case history.
- A resolution lists each decision ID once, including when the same decision is part of several conflict pairs.
- A replaced field stays replaced. It does not become current again for that decision when the resolution later lapses (for example, after an edit to another field).
- `decision_document` reports `active_fields` (fields still current), their digest `active_fields_sha256` and `superseded_fields`. A synthetic receipt binds to the active fields and their digest, not to the original field set.

## Edits and stale approvals

A new revision needs a new quarantine attempt with a strictly higher revision. All earlier decisions stay in the case history.

- An **approval** stays valid only while the digest of the fields it covers is unchanged and the evidence packet digest is unchanged. An edit to one field invalidates only the approvals that cover that field. A type-only change (for example `1` to `true`) is a change.
- A new evidence packet invalidates every approval. Restoring earlier field values or an earlier evidence packet requires fresh approval for every decision that lapsed.
- A **rejection** or **needs-input** decision applies only to its exact revision. Any correction (a new revision) clears it, also when the correction does not change the fields that the decision names. This is intentional: the reviewer must look at the new revision again. Approvals are different: they lapse only when their covered fields or the evidence packet change. An approval lapses as a whole when any field in its original `fields` changes, including a field that a resolution has already superseded. Its remaining active fields then need a fresh approval.

`packet_view` shows the exact field diff against the previous revision, the evidence packet digest, the current, stale and fully superseded decision identities, a per-decision map of superseded fields (`superseded_fields`) and the open conflicts. `queue` returns one plain row per case (identity, revision, state, stale decision count, open conflict count), ordered by state. These are data structures for a future accessible interface, not the interface.

## Fit with the synthetic provenance ledger

`ledger_review_trace(case, decision_id)` returns `{"state": "synthetic_review_receipt", "receipt_id": ...}` for a current approval and `{"state": "unreviewed"}` otherwise. The receipt identity is derived from both the case and the decision (`urn:pya:synthetic:review-receipt:<sha256>`), and decision IDs are at most 159 characters to match the identifier limit in the CP-06.01 synthetic claim ledger from [PR #132](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/132).

## Limits

- **No authentication or authorization.** An actor identity and kind are caller-supplied data. Real reviewer identities, team permissions, delegated authority and revocation belong to CP-08.02 and CP-13.01. A role string never grants authority.
- **No durable storage.** A caller can build a `Case` object directly with forged decisions. The functions check the inputs they receive, but in-memory immutability is not an audit chain. Decision events must go to a tamper-evident store (CP-06.04) before any real use.
- **No source content.** Field values are bounded scalars (string, integer, boolean or null). The evidence packet is a digest only; reproducing the packet is CP-06.03.
- Bounds: 256 fields per candidate, 512 decisions per case, 16 resolved decisions per resolution, field paths of at most 8 segments.
- Prerequisites CP-07.02, CP-06.03 and CP-01.02 are not accepted. This draft adds no v0.1 record field and changes no decision status.

Run the tests from the repository root:

```sh
python -m unittest discover -s tests/review -t . -v
python -m unittest discover -s tests -v
```

**Still required to complete #38:** accepted prerequisites (CP-07.02, CP-06.03, CP-01.02); real reviewer identity and authority (CP-08.02); durable, tamper-evident decision storage; an accessible maintainer interface (T2.S2); owner review of the state names and transition rules; independent GitHub approval. Keep issue #38 open if this slice merges.
