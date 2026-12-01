# Security boundary and verification

## Status

The backend now enforces authenticated organisation context for cybersecurity APIs and stores new organisation data in separate per-organisation directories. Direct API tests cover unauthenticated rejection, role restrictions, cross-organisation evidence/device/investigation/report access, response IDs, live/demo sandbox separation, independent checkpoints, and preservation of evidence on simulation reset.

The Stage 2 gate passed 88 backend tests, including same-organisation Client isolation, concurrent evidence appends and recovery after a checkpoint-write failure. Stage 3 passed 104 tests. Local Chrome checks covered code and credential revocation, member-only visibility and reporting status across two organisations. The current worktree passes all 128 backend tests. Anthropic integration tests use a mocked API; no live Claude API request has been made. Production deployment review, independent penetration testing and operational disaster recovery are **NOT TESTED**. See [TEST_RESULTS.md](../TEST_RESULTS.md).

## Authentication and authorization

- User accounts use Argon2id password hashes and opaque server-side sessions. Only a hash of the session token is persisted. Logout marks the selected session revoked.
- Browser mutations require CSRF validation. The session cookie is HttpOnly, SameSite=Lax, and must be Secure in production.
- The server obtains the organisation and role from active membership in the platform database. Resource IDs are looked up only in that organisation's stores.
- Overseer-only operations include invitation/device credential issuance, live integrity verification, simulation/demo and sandbox mutations, virtual organisation reset/sync, and response execution.
- Device ingestion uses an organisation/device-bound credential; only its hash is stored. Submitted device IDs must match the credential binding. Device ingestion rejects synthetic events.
- API clients must never use frontend-supplied organisation IDs or role values as authorization. `GET /api/health` returns no tenant data. Client evidence access is limited to a projection of telemetry from their currently assigned devices.

## Tenant storage and data realms

### Device enrolment boundary

- An Overseer issues a 256-bit random bearer code for one active member of their own organisation. High-entropy SHA-256 lookup fingerprints and salted Argon2id verifiers are stored in the platform DB; no listing, audit or recovery endpoint returns the code. Code generation and redemption responses use `Cache-Control: no-store`.
- Redemption requires possession of the code. It does **not** prove physical possession of a particular computer or the human member's identity. Deliver codes privately; whoever redeems a valid code first receives the device credential. The collector cannot choose a tenant, assignee or device identity; computer name and hostname are descriptive labels.
- Redemption checks the current assignee and issuing Overseer under the same SQLite `BEGIN IMMEDIATE` transaction as the single-use update, UUID registration, credential issuance and audit. A failure rolls the transaction back; a lost successful response cannot be replayed to retrieve a secret. The audit links the human issuer to the code and the code to the device. A collector redemption is not logged as a human session action.
- Invalid, expired, consumed and revoked codes share a rejection message. Failed verifier checks are throttled per source address using persisted counters within the time window (default ten failures in 15 minutes); blocked requests receive `429`. Run direct/local Uvicorn with `--no-proxy-headers`. Only trust forwarding headers from an explicitly configured proxy when there actually is one. Per-address limits do not identify individual users behind a NAT.
- Device bearer credentials resolve to one organisation and device and authorise only heartbeat and live ingestion. Rotation/revocation takes effect for subsequent requests. Losing a credential requires rotation or revocation; if enrolment succeeded but the secret was lost, revoke the orphaned credential before issuing a fresh code. Old event records and checkpoints are retained.
- Collector heartbeats update registry liveness and optional metadata, never the vault. The Windows collector additionally sends bounded System Error/Critical event summaries containing event ID, provider, timestamp and severity, without full messages or usernames. Clients see pending references/expiry only for themselves and filtered telemetry only for currently assigned devices. No hardware fingerprints, installer, remote-command channel or real containment were introduced. [Collector storage, telemetry and retry requirements](API_CONTRACT.md#device-enrolment-and-windows-collector-contract).

### Evidence storage

`SENTINEL_TENANT_DATA_ROOT` contains a UUID directory per organisation. Each tenant has live evidence, integrity checkpoints, investigations, sandbox copies, response state/audit, reports, and a separate `demo` subdirectory for synthetic scenarios and runs. Per-organisation and per-realm HMAC checkpoint keys are derived from the configured master HMAC secret. Demo mode is disabled by default and startup rejects it when `SENTINEL_ENV=production`.

All data access must remain within the active organisation and realm context. Do not add code paths that accept caller-selected filesystem paths, organisation IDs, or realm values as authorization decisions.

## Legacy evidence preservation

Before schema changes, inspected database structures and made SQLite backups under `backend/data/security-backups/pre-tenant-migration-20261130-212126/`. The backups were checked for SQLite integrity and compared to their source row counts. The active 46-record demo vault's chain and checkpoint verified at backup time. A four-record archived historical vault had a pre-existing chain/checkpoint verification failure; its representation was retained without regenerating hashes or checkpoints.

Legacy evidence has not been silently imported into new organisation stores because its organisation ownership cannot be reliably inferred. It remains in the legacy archive/backup locations and is not exposed by tenant APIs. Treat those files as offline, administrator-controlled historical records; do not modify, re-hash, reset, or use them as a live tenant database.

## Demonstration and response limits

- Demo APIs require an authenticated Overseer and explicit local demo configuration. Demo records do not enter the live vault.
- Live and demo sandbox routes operate only on tenant-owned copies; restore recopies the matching realm's evidence and does not delete original evidence.
- Simulation reset stops runs; it does not delete evidence.
- Response operations affect virtual organisation state only. The only executable action is an explicitly approved simulated session revocation. No real remote containment is implemented.
- External AI is optional. OpenCode and Anthropic status APIs do not return keys; non-synthetic evidence is excluded by default. Keep API keys in the backend environment only.

## Operational requirements and known limitations

- Use HTTPS outside local development, set `SENTINEL_AUTH_COOKIE_SECURE=true`, and maintain a strict `SENTINEL_CORS_ORIGINS` allowlist.
- Store `SENTINEL_HMAC_SECRET` and platform/tenant database backups outside the application host's public/static directories. This local checkpoint design does not protect against full host compromise.
- Backups are present in the ignored local `backend/data` tree; preserve them independently before moving or cleaning this workspace.
- Overseers can list credential metadata, rotate and revoke credentials in the Organisation workspace. Revocation blocks subsequent authenticated submissions and preserves evidence.
- Targeted concurrency tests are local regression tests. Sustained load, production database permissions and external security review remain unverified.
- Initialisation, append/checkpoint publication, verification and reconciliation use a local per-vault file lock in addition to SQLite transactions. Reconciliation checks the recorded expected sequence/hash and refuses a shortened or inconsistent chain. The lock targets cooperating processes on the same filesystem; this is not a distributed storage protocol.
