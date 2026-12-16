# Environment configuration contract — proposed synthetic offline slice (CP-14.02 T1, #69)

This is an **unaccepted draft**. It is not a deployment, an infrastructure plan, a worker runtime, a host or provider choice, a budget or an environment receipt. The checker (`src/environments/`) accepts **only synthetic configurations**. A passing check does not show that an environment exists, is isolated in fact, or is safe to use.

It covers task `CP-14.02.T1` (environment and configuration contracts) only. It does not do `CP-14.02.T2` (worker provisioning and delivery) or `CP-14.02.T3` (staging deployment and rollback). The required outputs `infra/`, `docs/deployment.md` and `docs/runbooks/deploy.md` are not added.

## Decisions kept open

- **D-010** (pipeline worker runtime and durable execution placement) is awaiting decision. This slice picks no runtime, language, scheduler, queue, object store or host. The draft decision packet in [PR #133](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/pull/133) is not used as an accepted input.
- **D-015** (production operational acceptance) is awaiting decision. This slice names no operating owner, recovery custodian, budget or service objective.
- The checker **always refuses a production configuration** with `ProductionNotAuthorized`. There is no flag, environment variable or field that turns production on. A test fails if D-010 or D-015 changes status, so that a reviewer must look at this refusal again; that test does not accept anything.

## Configuration shape

A configuration is one JSON object with exactly these keys:

| Key | Rule |
| --- | --- |
| `schema_version` | `environment-config-draft-0.1.0` |
| `synthetic` | `true`. Non-synthetic configurations are refused. |
| `environment` | Explicit `development`, `test` or `staging`. `production` is refused. There is no default. |
| `endpoints` | 1 to 64 named `https` locators. The host must be under `<environment>.invalid` (the reserved `.invalid` domain), with no user information, port, query or fragment, and no `.` or `..` path segment. Each name has its own locator. |
| `identities` | Exactly one entry for each role: `acquisition`, `review`, `release_promotion`, `consumer_delivery`. Each entry has only `identity_ref` and `secret_ref`, as `urn:pya:synthetic:identity:<environment>:<name>` and `urn:pya:synthetic:secret:<environment>:<name>`. Roles do not share an identity or a secret. A secret value can not be put in the configuration. |
| `quotas` | 1 to 64 named entries. Each is `{"status": "proposed", "limit": <positive integer>, "unit": "<unit>"}` or `{"status": "unknown", "reason": "<text>"}`. Zero, null, booleans, fractions and `approved` are refused, because no budget authority has accepted a value. |
| `data_classes` | Non-empty, unique values from `synthetic`, `public_artifact`, `restricted_observation`. Development, test and staging accept only `synthetic`. |

`check_isolation` takes one to four configurations. It refuses a repeated environment and any production configuration. Because every host, identity and secret reference carries its own environment name, two valid configurations can not share one.

`load_environment_config` reads untrusted bytes through the bounded parser in `src/security/input_controls.py` (duplicate keys, bad UTF-8 and non-JSON constants are refused).

Error messages are constant. They do not repeat a submitted value, so a secret put in the wrong field does not go into a log or a trace.

## How this maps to the CP-14.02 acceptance criteria

- *Synthetic fixtures never enter production and production restricted data never enters public test artifacts.* Partly addressed for configuration only: non-production environments accept only the synthetic data class, and production is refused. Runtime enforcement at the data path is not done.
- *A reviewed deployment identifies host, costs, owner, credentials and rollback plan before activation.* Not addressed. It needs D-010, D-015 and a real reviewed deployment record.

## Offline verification

Run from the repository root with `requirements-validation.txt` installed:

    python -m unittest tests.environments.test_environment_config -v

All configurations in the tests are synthetic and use the reserved `.invalid` domain. The tests are offline consistency checks. They do not verify a real host, a real credential, a real quota or GitHub settings.
