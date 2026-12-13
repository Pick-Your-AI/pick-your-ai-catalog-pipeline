# Security and privacy incident runbook (draft)

Refs [CP-13.04, issue #66](https://github.com/Pick-Your-AI/pick-your-ai-catalog-pipeline/issues/66).
This is a **draft procedure for a future operation**. No service is deployed, no
on-call role is accepted, and no step below has been exercised on real data. The
tabletop section is the only part that can run today, and only offline.

## Principles

- Report privately. Do not put exploit detail, credentials, personal data or
  restricted source text in a public issue, pull request, log or alert.
- Contain first, explain later. Restrict access and withhold the affected
  release before investigating.
- Do not invent contacts, response times or owners. Use the routes in
  [SECURITY.md](../../SECURITY.md) and the
  [organization escalation guide](https://github.com/Pick-Your-AI/.github/blob/main/docs/governance/ESCALATION.md).
  Report an unresolved role as unresolved.
- Keep the audit trail. Do not delete receipts to hide a mistake.

## Steps

1. **Receive.** Use GitHub private vulnerability reporting. If a report arrives
   in public, ask the reporter to move it to the private route, and ask a
   maintainer to hide the public text through the platform's tools. Do not copy
   the sensitive text into a reply.
2. **Classify.** Pick one or more: exposed credential; personal data in a public
   artifact; restricted or unlicensed source content in a public artifact;
   ineligible or unreviewed material published; compromised release or
   dependency; review-gate bypass.
3. **Contain.**
   - Exposed credential: ask the credential owner to revoke it. Do not test it.
   - Sensitive or ineligible artifact: withhold or withdraw the affected
     release. A withdrawal is a tombstone, not a silent deletion.
   - Compromised dependency or release: stop promotion of every artifact built
     from it.
4. **Withdraw and redact.** Follow the redaction rules in
   [privacy.md](../security/privacy.md). Check that every projection, cache and
   mirror no longer serves the content. A mirror or pointer decision (D-012) is
   still open, so the mirror path is [gap].
5. **Preserve evidence.** Keep sanitized receipts: record and release IDs,
   revisions, authorized digests of sanitized artifacts, times, deciding role.
   Whether hashes derived from removed personal data may be retained stays open
   in [privacy.md](../security/privacy.md) (Open decisions). Keep no copy of the
   sensitive content outside the access-controlled place the owners approve.
6. **Notify.** Affected consumers and rights owners are told through their
   existing handoff channels, using exact release IDs and revisions. No public
   statement is made without owner approval.
7. **Recover.** Before publication resumes, re-check current rights and apply
   all tombstones (see CP-14.04). Resume only after an independent review.
8. **Review.** Record what failed, what was lost, and what stays open. Open
   follow-up issues without sensitive detail.

## Offline tabletop (T3, synthetic only)

Use fictional identities (`urn:pya:synthetic:...`). For each case, walk the steps
and write down the exact record that would show the result.

| Case | What to show |
| --- | --- |
| Personal data in a synthetic record | Redaction leaves a tombstone with no personal data, and the audit receipt still links to the record revision. |
| Accidental publication of a sensitive artifact | The release is withdrawn, and a later restore applies the tombstone first. |
| Exposed credential in a log line | The log line is not copied into any ticket; revocation is requested from the owner. |

No tabletop has been run. A tabletop does not meet the issue's acceptance
criteria, which need real receipts and owner and independent review.

## Not decided here

Who is on call, response-time targets, the public disclosure policy, the mirror
or pointer design (D-012), and the handling of already public Git attribution.
