# Entity lifecycle and relationships (synthetic CP-05.04 draft)

Offline, synthetic draft for issue #26. It is not an accepted pipeline contract, a deployed graph or a rights decision. The event schema is `schemas/entity-event.schema.json`; code is in `src/identity/lifecycle/`; tests are in `tests/identity/lifecycle/`. Entity IDs are opaque `synthetic:*` strings, so this slice does not depend on the identity keys in #141. Merge order is free; wire the two together after both merge. Frozen builder v1 is unchanged.

## Events

`entity_registered`, `relation_added`, `relation_ended`, `lifecycle_changed`. An edge is bound to the revision of each end, to at least one evidence ID, and to an effective date. Ending an edge keeps it in history.

## Relation rules

Each relation type fixes the allowed kind at each end, the maximum outgoing edges per entity, and whether cycles are forbidden. Dangling ends, wrong kinds, revision mismatch, duplicate edges, multiplicity overflow and cycles reject the whole batch. A batch is atomic: one bad event leaves the graph unchanged. Error text is fixed and never contains submitted values.

## States and their effects

| State | Public content | Public history | Tombstone | New relations | Dependents |
| --- | --- | --- | --- | --- | --- |
| active | yes | yes | no | yes | none |
| deprecated | yes | yes | no | no | flag for review |
| unavailable | no | yes | no | no | flag for review |
| removed | no | yes | yes | no | block until reviewed |
| rights_withdrawn | no | no | yes | no | block until reviewed |

Only `unavailable` can return to `active`. `rights_withdrawn` is final. Lifecycle transitions must be dated on or after the entity's previous transition date; an earlier effective date rejects the whole batch. Each applied event keeps validated history in `events`, including `entity_id` and prior lifecycle details before state transitions. A tombstone returns only the entity ID, state, reason code, date, whether a replacement is known, and the replacement ID if that replacement is still available. A replacement must exist, have the same kind and not form a cycle.

`impact()` traces the offers, benchmarks, builds and exports that depend on an entity through active edges.

## Limits

The relation table is a small synthetic sample. Real relation types need CP-02.04 and accepted owner review. Source deletion is modeled as an event, not detected. No state here releases, hides or deletes real data. Keep issue #26 open if this slice merges.
