# Capacity runbook (synthetic, partial)

Refs [CP-15.03, issue #75](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/75).
No service runs from this repository. This page tells a maintainer how to re-check
the declared limits of the offline prototypes. See the
[performance envelope](../performance-envelope.md) for scope and results.

## Re-run the checks

```sh
python -m unittest discover -s tests/load -t . -v
```

The audit-chain event-limit test takes about 20 s on the reference sandbox. Printed
timings are informational. A failing test means a declared limit changed or a
refusal path broke.

## When a limit test fails

1. Do not raise a cap or remove an assertion to get a pass.
2. Find which constant or check changed (`git log -p src/quarantine src/audit`).
3. If the change was intended, update the envelope document with new, repeated
   measurements and get independent review.
4. If a refusal path no longer fires, treat it as a defect: work could become
   unbounded or data could be dropped without a diagnostic.

## Still required

Real stages, scheduler and backpressure behavior, outage and review-backlog drills,
and accepted owners for these actions are not in this repository.
