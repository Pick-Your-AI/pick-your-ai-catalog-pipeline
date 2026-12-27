# Source-and-use decision registry (CP-03.01 draft)

Status: draft, synthetic only. This document, its schema, its evaluator and its
fixture grant no real source permission. No real rights decision has been
recorded. Decision D-003 (deny missing or insufficient source-use permission) is
the accepted boundary that this work implements.

## Parts

| Part | Path |
| --- | --- |
| Registry schema | [`schemas/source-use-decision.schema.json`](../schemas/source-use-decision.schema.json) |
| Deny-by-default evaluator | [`src/policy/source_use.py`](../src/policy/source_use.py) |
| Synthetic fixture | [`examples/synthetic/source-decisions.json`](../examples/synthetic/source-decisions.json) |
| Tests | [`tests/policy/test_source_use_registry.py`](../tests/policy/test_source_use_registry.py) |

The older single-decision draft `schemas/v0.1/source-use-decision.schema.json`
and its fixture stay unchanged. The new registry schema has its own version,
`catalog-pipeline-source-use-registry-draft-0.1.0`. No migration between the two
is accepted yet [gap].

## What a decision records

Each decision is one revision of one decision identity. It records:

- the source, the exact material identities, the terms reference, the terms
  revision and the time the terms were read;
- one product;
- the exact field paths it covers (no wildcards);
- a basis (`written_terms`, `written_permission`, `owner_decision`,
  `public_availability` or `upstream_code_license`);
- one entry per operation, each with its own decision, condition IDs, notice IDs
  and reason;
- conditions, notices and field exclusions as separate items with their own IDs;
- the effective time and an expiry (`fixed`, or `none_stated` with a reason);
- a status (`active`, `superseded`, `withdrawn`) and a `supersedes` link, which
  is required when the registry holds an earlier revision of the same decision;
- the authority: a decision role, a reference and who recorded it. A role name
  is not an accepted person or a review.

The registry also holds standing source exclusions.

## Operations are separate decisions

The operations are `retrieve`, `store`, `internal_use`, `commercial_display`,
`cache`, `export` and `redistribute`. A permit for one operation never implies
another. A permit for one field never implies another field. A permit for one
product never applies to another product.

## How the evaluator decides

A request names one product, one operation, a UTC time, a production flag and a
list of fields. Each field lists every source and material that contributes to
it. The evaluator allows the request only if, for every field and every
contributing source:

1. the source is not excluded (built in or standing);
2. exactly one active decision covers that source, material, field, product and
   operation;
3. the decision is in effect and not expired at the request time;
4. its basis can carry permission (`written_terms`, `written_permission` or
   `owner_decision`);
5. no exclusion in the decision covers that field and operation;
6. the operation entry is `permit` with no conditions;
7. the request is not a production request. This draft is synthetic only, so a
   production request is denied even when nothing in the registry is marked
   synthetic.

Every other case is a denial. This includes missing, `unknown`, `deny`,
`conditional`, `revoked`, superseded, withdrawn, expired, not-yet-effective,
wrong-product and conflicting decisions. Two active decisions for the same scope
are a conflict even when both permit. An invalid registry or request denies
everything. A field with no source provenance is denied.

At most one revision of a decision identity can be `active`. A `supersedes`
link must point to an existing revision with status `superseded`. When the
registry holds several revisions of one decision, each later one must link to
the revision before it, so only the latest can be `active`. To revert to the
terms of a superseded revision, record a new revision with those terms. The
revision before it then gets the status `superseded`, even if it was withdrawn.
Do not set an old revision back to `active`: the registry is then invalid and
denies everything.

Identifiers, field paths and timestamps in the registry must match their
patterns exactly; a trailing newline is not accepted. A terms or authority
reference must be an HTTPS URL with a host name and no credentials. Characters
that a URL does not allow, such as spaces, must be percent-encoded. In a
request, a source ID, material ID or field path with a control character or
leading or trailing whitespace is denied with `request_text_invalid`. The
request time must use the strict form `YYYY-MM-DDTHH:MM:SSZ`.

A conditional grant is denied for now. Conditions need an enforcement point,
which is CP-03.02 (retrieval and retention) and CP-03.03 (publication
projections). Notices on a permitted operation are returned with the verdict;
CP-03.03 must carry them into each release channel.

Reasons are fixed codes with a field index, such as `field[0]:no_decision`.
They never repeat caller text.

## Mixed sources and weak bases

A public URL or an upstream code license is recorded as a basis, but it can
never clear a use. One permissive source never clears a field that other sources
also feed: every contributing source needs its own permit.

## Standing exclusions

The research publication-eligibility handoff excludes current GPUs.io API
retrieval, display and export ([research handoffs](RESEARCH_HANDOFFS.md)). The
evaluator holds `urn:pya:source:gpus-io` as a built-in exclusion and denies every
operation for it, whatever the registry says. The handoff names retrieval,
display and export. The exclusion of the other operations (`store`,
`internal_use`, `cache` and `redistribute`) is a conservative extension in this
draft, not text from the handoff. Only a reviewed code change after
an accepted superseding decision can remove it. The identity itself is a
planning placeholder: no real source registry exists yet [gap], so a future
registry must map the real source to this identity or carry its own standing
exclusion.

## Identifier metadata is not a general grant

The fixture permits display of the fictional identity fields `identity.name` and
`identity.vendor` and, in a separate decision, of `spec.memory_gib`. Tests show
that neither grant authorizes card images, file links or endpoint pricing for
any operation.

## Limits

- Offline and synthetic only. No retrieval, storage or publication happens.
- The evaluator does not check source truth, terms text or reviewer identity.
- Passing tests are not a rights review, an owner acceptance or a production
  gate.
- Enforcement at the connector (CP-03.02), field projections and notices
  (CP-03.03) and rights changes (CP-03.04) are separate work packages.
