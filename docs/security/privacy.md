# Privacy, abuse and disclosure boundaries (draft)

Refs [CP-13.04, issue #66](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/66).
This is a **partial, documentation-only** draft. It is not an accepted privacy
policy, a legal review, a deployed control or an incident-response service. The
repository is a synthetic-only planning bootstrap. No real catalog, submission
interface or public API exists here.

## Rule

Public catalog artifacts and operational records hold only the personal data that
an approved purpose needs. Without an approved purpose, the answer is no. An
unknown purpose is not an approved purpose.

## Inventory of personal or restricted information (T1.S1)

This table lists where such data could enter the pipeline. It is a design
inventory, not an observation of live data. Each "Status" says whether anything
exists today.

| Surface | Possible personal or restricted data | Status |
| --- | --- | --- |
| Author, person and organization entities (papers, methods) | Names, affiliations, profile links | Planned. The draft schema defines `paper`, `method` and `organization` kinds; the committed example for this surface is the fictional `synthetic-paper.json`. |
| Submitter or reporter identity (corrections, source-use concerns) | GitHub login, free text | Public GitHub issues only. No separate submission service exists. |
| Reviewer and publisher identity in decision and audit records | Actor identifiers, timestamps | Synthetic receipts only. Real actor identity needs an accepted audit design (see [audit chain](../audit-chain.md)). |
| Logs and telemetry | Network addresses, tokens, request bodies, source payloads | Not implemented. See the rules below. |
| Raw source captures and evidence | Third-party personal data, restricted text | Not stored in Git. Excluded by [AGENTS.md](../../AGENTS.md). |
| Security reports | Reporter details, exploit detail, exposed secrets | Handled through the private route in [SECURITY.md](../../SECURITY.md). |

## Minimization and permitted fields (T1.S2)

1. **Default deny.** A field that names or can identify a living person is not
   published unless an approved purpose, a rights decision for that use and a
   reviewer record all exist. A synthetic grant never satisfies this.
2. **Author and person data.** Prefer organization-level or work-level
   identifiers from the source. Do not infer contact details, private profile
   links, or links between accounts. Unknown stays unknown, with a reason.
3. **Reporter and submitter data.** Keep only what is needed to act on the
   report. Do not copy private contact details into public records, issues, logs
   or release manifests.
4. **Logs and audit metadata.** Log identifiers and decision outcomes, not
   payloads. Never log credentials, tokens, raw source content or free-text
   reports. Alerts and error text follow the same rule (see CP-14.03).
5. **Evidence.** Store sanitized manifests and stable credential-free locators.
   A hash shows identity, not permission to keep or share the bytes.

## Deletion and redaction rules (T1.S2)

These are requirements for a future implementation. They are not implemented.

- Redaction removes the personal or restricted content from every projection and
  cache and replaces it with a tombstone that has: record identity, revision,
  reason class, and the identity of the deciding role.
- The tombstone must not hold the removed content or a way to rebuild it.
- Audit continuity is kept by retaining receipts and hashes that do not reveal
  the removed content. Whether a hash of removed personal data may be kept needs
  a privacy decision (see Open decisions).
- A restore from backup must apply tombstones before any publication resumes
  (see CP-14.04, issue #71).
- A redaction does not rewrite public Git history by itself. Handling of already
  public Git attribution needs the privacy decision named in issue #66.

## Abuse controls (T2.S1)

No submission interface or public API exists in this repository, so there is
nothing to rate-limit yet. When one is planned, the design must define, and test
with synthetic traffic: per-identity and global request ceilings, payload and
field size ceilings, rejection with a bounded message that repeats no input, and
no automatic publication of anything submitted. Numeric limits are not set here;
they need measured workload data.

## Disclosure (T2.S2)

- The reporting route is the one in [SECURITY.md](../../SECURITY.md): GitHub
  private vulnerability reporting. A read of the repository setting through the
  GitHub API on 2026-12-11 returned `enabled: true`. That is one observation at
  one time. Re-check before relying on it.
- This repository does not publish a security email address, a response-time
  promise or a support period, and this draft does not add one.
- Public issue templates must tell reporters not to post credentials, personal
  data, private evidence or exploit details. Both public issue templates
  (`data-correction.yml` and `work-package.yml`) do so.
- Incident steps are in the [security incident runbook](../runbooks/security-incident.md).

## Open decisions

These need a named human owner. This draft does not decide them.

1. Handling of already public Git attribution in open pull requests (see the
   2026-11-21 audit note in issue #66).
2. Whether a hash of removed personal data may stay in audit records.
3. The approved purposes, if any, for each personal-data surface above.
4. Any response-time commitment for reports.

## Limits

This document does not certify legal compliance, source rights, absence of
personal data in any real dataset, or independent review. Issue #66 stays open.
