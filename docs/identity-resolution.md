# Reversible entity resolution (CP-05.02 draft)

Status: synthetic offline draft. Not a deployed resolver. It does not use real
catalog data. A synthetic decision is not an independent review.

- `schemas/resolution-decision.schema.json`: one merge, split or undo decision.
- `src/identity/resolution/`: `propose` (matching) and `Resolution` (decision chain).
- `tests/identity/resolution/`: tests, including false-positive cases.

## Matching proposes only

`propose` checks, in order: exact artifact hash, scoped external ID (same scheme
and value), then label text. Each proposal lists reasons, evidence and collision
notes, and is `exact` or `low`. Every proposal needs a recorded decision.
Different kinds never match (family, release and offering stay apart). A fork
never matches its original. A route, region, version or artifact hash difference is noted as a collision.

## Decisions are append-only

A merge points an alias ID at a survivor. A split removes that pointer. An undo
reverses one earlier decision. Nothing is deleted or edited: old IDs stay valid
and resolve to the survivor. `resolve(id, upto=n)` replays chain position `n`,
so a saved build pin gives the same answer as before.
A pin must be a real chain position (`0` to the chain length); any other value
is rejected. A split, or an undo of a merge, is rejected while another alias
still resolves through that alias; undo the outer link first. An undo of a split
gets the same loop and already-merged checks as a merge and is rejected once a
later decision supersedes that split, and an undo of a
merge only removes the redirect created by that specific decision. Claims are not rewritten;
`claims_for` finds claims by resolving their owner. A decision that fails
validation changes nothing, so no claim is orphaned.

## Limits

- Identity key rules come from #141 (CP-05.01) and claim provenance from #132
  (CP-06.01). This PR uses opaque synthetic IDs and does not import them.
  It should merge after or with both. Compatible with their ID format.
- Matching is exact-key only; there is no fuzzy scoring or calibrated confidence.
- No durable store, no consumer notice and no real review gate (D-010 is open).
- Redirect semantics for public consumers are not decided [gap].
