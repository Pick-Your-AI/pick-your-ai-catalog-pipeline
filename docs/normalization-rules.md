# Normalization rules (synthetic CP-05.03 draft)

This is an offline, synthetic draft for issue #25. It is not a source-checked catalog, an accepted research mapping or a deployed service. Every record it creates is marked `synthetic: true` and `publication_eligible: false`. A normalized value does not grant source rights and does not raise evidence confidence. Frozen builder v1 is unchanged.

Code: `src/normalization/`. Tests: `python -m unittest discover -s tests/normalization -t .`

## Record

`normalize_field(family, state, value, options, retain_original)` returns: the original input, a SHA-256 of the original, the transformation version, the interpretation that was applied, and the canonical output. If `retain_original` is false, only the hash is kept (for a source whose terms do not allow storing the value). A hash shows identity, not reuse rights.

## States

`present`, `absent` (no field in source), `empty` (source gave an empty string), `unknown`, `not_applicable`. Only `present` has a value. The other four never become zero, false or an empty string.

## Rules by family

| Family | Accepted | Rejected (never guessed) |
| --- | --- | --- |
| decimal | Plain or scientific notation, exact. Trailing zeros are kept. | Thousands separators, decimal commas, NaN, Infinity, exponent over 1000, input over 256 characters. |
| quantity | Decimal plus an explicit unit and dimension. Exact integer unit factors. | Unit not in the stated dimension, unknown unit, conversion that is not an exact decimal. `GB` and `GiB` are different units. |
| date | ISO 8601 `YYYY-MM-DD`. `DD/MM/YYYY` or `MM/DD/YYYY` only with an explicit `order`. | Slash dates without an order, impossible dates, other formats. |
| datetime | ISO 8601 with `Z` or an explicit offset. Output is UTC. | Missing offset, out-of-range fields. |
| version | Strict semantic version 2.0.0, kept verbatim. | `1.10`, `v1.2.3`, leading zeros, free text. |
| text | Unicode NFC, trimmed ends. Case is kept. | Control, surrogate, private-use or unassigned characters. |

Syntactic cleanup (NFC, trim, notation) is separate from semantic derivation (unit conversion, time-zone conversion). A semantic step records its interpretation (source unit, unit table version, source offset, date order).

## Limits

The unit table is a small synthetic sample. Real unit, currency and version policy needs accepted research decisions and owner review. No currency conversion is done. Locale-specific number parsing is not supported. This draft needs the pipeline contract (CP-02.01) and canonical identity (CP-05.01, PR #141) before it can be wired to real records. Keep issue #25 open if this slice merges.
