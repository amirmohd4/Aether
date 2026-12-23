# Aether controlled synthetic MVP — release status

Last updated: 2026-12-01. This file is the current release record; older launch checklists are historical and do not override this status.

## Release decision

**GO:** continued candidate engineering and supervised synthetic staging.

**CONDITIONAL GO:** invited synthetic pilot only after the remaining acceptance and owner sign-offs below.

**NO-GO:** public production launch, real citizen data, or live government execution.

Aether is an execution-coordination layer. Existing government systems remain authoritative. This MVP uses fictional data and simulated external/statutory actions; it does not submit official applications, issue certificates, approve permits, or make statutory decisions.

## Candidate and deployment

- Repository: `amirmohd4/Aether`
- Candidate branch: `aether-mvp-build`
- Candidate PR: [#11](https://github.com/amirmohd4/Aether/pull/11), open and unmerged.
- Production `main` remains unchanged; no production deployment or merge is authorized by this release record.
- Render staging service: `aether-staging`
- Staging service branch: `aether-mvp-build`
- Staging URL: `https://aether-staging.onrender.com`
- Render reports the candidate branch deployment live. Subsequent worker changes are being built/deployed through staging auto-deploy; the final deployed SHA must be recorded after the latest CI/deploy completes.
- Netlify candidate preview: [candidate preview #11](https://deploy-preview-11--aether-govos.netlify.app/). A ready preview is not proof of authenticated browser acceptance.

## Completed engineering and evidence

- Candidate application includes objective understanding, requirements discovery, case orchestration, dependency-aware task graphs, synthetic connectors, evidence/document intake, audit history, officer review, notifications, administrative intelligence and developer/API foundations.
- Candidate CI previously passed backend, frontend, browser acceptance and staging read-only smoke.
- On 2026-12-01, the full backend test workflow passed after integrating administrative-action dispatch into the existing worker. Frontend lint/build passed.
- Existing backend tests cover persistence, leases, retry/idempotency, notification dispatch, encrypted document text, storage guardrails, tenant boundaries, officer scope and synthetic-only document validation.
- Render staging is configured to run the candidate branch. Health checks and worker loop have been observed; idle ticks alone do not prove real work processing.
- The worker now runs case processing, approved internal administrative-action dispatch and notification outbox dispatch in one durable worker runtime. The separate GitHub Actions dispatcher workflow was retired, removing its dedicated URL/token secret dependency. Administrative actions remain allowlisted internal work-item creation only; no external government effect is enabled.

## Remaining acceptance gates

1. **Final candidate CI and staging deployment:** wait for all workflows on the final candidate SHA and the corresponding Render staging deployment to complete. Record one final result; do not repeatedly rerun passing suites.
2. **Deployed authenticated write-path:** use two dedicated synthetic Supabase identities in the same staging tenant (citizen and officer) to create a case, upload/download synthetic fixture evidence, complete simulated human review, verify audit integrity and confirm notification delivery. This has not yet been proven against the deployed service.
3. **Worker proof:** with an approved internal action queued, verify the deployed worker creates exactly one durable work item; verify lease/retry recovery and notification delivery. Unit-level tests are not a substitute for deployed evidence.
4. **Browser acceptance:** manually test the candidate preview on desktop and a narrow mobile viewport: authentication/session, tenant selection, objective understanding, case creation, synthetic evidence, resume, officer review, audit, notifications, error states and sign-out.
5. **Operational owner sign-off:** name an accountable operator and support/incident contact; document monitoring, rollback, backup/restore ownership, escalation and pilot exit criteria. Free-tier hosting does not provide an availability guarantee.
6. **Privacy/legal sign-off:** approve the privacy notice, terms, retention/deletion policy, consent wording, controller/processor roles and applicable Indian legal review before collecting any personal data.

## One outstanding human dependency

The deployed authenticated acceptance requires two dedicated Supabase staging test users and their access tokens. The connected repository/Render tools cannot create Supabase Auth users or retrieve their tokens, and secrets must not be pasted into chat. If those test identities do not already exist, an authorized project owner must create them in Supabase Auth and assign both to one isolated synthetic staging tenant with the appropriate citizen/officer memberships. This is a one-time setup; it is not a recurring testing task.

## Safety and release boundaries

- Keep `AETHER_ENABLE_PRODUCTION_CONNECTORS=false`.
- Use only fictional data and exact synthetic fixture documents in this MVP.
- Keep production Render backend and Netlify production site unchanged until a separately approved release decision.
- Do not merge PR #11 or deploy production merely because CI is green.
- No paid infrastructure upgrade, new service, or duplicate environment is part of this release plan.
- Do not claim nationwide legal/process coverage from the 61 sandbox service definitions; jurisdictional depth varies and must be source-backed.

## Current release classification

| Area | Status |
|---|---|
| Candidate engineering | Implemented; ongoing acceptance |
| Backend tests | Passed on worker integration commit |
| Frontend lint/build | Passed |
| Browser automation | Passed previously; not authenticated manual acceptance |
| Staging deployment | Candidate branch live; latest worker deployment pending final confirmation |
| Authenticated deployed write-path | Not yet proven |
| Deployed worker processing | Not yet proven with a queued durable action |
| Privacy/operational approval | Human owner sign-off outstanding |
| Controlled synthetic pilot | Conditional |
| Public production / live government use | No-go |
