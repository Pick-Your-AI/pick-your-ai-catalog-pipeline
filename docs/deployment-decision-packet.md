# Deployment decision packet (CP-01.04)

**Status: Awaiting decision.** This packet prepares the choices for [CP-01.04 #6](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/6). It changes no decision status in [`planning/decision-register.json`](../planning/decision-register.json). D-010 and D-015 stay "Awaiting decision" until the responsible roles record a real decision with evidence.

This packet does not select a host, order a paid resource, create credentials, or start a production run. It does not change the accepted shared-service placement. It records what is known, what is unknown, and what a decision must contain.

## Inputs

| Input | Revision | What this packet uses |
| --- | --- | --- |
| [Android shared-service baseline](https://github.com/Pick-Your-AI/pick-your-ai-android/blob/4c753bd69f3857d9b15051be86078948e61074ac/docs/SERVICE_BASELINE.md) | `4c753bd` | Selected boundary, PostgreSQL artifact store, cost assumptions and operating gates O1–O6 |
| [Publication eligibility handoff](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/cb9d91155a311a060bf06f3164eb6fef95256739/docs/PUBLICATION_ELIGIBILITY_HANDOFF.md) | `cb9d911` | Source-by-use rows that limit what a pilot may store and publish |
| [Architecture](ARCHITECTURE.md), [operations](OPERATIONS.md) | This repository | Proposed worker design and operating controls |
| [Decision register](../planning/decision-register.json) | This repository | D-004, D-010, D-011, D-012, D-015 |

## Fixed constraints

These are accepted boundaries or existing acceptance criteria. A deployment decision must keep them.

1. The canonical server is one separately deployed TypeScript/Node API with managed PostgreSQL, in website `services/planner-api`. Catalog Pipeline supplies immutable artifacts to it and does not duplicate build storage, authentication, evaluation or cost estimation ([architecture](ARCHITECTURE.md#boundaries-with-existing-services), D-004).
2. PostgreSQL is the first artifact store. It keeps the original bytes and their digest. A separate large-object store needs measured size, rights, custody and restore justification ([CP-01.04](../planning/issues/CP-01.04.md#acceptance-criteria)).
3. No host, paid API, secret provision or production run is implied by the bootstrap ([CP-01.04](../planning/issues/CP-01.04.md#acceptance-criteria), [operations](OPERATIONS.md#current-operating-state)).
4. Frozen v1 reads stay bearer-authenticated. An anonymous channel needs its own accepted contract and rights decision (D-012).
5. Pipeline staging and the canonical service keep separate least-privilege identities, even on the same provider ([architecture](ARCHITECTURE.md#implementation-design)).
6. Contributor CI has no production credentials ([operations](OPERATIONS.md#environments-and-credentials)).

## T1 — Workload and trust boundaries

### Workload assumptions

No real source has been accepted (D-009), so no real volume is measured. The table keeps every unknown visible.

| Quantity | Value | Basis |
| --- | --- | --- |
| Sources in the first release | 2 bounded pilots (one model/provider, one hardware/runtime or tool) | D-009, D-016 |
| Records per pilot source | [gap] | Depends on the D-009 dataset revision and field scope |
| Observation volume per run | [gap] | Not measured; no live acquisition is allowed before D-009 |
| Artifact size per release | [gap] | Not measured; synthetic examples are not representative |
| Review throughput | [gap] | No accepted reviewer; CP-08.01 and CP-08.02 are open |
| Run frequency | [gap] | Source-specific after source terms and rate limits are known ([operations](OPERATIONS.md#scheduling-freshness-and-replay)) |
| Canonical database connections | Maximum 10 per API instance for qualification | Baseline engineering target, not throughput evidence |
| Canonical database storage | 25 GB, review alert at 80% | Baseline engineering target |

A decision must replace each [gap] with a measured value or a bounded estimate labelled as an estimate.

### Trust boundaries

| Data class | Example | Where it may live | Who may read |
| --- | --- | --- | --- |
| Public eligible metadata | Fields with an accepted source-and-use decision | Release artifacts, canonical service publication tables | Consumers within the accepted use scope |
| Restricted observations | Captured fields without display or redistribution permission | Pipeline staging only, under the retention the source allows | Pipeline workers and reviewers |
| Source credentials | API keys for an approved source | Approved secret facility, acquisition identity only | Acquisition worker |
| Publication credentials | Credential to hand off artifacts to planner-api | Approved secret facility, publication identity only | Release step only |
| Audit and review records | Receipts, decisions, correction events | Pipeline staging, with backup | Maintainers and reviewers |
| Synthetic fixtures | `examples/`, `tests/` | Public Git only | Anyone; never a real channel |

## T2 — Options for pipeline-owned choices (D-010)

Only pipeline-owned choices are open: worker runtime, scheduling and staging. The canonical service placement is not open.

| Option | Description | Cost | Main risk |
| --- | --- | --- | --- |
| A. Small worker with the accepted service | Node worker as a scheduled job on the same provider as planner-api. Pipeline staging in its own PostgreSQL schema and role, or its own small database. Controlled handoff into planner-api. | Additional worker and database cost; [gap] no dated quote | Shares the open operating gates O1–O6; capacity not measured |
| B. Manual or CI rehearsal before hosting | Worker runs on demand with no publication credential. It produces candidate artifacts and receipts only. Handoff is a separate reviewed step. | No hosted runtime cost; [gap] confirm current CI usage terms | No shared durable state between runs without a database; not a production runtime |
| C. Independent queue and object store | Separate queue and object-store services. | New paid services; [gap] | Adds cost, custody and restore work without measured need |

Storage: keep artifacts in PostgreSQL as original bytes plus digest. Revisit a separate object store only when measured artifact size, rights, custody and restore needs justify it.

The register's own options are A and C. Option B is a pre-hosting rehearsal path, not a production placement.

## T3 — Prerequisites for an accepted decision

A decision record for D-010 (and later D-015) must name each item below. Repository readiness does not satisfy any of them.

| Prerequisite | The decision record must name |
| --- | --- |
| Pipeline technical maintainer who accepts the decision | The person or role. [gap] |
| Shared-service coordinator for planner-api | The person or role. [gap] |
| Operating owner and recovery custodian (people who accept) | The named people and their written acceptance. See baseline gate O1 |
| Budget authority and spend ceiling | The budget authority, the approved ceiling and the period. The baseline's USD 100–200/month figure is a planning estimate for the canonical service only, not a quote. See baseline gate O2 |
| Provider account, region and approved data categories | The account owner, the region and the approved data categories. See baseline gate O2 |
| Secret provisioning and rotation for source and publication identities | The secret facility, the rotation process and the revocation process. See baseline gate O3 |
| Rollback and restore procedure for pipeline staging | The procedure and the evidence of a restore test. See CP-14.04 |
| Environment separation | How development, test, staging and production are isolated, as `docs/OPERATIONS.md` requires. See CP-14.02 |
| Measured workload values from T1 | The measured values. They need D-009 first |

Current status of D-010, D-015 and the baseline gates is only what [`planning/decision-register.json`](../planning/decision-register.json) records. This table states no status.

Any item that costs money needs explicit approval from the budget authority before anything is ordered.

## Decision record template

When the responsible roles decide, record in `planning/decision-register.json` under D-010 (and D-015 where it applies):

- the selected option and the rejected options with reasons;
- the measured or estimated workload values that replace each [gap];
- the actual approvers in `actual_approvers` and the evidence links in `evidence`;
- the spend ceiling and who approved it;
- the work packages that become Ready.

Then re-render the derived documents and run the repository checks.

## Related work packages

D-010 affects CP-01.04, CP-14.01 and CP-14.02. D-015 affects CP-14.03, CP-14.04 and CP-15.04. D-011 (signing custody) and D-012 (current pointer and public mirror) are separate decisions; this packet does not choose them.
