# Entity identity rules (CP-05.01 draft)

Refs [#23 (CP-05.01)](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/23).
This is a synthetic, offline draft. It is not a deployed resolver, not an
accepted contract and not a cleared real catalog.

Files:

- [Identity schema](../schemas/entity-identity.schema.json), version `entity-identity-draft-0.1.0`.
- [Identity module](../src/identity/keys.py), with the rules that JSON Schema cannot check.
- [Synthetic identity cases](../examples/synthetic/identity-cases.json): accepted identities, rejected cases and two historical references (a release and an artifact).
- [Tests](../tests/identity/test_identity_keys.py).

## Three separate things

| Part | What it is | Can it change? |
| --- | --- | --- |
| Stable ID | An opaque `urn:pya:synthetic:...` value. It names one entity of one kind. | No. A rename, retirement or new region does not change it. |
| Identity key | A closed set of kind-specific components. The kind is part of the key. | No. A different key is a different entity. |
| Labels | Display name, slugs and aliases. | Yes. Labels never identify an entity. |

The fixture IDs have readable local parts so that a reviewer can follow
them. The readable part has no meaning. Code must not parse it or build it
from a label.

## Identity keys by kind

A component that points to another entity holds that entity's stable ID,
never its name. So a rename never changes a key or a stored reference.

| Kind | Key components |
| --- | --- |
| `organization` | `org_ref` |
| `model_family` | `publisher_id` (organization), `family_ref` |
| `model_release` | `family_id` (model family), `version` (pinned) |
| `model_artifact` | `sha256` of the exact bytes |
| `provider` | `organization_id` (organization) |
| `provider_offering` | `provider_id` (provider), `release_id` (model release), `route` (not floating), `region` |
| `hardware` | `vendor_id` (organization), `sku` |
| `dataset` | `publisher_id` (organization), `dataset_ref` |
| `dataset_release` | `dataset_id` (dataset), `version` (pinned) |
| `dataset_split` | `dataset_release_id` (dataset release), `split` |
| `paper` | `registry_id` (organization), `paper_ref`, `revision` (pinned) |
| `tool` | `publisher_id` (organization), `product_ref` |
| `application` | `publisher_id` (organization), `product_ref` |

A model family, a release, a checkpoint and a provider offering have
different kinds and different keys. They cannot collapse into one identity.
One stable ID cannot name two kinds.

`region` has no default. If a provider states one global endpoint, the
record must say so with an explicit region value.

A model artifact is keyed by its digest only. Which release an artifact
belongs to is a relationship, which CP-05.04 owns. A digest shows byte
identity only. It does not grant any reuse right.

## Rules

- Exact release kinds (`model_release`, `dataset_release`, and the paper
  `revision`) need a pinned version, and `provider_offering` needs a pinned
  `route`. The module rejects floating tags (`latest`, `stable`, `current`,
  `default`, `main`, `master`, `head`, `nightly`, `newest`, `next`, `edge`,
  `any`, `x`, `*`), suffixes combining `-`, `:`, `@`, or `/` with any of those
  tags (for example `orbit-latest`, `orbit-stable`, `orbit-current`,
  `orbit-default`, `orbit-nightly`, `orbit:stable`, `orbit@nightly`), `.x`
  wildcards, version ranges (`^1`, `~1.2`, `>=1.0`, `1.x`), and values with
  spaces. Genuinely pinned tokens such as `1.0.0`, `v2`, `1.0.0-rc.1`,
  `2026-06-01`, and `orbit-2-0-0` are accepted. This list is a conservative
  draft, not an exhaustive registry of movable provider labels.
- Values are checked, not cleaned. The module does not trim, case-fold or
  Unicode-normalize a value, because that can change meaning. A value with
  outer spaces, control characters or a non-NFC form is rejected.
  `AX-100` and `ax-100` are different keys.
- Two records with the same kind and components are a duplicate key. Exact
  key equality is the only match rule here. Fuzzy candidates, merges and
  splits belong to CP-05.02.
- A reference component must resolve to an identity of the expected kind in
  the same collection.
- A label must not start with `urn:` or equal a stable ID.
- A label can match more than one entity. `candidates_for_label` returns all
  matching stable IDs. It never picks one.
- `relabel` returns a renamed copy with the same ID and key. Replaced display
  names are retained in `aliases` across renames (without duplication) so
  earlier names remain searchable, and a prior alias is removed from `aliases`
  if it becomes `display_name` again.
- `lifecycle.state` is `active` or `retired`. A retired entity keeps its ID,
  key and references. Supersession, redirects and tombstones belong to
  CP-05.04.
- Errors are codes and positions. They never repeat caller values.

The schema checks structure, the closed key set per kind, and range
characters in versions. Word tags such as `latest`, NFC form, duplicate keys
and reference kinds are checked only by the module.

## Validation

```bash
python scripts/validate_examples.py
python -m unittest tests.identity.test_identity_keys -v
```

`validate_examples.py` checks that each accepted identity passes the schema
and the collection rules, that each rejected case fails with exactly its
expected code, and that the historical references resolve by stable ID.

## Open points and limits

- [#114](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/114)
  (CP-02.01) proposes a record envelope with the same `urn:pya:synthetic:`
  ID form and an entity-kind list. This draft uses a subset of that list and
  adds `dataset_split`, which the #114 list does not have. The kind list must
  be aligned when CP-02.01 is accepted. CP-02.01 is a prerequisite of this
  work package and is not accepted yet.
- The key components for each kind are a proposal for review. They need
  research taxonomy and receiving-owner review before adoption.
- Publisher namespaces for real sources, real external identifier schemes and
  hardware revision rules are [gap].
- No real entity, source, rights grant or review receipt is in the fixture.
