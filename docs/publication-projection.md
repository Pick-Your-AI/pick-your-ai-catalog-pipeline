# Field-level publication projections (draft, synthetic)

Work item: CP-03.03. This is a draft for offline code. It publishes nothing and grants no source right. All fixtures are synthetic.

`src/policy/projection/` builds the permitted subset of one record for one release channel. Output shape: `schemas/publication-projection.schema.json`.

## Rules

- Each field is checked on its own, with its own sources. A shared source list does not clear another field.
- A field that is not allowed for the channel is withheld and listed in `withheld` with a fixed reason code.
- A derived field also needs every listed input field to be published.
- A field needs every notice its decisions require. Each notice needs credit, link (https), license and change indication. A missing or incomplete notice withholds the field. Notices are never invented.
- If a mandatory field is withheld, the whole record is rejected.
- `verify_notices` checks that a compressed, cached or translated copy still carries each notice. A translation may change only the change-indication text, and that text must not be empty.

## Draft channel mapping

| Channel | Source-use operations (all must be allowed) |
| --- | --- |
| `public_web_display` | `display` and `commercial_use` |
| `browser_bundled_json` | `redistribute` |
| `downloadable_export` | `redistribute` |
| `api_delivery` | `redistribute` |

Each operation comes from the operation list in `schemas/v0.1/source-use-decision.schema.json` (`retrieve`, `retain`, `display`, `redistribute`, `commercial_use`, `derive`). A test checks this. When a channel lists more than one operation, the field is asked about each operation, and the field is withheld unless every operation is allowed.

[gap] This mapping is a draft. The owner must confirm it before any real use. Open points for the owner: whether the export and API channels also need `commercial_use`, and whether a channel needs `derive`.

## Limits

- The decision check is injected. It fits the CP-03.01 evaluator (draft PR #135) through `functools.partial`. The claim chain (CP-06.01, draft PR #132) is not imported. Callers pass each field's sources. This change should be accepted after both.
- The projection does not prove that a source is real, a decision is current, or a notice text is correct.
- No real release, artifact or consumer exists.
