# Field-level publication projections (draft, synthetic)

Work item: CP-03.03. This is a draft for offline code. It publishes nothing and grants no source right. All fixtures are synthetic.

`src/policy/projection/` builds the permitted subset of one record for one release channel. Output shape: `schemas/publication-projection.schema.json`.

## Rules

- Each field is checked on its own, with its own sources. A shared source list does not clear another field.
- A field that is not allowed for the channel is withheld and listed in `withheld` with a fixed reason code.
- A derived field also needs every listed input field to be published.
- A field needs every notice its decisions require. Each notice needs credit, link (https), license and change indication. Credit, license and change indication must each contain non-whitespace text. A missing or incomplete notice withholds the field. Notices are never invented.
- If a mandatory field is withheld, the whole record is rejected.
- `verify_notices` checks that a compressed, cached or translated copy still carries each notice. A translation may change only the change-indication text, and that text must contain a non-whitespace character.

## Draft channel mapping

| Channel | Source-use operations (all must be allowed) |
| --- | --- |
| `public_web_display` | `commercial_display` |
| `browser_bundled_json` | `commercial_display` and `redistribute` |
| `downloadable_export` | `export` and `redistribute` |
| `api_delivery` | `export` and `redistribute` |

The mapping targets the operation vocabulary of the CP-03.01 source-use registry: `OPERATIONS` in `src/policy/source_use.py` (draft PR #135, not merged). That list is `retrieve`, `store`, `internal_use`, `commercial_display`, `cache`, `export`, `redistribute`. The CP-03.01 evaluator denies any other operation. A test keeps a copy of this list and checks the mapping against it. The copy must be checked again when PR #135 merges.

The operation list in `schemas/v0.1/source-use-decision.schema.json` (`retrieve`, `retain`, `display`, `redistribute`, `commercial_use`, `derive`) is the legacy list. The mapping does not use it.

When a channel lists more than one operation, the field is asked about each operation, and the field is withheld unless every operation is allowed.

[gap] This mapping is a draft. The owner must confirm it before any real use. Open points for the owner: whether the browser-bundled channel needs `redistribute` as well as `commercial_display`, whether the export and API channels need `export` and `redistribute` or only one of them, and whether any channel also needs `cache`.

## Limits

- The decision check is injected. It fits the CP-03.01 evaluator (draft PR #135) through `functools.partial`. The claim chain (CP-06.01, draft PR #132) is not imported. Callers pass each field's sources. This change should be accepted after both.
- The projection does not prove that a source is real, a decision is current, or a notice text is correct.
- No real release, artifact or consumer exists.
