# Consumer compatibility and support policy — synthetic draft CP-12.04

This is a **proposed offline contract only**. It is partial work for [#61](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/61). It is not an accepted support policy, a receiving decision, a release transition, a rights grant or a deployed service. Frozen builder v1 is unchanged. The required predecessors CP-12.02 (#59), CP-12.03 (#60) and CP-02.03 are not accepted. Keep #61 open.

## What the draft matrix records

`schemas/consumer-compatibility.schema.json` describes one compatibility matrix:

- **Releases.** Each release has a synthetic ID, a contract version, the fields it supplies, the fields every reader must understand (`mandatory_fields`) and the allowed values of each enumerated field.
- **Consumer versions.** Each row is one website, Apple or Android version. It lists the contract versions it accepts, the fields it can read, the fields it needs, and the enumerated values it knows.
- **Receiving evidence.** The only evidence kind is `synthetic_rehearsal`. `receiving_acceptance` can only be `unknown`, with a reason. There is no field for an owner receipt, an approval or an all-client support flag.
- **Unsupported paths.** Each entry names a consumer, a field path and a reason. `owner_decision` can only be `unknown`.
- **Publication channel.** `status` is always `awaiting_decision` and points to decision D-012. This draft does not choose between authenticated v1 reads, a public mirror or a new version for current aliases.

The draft now uses the path specified by #61. Local schema registries should replace the old v0.1 location with `https://example.invalid/pick-your-ai/schemas/consumer-compatibility.schema.json`. The matrix payload version and the release versions it describes are unchanged.

The fixture is `tests/consumers/version-lifecycle/fixtures/synthetic-compatibility-matrix.json`. It is synthetic. It stays under `tests/` so that it does not change the example registry in `scripts/validate_examples.py`. The binding of a release to exact manifest and artifact bytes belongs to the CP-12.01 consumer packet ([#58](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/58)), not to this matrix.

## Outcomes

`src/consumer_compatibility.assess_cell` gives one outcome for one release and one consumer version:

| Outcome | Meaning |
| --- | --- |
| `incompatible` | The consumer does not accept the contract version, cannot read a mandatory release field, needs a field the release does not supply, or does not know a value of an enumerated field that it reads. |
| `declared_compatible_unverified` | The declarations match. No receiving evidence exists for this release. |
| `declared_compatible_rehearsal_only` | The declarations match and a synthetic rehearsal exists. This is still not support. |

No outcome means "supported". An enumerated field that the consumer does not read and that is not mandatory does not change the outcome. Synthetic rehearsal evidence never hides an incompatibility.

`all_client_support_claim` always returns `claim_permitted: false` in this draft. It gives a reason for each of website, Apple and Android: a missing consumer row, no declared compatible version, and no accepted receiving receipt.

## Rules the draft enforces

1. A release cannot claim support for all clients without an accepted receiving receipt from each client. The draft has no way to record such a receipt, so the claim is always denied.
2. A consumer must not silently accept a new enumerated value or a new mandatory field. Either one makes the cell `incompatible`.
3. A release that drops a field a consumer needs is `incompatible` for that consumer.
4. Malformed or inconsistent input fails closed. The loader rejects non-UTF-8 bytes, duplicate keys, fractional, exponent and non-finite numbers, input over 131072 bytes, more than 32 nested levels or 10000 values, unknown fields, non-synthetic identities, and internal contradictions (for example, a mandatory field that is not a release field, or evidence for an unknown release). Error messages are fixed text and do not copy input.

## Lifecycle policy: proposals and gaps

These items need decisions by the real owners. The draft does not set them.

| Topic | Proposal | Open item |
| --- | --- | --- |
| Adoption order for a breaking change | Each consumer that reads a changed field gets a compatible version before the release is offered to it. | Order between website, Apple and Android: [gap] |
| Migration notice | Announce a breaking change through the CP-11.04 change feed (`release_available` or `correction`) before release. | Notice length: [gap] |
| Support window for an older consumer version | Keep serving the last release that the version can read while the window is open. | Window length: [gap] |
| Emergency revocation | Use the CP-11.04 `mandatory_withdrawal` event. A withdrawn version is not restored by a later release. | Who can approve a revocation: [gap] |
| Pinned historical builds | Keep the pinned snapshot, pricebook, ruleset and dependency graph for a saved build, subject to active rights constraints. A newer release does not expire a saved build. | Retention when rights are withdrawn: [gap] |
| Supported fallback | An `incompatible` consumer keeps its last accepted release and shows that newer data is not available. | Fallback text and behavior per platform: [gap] |
| Publication channel | None chosen. | D-012 (awaiting decision) |

## Receiving lanes

Consumer work stays in the consumer repositories. This repository does not implement website, Apple or Android behavior.

- Website: [DATA_INTEGRATION.md](https://github.com/Pick-Your-AI/pick-your-ai-website/blob/main/docs/DATA_INTEGRATION.md) and website issue #15. This draft does not review or depend on website PR #343. It does not change the website CES demo (#359).
- Apple: [REPOSITORY_SCOPE.md](https://github.com/Pick-Your-AI/pick-your-ai-apple/blob/main/docs/REPOSITORY_SCOPE.md).
- Android: [CONTRACT_REVISION_HANDOFF.md](https://github.com/Pick-Your-AI/pick-your-ai-android/blob/main/docs/CONTRACT_REVISION_HANDOFF.md).
- Version changes: research [#40](https://github.com/Pick-Your-AI/pick-your-ai-research/issues/40) governance.

## Offline verification

Run `python -m unittest discover -s tests/consumers/version-lifecycle -t . -v` or the full suite with `python -m unittest discover -s tests -v`. The tests cover staggered releases across old and new consumer versions, new enumerated values, new mandatory fields, dropped required fields, unaccepted contract versions, the always-denied all-client claim, and malformed input. A pass is not client execution, receiving acceptance, rights clearance or production readiness.

## Still required for #61

- Accepted outcomes for CP-12.02, CP-12.03 and CP-02.03.
- Real per-client receiving decisions at exact versions and hashes, and a field to record them that the owners accept.
- Owner decisions for every [gap] above and for D-012.
- Mixed-client tests at real consumer boundaries, run by the consumer owners.
- Independent review of this proposal.
