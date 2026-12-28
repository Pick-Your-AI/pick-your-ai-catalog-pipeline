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
| decimal | Plain or scientific notation, exact. Trailing zeros are kept. | Thousands separators, decimal commas, NaN, Infinity, a value outside the magnitude bound (see below), input over 256 characters. |
| quantity | Decimal plus an explicit unit and dimension. Exact integer unit factors. | Unit not in the stated dimension, unknown unit, conversion that is not an exact decimal, a result outside the magnitude bound. `GB` and `GiB` are different units. |
| date | ISO 8601 `YYYY-MM-DD`. `DD/MM/YYYY` or `MM/DD/YYYY` only with an explicit `order`. | Slash dates without an order, impossible dates, other formats. |
| datetime | ISO 8601 with `Z` or an explicit offset. Output is UTC. | Missing offset, out-of-range fields. |
| version | Strict semantic version 2.0.0, kept verbatim. | `1.10`, `v1.2.3`, leading zeros, free text. |
| text | Unicode NFC, trimmed ends. Case is kept. | Control, surrogate, private-use or unassigned characters. |

## Magnitude bound

The decimal and quantity families use one bound. It applies to the final canonical output string, after any unit conversion. That string has at most 1001 digits before the decimal point and at most 1000 digits after it (`MAX_EXPONENT = 1000`). A value outside the bound is rejected with `decimal out of range`. Zero follows the same rule: `0.0e+1000` gives `0` and is accepted; `0.0e-1000` would give 1001 digits after the point and is rejected. The same-unit path and the converted path are checked the same way. A quantity whose input is so large or so small that no unit factor can bring it inside the bound is rejected early with the same message.

Syntactic cleanup (NFC, trim, notation) is separate from semantic derivation (unit conversion, time-zone conversion). A semantic step records its interpretation (source unit, unit table version, source offset, date order).

## Limits

The unit table is a small synthetic sample. Real unit, currency and version policy needs accepted research decisions and owner review. No currency conversion is done. Locale-specific number parsing is not supported. This draft needs the pipeline contract (CP-02.01) and canonical identity (CP-05.01, PR #141) before it can be wired to real records. Keep issue #25 open if this slice merges.
