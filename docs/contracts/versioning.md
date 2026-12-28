# Contract versioning and migration (draft, synthetic)

Work item: CP-02.03. This is a draft. It is not an accepted contract. It does not change the frozen builder `contracts/v1/` import. Everything here is synthetic and offline.

## Compatibility classes

| Class | Meaning | Migration needed |
| --- | --- | --- |
| `additive_pipeline` | A pipeline-only addition. Old readers keep working. | No |
| `breaking_shared_wire` | A change to a wire shape that other repositories read. | Yes, with a receiving-consumer acceptance |

A manifest (`schemas/contract-manifest.schema.json`) lists each version, how it is read, each change and each migration.

## Dispatch

| Version status | Result |
| --- | --- |
| `supported` | read |
| `deprecated` | read, and report that it is deprecated |
| `retired` | reject |
| not listed | reject |

An invalid manifest rejects every version. A `frozen` version is never the target of a migration.

## Migration packets

`src/contracts/migration.py` migrates one record from one version to the next listed version.

- It keeps the original bytes and their SHA-256 in the packet.
- It only renames or drops fields. It never adds a field, so no default can be injected.
- A dropped field is kept in the packet.
- Ids must stay equal. A rename of an id key is refused.
- Floats are refused. Large integers and numeric strings stay exact.
- The packet records the contract id, manifest id, migration id, transform version and consumer acceptance reference.
- A migration that drops a field cannot be marked reversible.
- A failed migration raises an error and leaves the old active state unchanged.
- `rollback` returns the original bytes and checks their hash.

## Limits

- A migration needs `consumer_acceptance.status` of `accepted`. A synthetic acceptance only exercises the code. It does not stand for a real receiving-owner acceptance.
- A synthetic manifest is refused when `production` is true.
- No real version, migration or consumer exists yet. [gap] The real version list, the real migrations and the receiving-consumer acceptances need the owners named in the issue.
- This work depends on CP-02.02. PR #136 has merged; the CP-02.02 prerequisite (#9) is still open. This work uses no code from that PR.
