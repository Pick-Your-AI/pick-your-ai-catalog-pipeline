# Domain onboarding packet (draft, synthetic)

Refs [CP-16.03, issue #80](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/80).
This is a **partial, offline** contribution. It defines a draft packet shape. It
does not onboard any domain, build any adapter, assess any real source or establish
any research repository. The prerequisites CP-16.02, CP-07.04 and CP-15.04 are not
accepted, so the issue stays open.

## What the packet records

[`schemas/domain-onboarding.schema.json`](../schemas/domain-onboarding.schema.json)
(`urn:pya:catalog:domain-onboarding-draft:0.1`) describes one packet per domain. The
`domain_id` values are the 14 ids in `planning/coverage-matrix.json`, including
`dataset`, `application`, `paper` and `learning`. A test keeps the two lists equal.

| Packet part | Rule |
| --- | --- |
| Research repository | Status is `established_and_accepted`, `proposed_not_established` or `unknown`. Only an established and accepted repository may be treated as authority, and it needs a URL. A proposal is never an authority. Only an established and accepted repository has a URL; for any other status the URL is `null`. |
| Schema mapping | One or more entries: a field, its scope and a handoff reference. `full_text_copy` must be false. Add only fields an accepted handoff needs. |
| Rights assessment | Retrieval, research, display and redistribution are separate. Each is `unknown`, `denied` or `allowed_by_accepted_decision`. An allowed use needs a decision reference. |
| Feasibility, exclusions, volume, review cost | Volume and cost are an integer or an explicit unknown with a reason. Null is not zero. |
| Maintenance plan | An accepted owner needs a single-line name of up to 64 characters. Spaces are allowed between words. Control characters and surrounding whitespace are rejected. Unassigned stays unassigned. Source and review budgets are measures. |
| Entry gates | Synthetic conformance, eligible sample and consumer receiving. A `passed` gate needs an evidence reference. |
| Admission | Only `draft` or `blocked`. The packet cannot say a domain is admitted. |
| Coverage claim | Fixed to `no_exhaustiveness_claim`. |

## What validation does not show

A valid packet is wire shape only. It does not prove that a source is usable, that a
repository exists, that any gate ran, that an owner accepted, or that a consumer
agreed. Evidence references are free text here and are not resolved. The synthetic
packet at `tests/domain_onboarding/synthetic-packet.json` is fictional and must never
satisfy a real entry gate. Real source material, rights decisions, review receipts
and consumer acknowledgements come only from accepted owners.

## Verify

```sh
python -m unittest discover -s tests/domain_onboarding -t . -v
```

## Still required to complete #80

Accepted owning research repositories per domain, accepted scoped schema mappings,
real rights assessments, maintenance owners, approved adapters, and consumer
receiving evidence. `planning/coverage-matrix.json` is not changed here.
