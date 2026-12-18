<!-- showcase:banner:start -->
<p align="center">
  <img src="docs/images/banner.png" alt="pick-your-ai-catalog-pipeline by Pick Your AI" width="100%">
</p>
<!-- showcase:banner:end -->

<!-- showcase:nav:start -->
**Pick Your AI** · [All repositories](https://github.com/Pick-Your-AI) · [Docs](docs/) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
<!-- showcase:nav:end -->

<div align="center">

# Pick Your AI — Catalog Pipeline

<!-- showcase:badges:start -->
![Language Python](https://img.shields.io/badge/language-Python-115E59)
![Type Workspace](https://img.shields.io/badge/type-Workspace-0F766E)
![License MIT](https://img.shields.io/badge/license-MIT-115E59)
[![CI](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/actions/workflows/reconcile-issue-graph.yml/badge.svg)](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/actions/workflows/reconcile-issue-graph.yml)
<!-- showcase:badges:end -->

<!-- showcase:tagline:start -->
**Build shared AI research catalog ingestion, source governance, provenance, compatibility checks and synthetic snapshots.**
<!-- showcase:tagline:end -->

</div>

---

## About

Shared ingestion, source governance, normalization, evidence review, catalog publication, freshness, and consumer delivery for the Pick Your AI research ecosystem.

> [!NOTE]
> **Status: synthetic prototypes and offline validation only (no production ingestion, catalog release, or hosted service deployed).** All records under [`examples/`](examples/) and fixtures under `tests/` are explicitly **synthetic** and unsuitable for real catalog publication. Passing local checks does not fetch source terms, verify empirical claims, approve rights, or establish consumer acceptance.

- **GitHub Project:** [Pick Your AI — Development — Catalog Pipeline (#8)](https://github.com/orgs/Pick-Your-AI/projects/8)
- **Implementation program:** [catalog pipeline #1](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/1) (native child of [research #509, G04](https://github.com/Pick-Your-AI/pick-your-ai-research/issues/509))
- **Repository entry points:** [INDEX.md](INDEX.md) · [GLOSSARY.md](GLOSSARY.md) · [ROADMAP.md](ROADMAP.md) · [llms.txt](llms.txt) · [schemas/README.md](schemas/README.md)

## Install

Clone the repository and install the pinned validation dependencies (Python 3.12):

```bash
git clone https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline.git
cd pick-your-ai-catalog-pipeline
python -m pip install -r requirements-validation.txt
```

## Quick Start

Use Python 3.12 from the repository root:

```bash
python -m pip install -r requirements-validation.txt
python scripts/validate_plan.py
python scripts/validate_examples.py
python scripts/render_docs.py --check
python -m unittest discover -s tests -v
```

To regenerate planning documentation after an intentional plan change:

```bash
python scripts/render_docs.py
```

These commands verify local schema, plan, agent entry-point (`scripts/check_agent_entry_points.py`), and synthetic pipeline logic. Report actual results and any unexecuted checks; do not infer production readiness from local validation.

## Usage

### Pipeline Data Flow (Synthetic Prototype)

```mermaid
flowchart LR
  A["Intake & Handoff Mapping<br/>(src/intake, CP-02.02)"] --> B["Entity Resolution & Admission<br/>(src/identity, src/validation)"]
  B --> C["Provenance Ledger & Rights<br/>(src/evidence, src/policy)"]
  C --> D["Freshness & Quarantine<br/>(src/freshness, src/quarantine)"]
  D --> E["Deterministic Snapshot & Promotion<br/>(src/publication, CP-10.01/02)"]
  E --> F["Artifact Index & Compatibility Matrix<br/>(src/delivery, src/consumer_compatibility)"]
```

### Implemented Synthetic Modules (`src/`)

| Module | Scope (synthetic prototypes and offline checks) |
| --- | --- |
| `src/intake/` | Exact-byte research handoff verification (`CP-02.02`, `handoff_mapping.py`) |
| `src/identity/` & `src/validation/` | Reversible entity resolution (`CP-05.02`), entity lifecycle (`CP-05.04`), strict admission (`CP-07.01`) |
| `src/evidence/` & `src/audit/` | Field-level claim provenance ledger (`CP-06.01`), evidence receipt checks (`CP-06.03`), append-only audit chain |
| `src/policy/` & `src/quarantine/` | Rights-change stop-publication controls (`CP-03.04`), quarantine handling classes (`CP-07.02`) |
| `src/freshness/`, `src/changes/`, `src/reconciliation/` | Freshness checks, source-change classification, evidence-link response and retry classification |
| `src/publication/` & `src/delivery/` | Deterministic snapshot builds (`CP-10.01`), atomic release promotion (`CP-10.02`), delivery artifact index (`CP-10.04`) |
| `src/consumer_compatibility/`, `src/measurements/`, `src/metrics/` | Consumer compatibility matrix (`CP-12.04`), comparison eligibility (`CP-09.04`), synthetic coverage ledger |
| `src/security/` & `src/environments/` | Input controls, synthetic service roles and grants (`CP-13.01`), environment configuration checks (`CP-14.02`) |

### Key Documentation

- [Charter](docs/charter.md) · [Architecture](docs/ARCHITECTURE.md) · [Delivery plan](docs/DELIVERY_PLAN.md) · [Dependencies](docs/DEPENDENCIES.md)
- [Research handoffs](docs/RESEARCH_HANDOFFS.md) · [Governance](docs/GOVERNANCE.md) · [Operations](docs/OPERATIONS.md) · [Project setup](docs/PROJECT_SETUP.md)
- [Provenance ledger](docs/provenance-ledger.md) · [Deployment decision packet (`CP-01.04`)](docs/deployment-decision-packet.md) · [Agent-data inventory](docs/agent-data.md)
- [Threat model](docs/security/threat-model.md) · [Quarantine runbook](docs/runbooks/quarantine.md) · [Source outage runbook](docs/runbooks/source-outage.md) · [CES 2027 source qualification](docs/pilots/ces-2027-source-qualification.md)
- Machine-readable planning sources: [`planning/project-backlog.json`](planning/project-backlog.json), [`planning/decision-register.json`](planning/decision-register.json), [`planning/release-manifest.json`](planning/release-manifest.json), [`planning/coverage-matrix.json`](planning/coverage-matrix.json) (generated docs are projections; live GitHub state requires independent readback).

## Notes

### Purpose

Turn permitted, attributable research inputs into versioned, reviewable records and reproducible consumer releases across the Pick Your AI research ecosystem: models and providers, hosted offerings, hardware and runtimes, datasets and evaluations, applications and services, agents and integrations, papers and methods, organizations, use cases, trust attributes, and conditioned cost evidence.

The system preserves the distinction between an observation, a normalized claim, a reviewed finding, a source-use decision, an eligible publication, and a consumer's accepted delivery. Unknowns remain explicit. A valid schema or merged research proposal does not by itself establish truth, legal permission, freshness, or production readiness.

### Boundaries

| Responsibility | Canonical location |
| --- | --- |
| Research methods, accepted evidence/source policy, T0–T6 decisions, frozen builder v1 contracts | [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research) |
| Shared acquisition, normalization, provenance, review gates, immutable releases, correction and delivery machinery | This repository |
| Public browsing, reference pages, search/filter UI, editorial presentation, accessibility and SEO | [pick-your-ai-website](https://github.com/Pick-Your-AI/pick-your-ai-website) |
| Native Apple and Android experiences and client receiving tests | [pick-your-ai-apple](https://github.com/Pick-Your-AI/pick-your-ai-apple), [pick-your-ai-android](https://github.com/Pick-Your-AI/pick-your-ai-android) |
| Contributor recognition | [pick-your-ai-leaderboard](https://github.com/Pick-Your-AI/pick-your-ai-leaderboard) |
| Funding and sustainability research | [pick-your-ai-sustainability](https://github.com/Pick-Your-AI/pick-your-ai-sustainability) |

The new catalog contract is a separately versioned draft. It must not modify the research repository's frozen `contracts/v1/` bytes or silently extend its 29 builder kinds. Builder compatibility is delivered through reviewed projections and versioned handoffs. The [shared service baseline](https://github.com/Pick-Your-AI/pick-your-ai-android/blob/main/docs/SERVICE_BASELINE.md) places the future builder API in the website's `services/planner-api` lane; this pipeline supplies qualified immutable artifacts to that service rather than creating a second user-build, evaluation, authentication, or cost-estimation backend.

### Data and Publication

All initial files under [`examples/`](examples/) are explicitly **synthetic** and unsuitable for real catalog publication. The initial release manifest preserves that boundary, and no current research proposal is automatically imported as cleared product data. The research [publication eligibility handoff](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/main/docs/PUBLICATION_ELIGIBILITY_HANDOFF.md) establishes no blanket permission for existing catalog or pricebook artifacts; retrieval, internal use, commercial display, and redistribution require separate source/material/use decisions, and mixed-source records cannot inherit their most permissive source's rights.

### Dated Bootstrap Receipts

- **2026-10-23 13:45:25 UTC:** Foundation, bounded issue-graph workflow, and governance inputs published in `Pick-Your-AI/pick-your-ai-catalog-pipeline` (repository ID `1430404474`), with 81 canonical issues (81 native types, 80 internal parent links, 135 prerequisite links), [Project #8](https://github.com/orgs/Pick-Your-AI/projects/8) (11 fields, 81 members, 891 values, 8 views), four team grants, and four active governance rules verified; see [BOOTSTRAP_STATUS.md](docs/BOOTSTRAP_STATUS.md) and [execution-receipt.json](planning/execution-receipt.json).
- **2026-11-22 addendum:** The eight-file status/configuration checkpoint published through [PR #82](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/82) (`d2052182a6b827cefd7080ff2e6415926be9dbb8`). Canonical issue [#5](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/5) and broader program, Project, rights, consumer-receiving, operational, and production criteria remain separate and unaccepted.

### Contribute

Read [CONTRIBUTING.md](CONTRIBUTING.md), [AGENTS.md](AGENTS.md), and the [organization contribution policy](https://github.com/Pick-Your-AI/.github/blob/main/CONTRIBUTING.md). Use native GitHub Assignees for actual ownership; historical research owner lists do not assign new implementation work. Report security-sensitive problems through [SECURITY.md](SECURITY.md).

### Contributor routing

For a blocked decision, use [the repository routing procedure](CONTRIBUTING.md#routing-decisions).
Start with the existing issue and its accepted owner; preserve its scope and evidence requirements.

## License

Original code and documentation are licensed under the [MIT License](LICENSE), following the research repository. Third-party materials and derived datasets retain their own rights and notices.
