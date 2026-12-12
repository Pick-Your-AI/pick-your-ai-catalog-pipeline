# Alerts runbook (offline draft)

Refs [CP-14.03, issue #70](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/70).
No alert is sent from this repository and no on-call role is accepted. These
steps describe the intended response for a future operation. See
[service objectives](../service-objectives.md).

Alert text comes from this page, keyed by metric name. An alert carries only the
metric, severity, an integer and correlation IDs. If a responder needs more
detail, they read it from the access-controlled record by ID. They never paste
source payloads, credentials or personal data into an alert, ticket or chat.

| Metric | First step | Do not |
| --- | --- | --- |
| `source_success` low | Check the source status and the last rights decision for the source. | Retry past the approved per-source budget. Treat a failed read as removal. |
| `source_lag` high | Check quota state and whether acquisition is paused. | Raise a quota or buy access without owner approval. |
| `rights_denials` high | Check for a recent permission change. A denial is correct behavior. | Override a denial to clear the alert. |
| `quarantine_count` or `review_age` high | Find the oldest item by ID and its blocking gate. | Skip independent review to clear the queue. |
| `publish_failures` | Keep the current release. Check that no partial release is exposed. | Publish a partial artifact. |
| `cost_units` at the degrade level | Reduce acquisition to the approved degraded mode. | Continue past the ceiling. |
| `cost_units` at the ceiling | Pause acquisition for that source. Ask the owner role. | Resume before the owner approves. |

Credentials or personal data in any alert are a security incident. Follow the private reporting route in [SECURITY.md](../../SECURITY.md).

All limits and owners are [gap] until accepted. Nothing here has been exercised.
