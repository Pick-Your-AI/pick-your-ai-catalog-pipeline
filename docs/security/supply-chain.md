# Supply Chain, Build Dependency Pinning, and Synthetic Release Integrity (CP-13.03 draft)

Offline, synthetic-only supply-chain controls draft for [issue #65](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/65) (`Refs #65`). It contains **zero real key material**, performs no live signing or package retrieval, and leaves key custody decision `D-011` undecided.

## Components

- **Code:** [`src/security/supply_chain.py`](../../src/security/supply_chain.py)
- **Read-only CI check:** [`.github/workflows/security.yml`](../../.github/workflows/security.yml)
- **Tests:** [`tests/security/release_integrity/test_release_integrity.py`](../../tests/security/release_integrity/test_release_integrity.py)

## Controls enforced in synthetic rehearsal

1. **Exact dependency pinning (`verify_dependency_pins`):** Rejects range operators (`>=`, `~=`), VCS/URL installs (`git+`, `://`), duplicate entries, and missing SHA-256 hashes when a digest manifest is supplied.
2. **SHA-pinned GitHub Actions (`verify_workflow_action_pins`):** Requires 40-character hexadecimal commit SHAs on every `uses:` directive, matching the existing repository policy in `.github/workflows/validate.yml`.
3. **Provenance & role separation (`verify_release_provenance`):** Requires distinct synthetic `builder_id`, `signer_id`, and `reviewer_id`, exact artifact SHA-256 verification, `synthetic: True` / `production_eligible: False`, and rejects any key registry entry carrying secret/private key material.
4. **Compromise & rotation drill (`evaluate_key_compromise_drill`):** Marks synthetic releases signed by `compromised`, `revoked`, or `rotated` synthetic keys as invalidated and requiring re-signing under a new active key.

## Open gates (keep #65 open)

- Required upstream acceptances: `CP-13.01` (#63) and `CP-10.01` (#48).
- Key custody, rotation authority, and hardware/KMS ownership (`D-011`) remain open owner decisions.
