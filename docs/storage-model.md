# Synthetic Durable Metadata and Artifact Storage Model (CP-14.01 draft)

Offline, synthetic-only storage draft for [issue #68](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/68) (`Refs #68`). It is not a deployed database, cloud object store, backup service, or source-use grant.

## Scope and implementation

- **Code:** [`src/storage/__init__.py`](../src/storage/__init__.py) (`SyntheticCatalogStore`)
- **Tests:** [`tests/storage/test_storage.py`](../tests/storage/test_storage.py)

## Tier separation

| Tier | Allowed synthetic roles | Staging & committed directory | Backup / export boundary |
| --- | --- | --- | --- |
| `restricted_observation` | `reviewer` only | `staging/restricted_observation/`, `committed/restricted_observation/` | Isolated restricted backup tier; never exposed to `delivery` or `operator` roles. |
| `public_artifact` | `reviewer`, `delivery`, `operator` | `staging/public_artifact/`, `committed/public_artifact/` | Separate artifact tier; `public_export` remains `False` until source-rights and release gates pass. |

## Transaction and integrity invariants

1. **Atomic staging & promotion:** `stage_artifact` writes blobs via temporary file + `fsync` + `os.replace` and records metadata inside `BEGIN IMMEDIATE` SQLite transactions. `commit_staging` verifies the staged byte length and SHA-256 digest before promoting to `committed/`. `abort_staging` transitions staged entries to `aborted` without affecting committed revisions.
2. **Handoff receipt binding:** `record_handoff_receipt` requires an already `committed` artifact revision whose stored SHA-256 matches `artifact_sha256` exactly.
3. **Metadata-only vs full readback:** `verify_metadata_snapshot` validates stored metadata identity without opening raw bytes and returns `content_verified: False`. `read_committed` enforces tier role authorization and verifies the stored SHA-256 against the on-disk bytes.
4. **Fixed categorical errors:** `StorageError` never interpolates caller payloads, IDs, or file contents into error strings.

## Open gates (keep #68 open)

- Required upstream acceptances: `CP-01.04` (#6), `CP-06.01` (#28), `CP-13.01` (#63).
- Storage/pointer architecture decision `D-012` and operating-owner acceptance `D-015` remain undecided.
- Real database/object-storage provisioning, live backup custody, and consumer handoff acceptance remain out of scope for this offline draft.
