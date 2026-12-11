# Service roles and least privilege — synthetic draft CP-13.01

This is a **proposed offline model only**. It is not an identity provider, a secret store, a deployed permission system or an accepted security review. Partial implementation of [#63](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/63).

## Roles

`schemas/service-role.schema.json` fixes five roles: connector, scheduler, reviewer, signer and delivery. `src/security/authorization.py` holds the draft policy.

| Role | Allowed actions |
| --- | --- |
| connector | `observation.write`, `secret.use` (only for its bound adapter and environment) |
| scheduler | `job.enqueue` |
| reviewer | `review.decide`, `restricted_observation.read` |
| signer | `release.sign` (role only; key custody is not modeled) |
| delivery | `artifact.read_public` |

Anything not listed is denied. No role can hold `release.publish` or `research_authority.write`: the schema does not list them, and the code denies them even if a caller asks. So ingestion cannot publish or edit research authority, and the delivery role cannot read restricted observations.

## Grants, expiry, rotation, revocation

A grant binds one principal to one role in one environment (`synthetic-local` or `synthetic-ci`), with an issue time and an expiry. The policy sets a maximum lifetime (default 3600 seconds, at most 86400). A connector grant must name one adapter; other roles must not. A `secret.use` request must name the same adapter and environment as the grant. Expired, revoked, unknown or wrong-environment grants are denied.

One principal cannot hold two incompatible roles (for example connector with reviewer, or reviewer with signer). `rotate` accepts a new grant only when principal, role, environment and adapter are unchanged and the grant ID is new. The principal ID stays the same, so audit records keyed by principal stay continuous. Rotation touches no release.

`redact` returns a copy of telemetry with sensitive keys (authorization, cookie, token, secret, password, API key, signature, credential), bearer text and signed URLs masked. It is a draft filter for fixtures, not proof that real telemetry is safe. Errors never contain submitted values.

## Not decided here

- D-010 (worker runtime) and D-011 (signing and release custody) stay "Awaiting decision". No key, workload identity provider or secret manager is chosen. The signer role is a name and a permission only.
- CP-01.02 (role and independent-review definitions) and CP-01.04 (deployment decision) are not accepted. Real people, teams and assignments are out of scope. Human access stays team-based as in CONTRIBUTING.md.
- All identifiers are synthetic. No secret belongs in Git, artifacts or logs. Rotation with real credentials, real revocation and an independent security review remain absent. Issue #63 stays open.

## Offline verification

Run `python -m unittest discover -s tests/security/authorization -v`, or the full suite with `python -m unittest discover -s tests -v`. Passing tests are not evidence of a deployed control.
