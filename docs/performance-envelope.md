# Synthetic performance envelope (partial)

Refs [CP-15.03, issue #75](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/75).
This is a **partial, offline** contribution. It checks declared structural limits of
two existing synthetic prototypes. It is not a benchmark of a real pipeline, not a
capacity claim for any deployed service, and not a calibrated resource estimate. It
does not replace the open empirical work in #61 and #62. CP-15.02 and CP-14.03, the
prerequisites of CP-15.03, are not accepted, so most of the issue stays open.

## What is measured

`tests/load/test_bounded_load.py` builds fictional in-memory data and calls
`src/quarantine` and `src/audit`. It reads no source, uses no network and no
database, and publishes nothing. The tests assert limits and failure behavior. They
never assert elapsed time, because time depends on hardware.

| Scenario | Corpus shape | Result checked |
| --- | --- | --- |
| Quarantine, heavy rejection | 128 candidates, all 5 gates rejected | One quarantined disposition per candidate. |
| Quarantine, sparse evidence | 128 candidates, half with failed evidence | Each candidate keeps its own state. |
| Quarantine, overload | 129 candidates | Whole call refused; no partial output. |
| Quarantine, bad input | Malformed and duplicate entries in one batch | Other candidates still get diagnostics. |
| Quarantine, retries | 32 attempts for one candidate, then a 33rd | 33rd attempt refused (bounded retry). |
| Audit chain, event limit | 1024 events | Chain verifies; the 1025th append is refused. |
| Audit chain, byte limit | 32 objects of about 16 KB per event | Append fails before the 1 MiB chain limit is passed. |
| Audit chain, shape limits | 33 objects; more than 2048 JSON nodes | Refused. |
| Audit chain, truncation | Snapshot missing its last entry | Refused against the trusted count. |

Declared limits come from the code: `MAX_BATCH` 128, `MAX_ATTEMPTS` 32,
`MAX_EVENTS` 1024, `MAX_OBJECTS` 32, `MAX_VALUE_BYTES` 16384, `MAX_CHAIN_BYTES`
1048576, `MAX_NODES` 2048. These are structural caps, not measured safe capacity.

## Informational timings

One run on a shared cloud sandbox: Linux x86_64, Intel Xeon 2.3 GHz, 4 vCPU,
16 GB RAM, Python 3.12.3, single thread, no concurrency, no cost or storage
measurement. Confidence: low. One run, no repeats, no variance estimate.

| Stage | Size | Elapsed |
| --- | --- | --- |
| Quarantine batch | 128 candidates | about 0.001 s |
| Audit chain build | 128 events | 0.29 s |
| Audit chain build | 256 events | 1.4 s |
| Audit chain build | 512 events | 6.4 s |
| Audit chain build | 1024 events | 21 s |

Finding: each `append` verifies the whole prior chain and then the new chain, so
building a chain one event at a time costs more than linear time in the event
count. Doubling the events raised the time by roughly 4x to 5x. The 1024-event cap
keeps this bounded, but a caller must not treat the cap as cheap to reach.

## Not covered

- Acquisition, build and query stages: no code for them exists in this repository.
- Memory and storage growth: not measured. Only the byte caps above are checked.
- Backpressure, fair scheduling and source outages: no scheduler exists here.
- Large relationship graphs, alias density and artifact manifests: no code to test.
- Any real source, real record count, deployed service or consumer.

## Raising a limit

Raising any cap needs: a repeated measurement on stated hardware with variance,
a failure-behavior test at the new cap, a review of the memory and time growth
shown above, and independent review. A passing synthetic test is not that evidence.
