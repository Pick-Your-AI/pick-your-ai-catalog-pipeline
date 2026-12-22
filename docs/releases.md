# Release promotion (CP-10.02 draft)

Status: proposal. Everything here is synthetic. It is a rehearsal of the order of steps. It is not a publisher, a signer or a deployed service.

## Order of steps

1. Check the promotion packet. The requester cannot be an approver. Revoked candidates are refused. A retry of the current candidate returns `already_current`. An older sequence is refused.
2. Check the expected current release. If it differs from the real one, refuse with `stale_pointer`.
3. Check the manifest hash and verify the signature. This is before any upload.
4. Check that the objects match the manifest exactly (names, sizes and hashes).
5. Check approvers and rights now, at promotion time.
6. Upload the immutable objects, then the manifest and signature.
7. Switch one conditional pointer. The store checks the expected pointer and candidate revocation in the same locked operation.

Verification and upload use the same captured packet and artifact inputs. The new release becomes discoverable when the pointer moves. If an upload fails, the candidate is revoked during upload, or another promotion wins the race, this attempt leaves the pointer unchanged. `read_current` returns data only for an unrevoked candidate with a verified signature and matching hashes. It refuses a revoked current release with a fixed-text error.

## Decisions that stay open

| Item | Status here |
| --- | --- |
| Signer identity, key custody, rotation and verification (D-011) | Open. The module has no default verifier. The caller must give one. The tests use a toy check that is not cryptography. |
| Who may approve a release (CP-08.02) | Not accepted. The caller must give an authority check. |
| Current pointer, alias and public mirror contract (D-012) | Open. The in-memory store is a test double, not a consumer-facing alias. |
| Real rights for a channel | The caller must give a check. A synthetic fixture grant never satisfies a real gate. |

A gate that does not return exactly `True`, or that raises, refuses the promotion.

## Limits

- "promoted" means only that the synthetic store switched its pointer. It is not a release, a rights clearance or a consumer acceptance.
- The promotion draft uses a minimal manifest separate from the CP-10.01 snapshot manifest added in [PR #138](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/138). Binding the two manifests is future work.
- Rollback, withdrawal and retention are CP-10.03.
- No real object store, network call or key is used.

Code: `src/publication/promote/`. Tests: `tests/publication/promotion/`.
