# Controlled synthetic MVP — operations and privacy runbook

## 1. Purpose and operating boundary

This runbook is for a supervised synthetic MVP demonstration/pilot of Aether GovOS. All records and evidence must be fictional. Aether coordinates work and records evidence; it does not replace government systems of record or statutory decision-makers.

The environment must not submit official applications, access protected government records, issue certificates, approve permits, make statutory decisions, or represent simulated outputs as official outcomes.

## 2. Environment map

- Candidate code: `aether-mvp-build`
- Candidate review: PR #11; do not merge without separate release approval.
- Staging API: `https://aether-staging.onrender.com`
- Candidate web preview: `https://deploy-preview-11--aether-govos.netlify.app/`
- Production backend and production frontend remain separate and must not be changed as part of staging acceptance.

## 3. Pre-pilot controls

Before inviting any external tester:

- Confirm the staging API is on the intended candidate commit.
- Confirm `AETHER_ENV=staging`, `AETHER_AUTH_MODE=supabase`, `AETHER_ENABLE_PRODUCTION_CONNECTORS=false`, and synthetic-only document intake is enabled.
- Confirm Supabase document bucket is private, bounded by the configured size limit and MIME allowlist, and encryption is configured.
- Use dedicated synthetic citizen and officer identities in one isolated tenant. Do not use staff personal accounts or production identities.
- Confirm role, department and jurisdiction memberships are server-controlled.
- Use only the exact application-generated synthetic fixture files.
- Confirm no production API keys, service-role credentials or personal data are present in browser-visible configuration, logs or feedback submissions.

Environment values and credentials must be checked by an authorized service owner in the hosting/provider console. Never copy secret values into issue comments, chat, logs or documentation.

## 4. Acceptance journey

Run once on the final candidate deployment, recording the candidate SHA and outcome:

1. Sign in as the synthetic citizen and verify tenant selection/session persistence.
2. Enter the synthetic objective: open a restaurant in Jammu, Jammu and Kashmir.
3. Review the system's objective understanding and required evidence.
4. Create the synthetic case and upload only the generated fixture documents.
5. Download the uploaded documents and verify content/checksum integrity.
6. Resume the case and inspect the task graph, dependencies and provenance.
7. Sign in as the synthetic officer; verify department/jurisdiction scope and complete the simulated human review.
8. Confirm the case reaches its expected synthetic terminal state without claiming an official government outcome.
9. Verify audit-chain integrity, in-app notification delivery and the case timeline.
10. Verify a user from another tenant cannot read the case or its documents; verify an officer outside the assigned department/jurisdiction is denied.
11. Sign out, reload and verify protected views require authentication.
12. Repeat key screens at desktop width and 390px mobile width; record any overflow, inaccessible controls or broken navigation.

A successful public health endpoint or read-only smoke is not a substitute for this journey.

## 5. Worker and recovery acceptance

The embedded worker processes durable case work, approved internal administrative actions and notification outbox items.

- Queue one allowlisted synthetic internal action through the product's authorized workflow.
- For actions requiring a second-person decision, verify requester and approver are different identities.
- Confirm the worker creates one durable internal work item with tenant/case binding and stable idempotency.
- Confirm the action outcome explicitly reports no external effect.
- Simulate an expired lease in an isolated test and verify safe retry without duplicate work items.
- Confirm notification events are acknowledged as sent only after dispatch.
- Confirm a worker failure produces an unhealthy heartbeat and is visible to the operator.

The worker must never invoke a statutory or external government action in this MVP. Do not create a real administrative action to test the queue.

## 6. Monitoring and incident response

Accountable owner: **must be named before pilot**.

Support/incident contact: **must be named before pilot**.

Minimum response procedure:

1. Stop inviting testers and pause new synthetic case creation.
2. Preserve relevant request IDs, case IDs, timestamps and sanitized logs; do not copy tokens or document contents into incident reports.
3. Determine whether the incident concerns availability, authentication/authorization, tenant isolation, document exposure, worker duplication or misleading statutory claims.
4. For suspected data exposure or cross-tenant access, disable affected access paths and rotate/revoke affected credentials through the provider console.
5. Keep production disconnected; do not attempt a live government retry.
6. Record impact, containment, recovery decision and owner approval.
7. Resume only after the responsible owner confirms the defect is fixed and the affected acceptance test passes.

## 7. Backup, restore and rollback

Before a pilot, the service owner must document:
- Supabase backup/restore capability and the recovery point/time expectations for the selected plan.
- How to restore a staging backup into an isolated environment without overwriting production.
- The previous known-good Render staging deployment and how to roll back.
- How to redeploy the previous candidate SHA and verify health/readiness.
- Who can authorize restore, rollback and resumption.

A rollback is not complete until the service owner verifies the API and the candidate UI are compatible with the restored database schema. Do not reverse migrations or overwrite production data as a rollback shortcut.

## 8. Data minimization, privacy and retention

For this synthetic MVP:
- Collect no real citizen identity, health, financial, property, business-confidential or government-record data.
- Use fictional names, addresses, identifiers and sample documents only.
- Do not ask testers to upload their real documents.
- Limit access to named test accounts and the smallest necessary team.
- Keep credentials in provider-managed secret storage; never in source control or client-side variables.
- Use sanitized logs and avoid logging authorization headers, access tokens, document contents or unnecessary personal data.
- Restrict feedback submissions to product feedback; instruct testers not to include personal or confidential information.

Retention/deletion:
- The pilot owner must set a documented retention period before any real personal data is considered.
- Provide a tested process to delete synthetic test cases, documents, notifications and associated storage objects when the pilot ends.
- Verify deletion from both application records and object storage; database-row deletion alone is not proof that uploaded objects are gone.
- Keep only minimal, access-controlled incident/audit records needed for accountability.

This section is an engineering control baseline, not a legally approved privacy notice or legal opinion. A qualified reviewer must approve the final notice, terms, consent language, controller/processor allocation and applicable Indian-law obligations before personal data is collected.

## 9. Pilot limits and exit criteria

Pilot only one explicitly selected synthetic workflow and jurisdiction at a time. Record:
- invited test users and owner;
- successful completion rate;
- time to identify missing evidence;
- number of manual handoffs and exceptions;
- worker retries/duplicate prevention;
- audit and evidence integrity;
- usability issues on desktop/mobile;
- incidents and support requests.

Stop the pilot if real data is uploaded, a simulated result is mistaken for an official decision, cross-tenant access is observed, document storage is exposed, or worker duplication changes a case unexpectedly.

## 10. Approval record

| Approval | Owner | Status |
|---|---|---|
| Engineering candidate and CI | Engineering | Evidence recorded in release readiness |
| Deployed authenticated workflow | Engineering + staging account owner | Pending |
| Browser acceptance | Product/release owner | Pending |
| Operational incident/restore ownership | Service owner | Pending |
| Privacy notice and retention | Privacy/legal reviewer | Pending |
| Pilot scope and invitation approval | Product/release owner | Pending |
