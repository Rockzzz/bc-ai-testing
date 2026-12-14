# Microsoft Entra permissions for Admin Center and discovery (P1.1)

## Scope of this document

This covers **service-to-service** access used by:

1. Admin Center environment-type verification (`GET …/environments/{environmentId}`)
2. Read-only company discovery (`GET …/companies`)

Writes, posting, and PPL execution are **out of scope** until a later, explicitly authorized milestone.

## Token request (required)

| Item | Value |
|------|--------|
| Endpoint | `https://login.microsoftonline.com/{tenantId}/oauth2/v2.0/token` |
| Grant | `client_credentials` |
| Scope | `https://api.businesscentral.dynamics.com/.default` |

Constants in code: `ADMIN_CENTER_TOKEN_SCOPE` / `BC_API_SCOPE`,
`ADMIN_CENTER_APP_PERMISSION` in `bc_ai_testing.core.environment_type` and
`bc_ai_testing.core.entra_auth`.

## Admin Center application permission

| API | Permission | Type | Notes |
|-----|------------|------|-------|
| Dynamics 365 Business Central | `AdminCenter.ReadWrite.All` | Application | **Required by Microsoft** for Admin Center S2S, even for GET environment listing |

Do **not** remove `AdminCenter.ReadWrite.All` solely because discovery is read-only.
Microsoft’s current documentation requires this application permission for the
Business Central Administration Center API. A least-privilege *review* is still
required — see controls below.

Authorize the same Entra app under **Business Central Admin Center → Authorized
Microsoft Entra apps**, and grant admin consent.

## Least-privilege controls (P1.1)

Because the Admin Center permission is broader than “read one environment,”
compensate with operational and framework controls:

1. **Dedicated Entra application** for this testing framework — do not reuse a
   production integration app or an app that already holds write-capable BC roles.
2. **Single intended tenant** — create/consent the app only in the MASQ/sandbox
   tenant; do not multi-tenant the registration for discovery.
3. **Framework GET-only** — `ReadOnlyHttpClient` rejects POST/PUT/PATCH/DELETE;
   Admin Center and company discovery use GET with redirects disabled.
4. **Exact host + path allowlists** — requests must target
   `api.businesscentral.dynamics.com` (or configured allowlist) and the exact
   configured tenant/environment path templates; unintended endpoints fail closed.
5. **Company allowlists** — discovery must not silently accept an unapproved
   company; writes remain fail-closed without allowlists.
6. **No live credentials in CI/unit tests** — P1/P1.1 proofs use mocked Entra/BC
   responses until live discovery is **explicitly authorized**.

### API permissions for company discovery (data plane)

Company listing uses the standard Business Central API under the same token
audience (`https://api.businesscentral.dynamics.com`). Grant only the **minimum
application API permissions** required for `GET …/companies` in your tenant
(typically Automation or API.Read-style BC application permissions as documented
for your BC version). Do **not** grant user-impersonation or write-oriented BC
permissions for the discovery-only phase unless a later milestone demonstrates a
requirement.

## Fail-closed behaviour

Verification / discovery fails on:

- HTTP 401 / 403 / 404 / 5xx
- Timeouts and transport errors
- Non-JSON or malformed payloads
- Missing `name` / `type` / `aadTenantId` (Admin Center)
- Response `name` ≠ requested environment ID
- `type` not exactly `Sandbox` or `Production` (writes then require Sandbox)
- `aadTenantId` ≠ configured `BC_TENANT_ID`
- Host or path not on the discovery allowlist
- HTTP redirects from Entra or Business Central endpoints
- `TEST_ALLOW_POSTING=true` during read-only discovery

## Live readiness gate

Mocked token responses **do not** prove app registration, consent, or live token
acquisition. Before first live discovery:

1. Complete P1.1 code review / hardening (this milestone).
2. Obtain **explicit authorization** to use real sandbox credentials.
3. Run live read-only discovery only; produce a report of tenant, environment ID,
   environment type, and approved companies.
4. Do **not** start PPL test execution until that report is confirmed.

## References

- [Admin Center API overview](https://learn.microsoft.com/dynamics365/business-central/dev-itpro/administration/administration-center-api)
- [Environments API](https://learn.microsoft.com/dynamics365/business-central/dev-itpro/administration/administration-center-api_environments)
- [Authentication and OAuth for Business Central](https://learn.microsoft.com/dynamics365/business-central/dev-itpro/webservices/authenticate-web-services-using-oauth)
