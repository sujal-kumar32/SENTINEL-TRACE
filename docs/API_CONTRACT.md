# API Contract

## Authentication and organisation context

`GET /api/health` returns status and timestamp only. Registration and login establish sessions; organisation-wide reads and mutations require an Overseer. Clients use the assigned-device portal. Live ingestion uses a device credential. The server derives the organisation from the validated principal.

The session token is an opaque HttpOnly cookie. Authenticated mutations require the session CSRF value in `X-CSRF-Token`; browser origins are validated when supplied. A `401` indicates no valid session, `403` indicates an authenticated user lacks permission, and `404` is used for resources not owned by the active organisation.

| Method | Path | Purpose / permission |
|---|---|---|
| POST | `/api/auth/register-overseer` | Create the first Overseer account and organisation |
| POST | `/api/auth/register-client` | Accept an email-bound, single-use Client invitation |
| POST | `/api/auth/login` | Start a server-managed session |
| POST | `/api/auth/logout` | Revoke the current session |
| GET | `/api/auth/me` | Read current account and organisation context |
| GET | `/api/organisations/current` | Read current membership |
| GET | `/api/organisations/members` | List members (Overseer) |
| POST | `/api/organisations/invitations` | Issue an invitation (Overseer) |
| POST | `/api/organisations/device-credentials` | Issue/rotate a device credential (Overseer) |
| GET, POST | `/api/organisations/devices` | List or manually register devices (Overseer) |
| PATCH | `/api/organisations/devices/{device_id}` | Change the display name or assigned member (Overseer) |
| GET | `/api/organisations/device-credentials` | List credential metadata; optional `device_id` (Overseer) |
| POST | `/api/organisations/device-credentials/{credential_id}/revoke` or `/rotate` | Revoke or replace a credential (Overseer) |

Clients can `GET /api/client/overview`, `/api/client/account`, `/api/client/monitoring-policy`, `/api/client/devices`, `/api/client/devices/{device_id}`, and its `/status` and `/telemetry` subpaths. Device lookups require both organisation and current owner. Stage 2 API verification: [88 passing tests](../TEST_RESULTS.md).

Passwords are Argon2id hashed. Session and device credentials are stored as hashes; device credentials are returned only once. Device ingestion binds the credential to a server-side organisation and device ID. It rejects synthetic events and submitted device IDs that do not match the authenticated device.

## Device enrolment and Windows collector contract

All examples are JSON over HTTPS to the organisation-approved API origin (HTTP loopback for local tests only). Angle-bracketed values are placeholders. The collector has three operations: redeem a code, send a heartbeat, and submit an authorised security event. No endpoint supplies executable instructions.

### Dashboard operations

| Method and path | Access | Request / response |
|---|---|---|
| `POST /api/devices/enrolment-codes` | Overseer session + CSRF | `{ "owner_user_id": "<active member>", "ttl_minutes": 15 }`; both optional. `{}` authorises the issuing Overseer's own computer. `201` returns `code_id`, one-time plaintext `code`, `owner_user_id`, UTC `expires_at`. |
| `GET /api/devices/enrolment-codes` | Overseer | `{ "items": [...], "total": n }` for the current organisation. Each item includes `code_id`, `owner_user_id`, `owner_full_name`, `created_at`, `expires_at`, `revoked_at`, `used_at`, `used_device_id`, `status` (`pending`, `expired`, `revoked`, `used`). `?include_history=false` returns pending codes only. No secret is listed. |
| `POST /api/devices/enrolment-codes/{code_id}/revoke` | Overseer + CSRF | No body. `200 { "code_id": "...", "status": "revoked" }`; repeating a revocation is safe. `404` for a foreign/missing code, `409` for a used or expired code. Revoke an enrolled **credential** instead if the code has already been used. |
| `GET /api/client/enrolment-codes` | Client session | Only the current member's pending `code_id`, `created_at`, `expires_at`, plus `total` and `installation_instructions`. No code, credential or recoverable verifier. |

The default lifetime is 15 minutes (`SENTINEL_ENROLMENT_CODE_TTL_MINUTES`, range 5–60). `code_id` is a public reference, not a redeemable code. The owning organisation and member are fixed when the code is issued. The assignee and issuing Overseer must still be active members at redemption.

### 1. Redeem once

`POST /api/devices/enrol` — `Content-Type: application/json`. Send no session cookie, CSRF token or previous device credential.

```json
{
  "code": "<one-time code>",
  "computer_name": "Records laptop",
  "hostname": "records-01",
  "operating_system": "Windows 11",
  "collector_version": "1.0.0"
}
```

Only `code` is required (string, 1–96 characters). The other fields are optional display metadata: printable computer name and OS (1–120 characters), hostname (1–253; first character alphanumeric, remaining characters alphanumeric or `._-`), collector version (1–32, alphanumeric or `._+-`). Unknown fields, including a device ID, organisation, member, MAC address or serial number, are rejected. The hostname is not an identity credential. Identical hostnames can enrol independently.

`201 Created`, `Cache-Control: no-store`:

```json
{
  "device_id": "<new server UUID>",
  "device_credential": "<one-time device bearer secret>",
  "heartbeat_interval_seconds": 60
}
```

**Collector storage contract (for Stage 4):** persist the ID and approved server origin together with the credential, atomically, before starting transmission. Protect the secret with Windows Credential Manager or DPAPI scoped to the collector's OS identity and a restricted ACL. Never write it to plaintext configuration, command-line arguments, logs, crash reports or telemetry. Discard the enrolment code after use. Do not follow redirects to another origin carrying credentials; validate the TLS certificate. No administrative account credentials are needed.

### 2. Send a heartbeat

`POST /api/collector/heartbeat` with `X-Device-Credential: <device bearer secret>`. Send `{}` or any subset of the four metadata fields above. Omitted/null fields keep their current values. The body cannot choose a device or supply the heartbeat timestamp.

`200 OK`:

```json
{
  "device_id": "<authenticated UUID>",
  "last_heartbeat": "2026-12-01T12:00:00.123456+00:00",
  "heartbeat_interval_seconds": 60
}
```

Use the returned interval. Registration starts at `Unknown`; a recent server-received collector heartbeat reports `Online`; after 180 seconds by default it becomes `Not reporting`. A newer disconnection or a revoked credential also marks it `Not reporting`. The interval and timeout are configurable (`SENTINEL_COLLECTOR_HEARTBEAT_INTERVAL_SECONDS`, `SENTINEL_COLLECTOR_OFFLINE_AFTER_SECONDS`). Existing evidence-based device heartbeats retain their 30-second status window. Collector heartbeats update platform metadata without appending evidence or advancing its checkpoint.

### 3. Submit a security event

`POST /api/events` with the same `X-Device-Credential`. The following is a complete minimal example of a Windows System Error/Critical event:

```json
{
  "event_id": "<stable UUID for this event>",
  "scenario_id": "live",
  "device_id": "<assigned UUID>",
  "source_id": "windows-system",
  "source_type": "windows_endpoint",
  "source_sequence": 1,
  "timestamp": "2026-12-01T12:00:05Z",
  "event_type": "system_error_event",
  "severity": "high",
  "description": "Windows System error event 41",
  "metadata": {
    "record_id": 121,
    "windows_event_id": 41,
    "provider": "Disk"
  }
}
```

Replace the placeholders before transmission. `event_id`, `device_id`, `source_id` are 1–128 characters in `[A-Za-z0-9._:-]`. `source_sequence` is a nonnegative signed 64-bit integer; keep a durable, increasing-by-one sequence per device/source and deliver events in order. Timestamps must include a timezone (year 2000–2100). `description` is required (1–2,000 characters). `severity`: `low`, `medium`, `high`, `critical`. Optional: `username` and `session_id` (≤128), `source_ip` (≤64), `metadata` (JSON object, default `{}`) and `synthetic` (must be false, default false). Windows collectors use `scenario_id: "live"` and `source_type: "windows_endpoint"`.

The Windows collector reports up to five recent System Error/Critical events on its first poll, then up to 25 new records per heartbeat interval. It sends event ID, provider, timestamp and severity, not the full event message or username. Only transmit categories authorised by the organisation's monitoring policy. The API accepts these event types:

| Category | `event_type` values |
|---|---|
| Reporting | `device_heartbeat`, `device_disconnection` |
| Authentication and accounts | `successful_login`, `failed_login`, `unusual_login`, `impossible_travel_login`, `privilege_change`, `account_created`, `account_disabled`, `authorized_administrative_activity` |
| File activity summaries | `normal_file_access`, `sensitive_file_access`, `file_created`, `file_modified` |
| Process lifecycle | `process_start`, `process_termination` |
| Network summaries | `network_connection`, `dns_query`, `approved_vpn_activity`, `unusual_outbound_data_transfer` |
| System health | `system_error_event` |

Report security event summaries only. Do not submit file contents, keystrokes, screenshots, passwords, tokens or unrelated personal data. The default request limit for enrolment, heartbeat and event submission is 65,536 bytes. Event metadata limits: 16,384 UTF-8 JSON bytes, depth 5, at most 50 keys per object/200 total, arrays up to 100 entries, keys ≤64 and string values ≤2,000 characters. Credential-like metadata keys are rejected. Collectors must minimise values before sending; validation does not guarantee that text is free of personal data.

`201 Created` returns `{ "duplicate": false, "event_id": "...", "chain_sequence": 1, "event_hash": "<SHA-256>", "provenance": "live_device" }`. Heartbeats and events share the default limit of 600 submissions per device per minute per server process.

### Failures, revocation and retry

Errors include `detail`. Event schema validation may return a list of field errors; enrolment and heartbeat schema errors return a generic detail without echoing inputs.

| Status | Collector behaviour |
|---|---|
| `401` | Enrolment: code invalid, expired, used, revoked or its membership is no longer valid. Stop and contact the Overseer. Heartbeat/events: credential missing, expired, revoked or invalid. Stop sending and retire the credential; do not attempt automatic re-enrolment. |
| `403` | Wrong device on event, synthetic live submission, or browser session/old credential presented for enrolment. Stop the offending operation. |
| `409` | The response includes the submitted `event_id` and `classification`: `duplicate_submission` for a repeated event ID or `duplicate_source_sequence` for a different ID using the same device/source sequence. The server does not compare payloads. Retire a known identical replay; retain ambiguous conflicts for review. |
| `413`, `422` | Request too large or invalid fields/category. Correct or quarantine locally; do not repeatedly resend unchanged data. |
| `429` | Back off. Code guessing defaults to ten failed checks per source address per 15 minutes, persisted across restarts. Honour `Retry-After` when supplied. |
| `503`, other `5xx`, timeout or connection failure | For events, use a bounded protected local queue and capped exponential backoff with jitter (e.g. 1 s up to 5 min). Retry **the same ID, sequence and payload**; a checkpoint failure can occur after the row was committed. Surface persistent checkpoint failures to the Overseer for explicit reconciliation. Retry heartbeats without replaying obsolete ones. |

Enrolment is **not** an idempotent credential-retrieval operation. If the response is lost or storing the credential fails, the Overseer checks the code history, revokes the credential for any resulting device and issues a fresh code. There is no plaintext recovery API. Rotation/revocation blocks future uses of the previous credential on both transmission endpoints; evidence already received is retained.

## Live organisation APIs

Every endpoint below is scoped to the authenticated organisation's live data realm.

| Method | Path | Purpose / permission |
|---|---|---|
| POST | `/api/events` | Ingest validated live evidence (device credential) |
| GET | `/api/events` | Paginated/filterable live evidence |
| GET | `/api/events/{event_id}` | Get owned evidence |
| GET | `/api/devices` | List organisation devices |
| GET | `/api/devices/{device_id}` | Get an owned device |
| POST | `/api/integrity/verify` | Verify and record live-chain verification (Overseer) |
| POST | `/api/integrity/checkpoint/reconcile` | Explicit recovery after a failed checkpoint write; refuses an inconsistent chain (Overseer) |
| GET | `/api/integrity/status` | Read live-chain verification |
| GET | `/api/dashboard/stats` | Read organisation dashboard values |
| GET | `/api/scenarios` | List available synthetic scenario definitions |
| GET | `/api/ai/status` | Read model configuration status only |
| POST | `/api/investigations` | Create an investigation snapshot from organisation evidence |
| GET | `/api/investigations` | List organisation investigations |
| GET | `/api/investigations/{id}` | Get an owned investigation |
| GET | `/api/investigations/{id}/graph` | Get its evidence dependency graph |
| GET | `/api/investigations/{id}/claims` | Get deterministic claim states |
| GET | `/api/investigations/{id}/recovery` | Get recovery-source recommendations |
| POST | `/api/investigations/{id}/revalidate` | Refresh a stale evidence snapshot |
| POST | `/api/investigations/{id}/stress-test` | Apply an evidence exclusion, verified sandbox result, or labelled hypothetical contradiction |
| POST | `/api/investigations/{id}/stress-test/reset` | Restore the saved stress-test state |
| POST | `/api/investigations/{id}/stress-test/add-alternative` | Re-include verified snapshot evidence |
| POST | `/api/evaluations/baseline` | Run or report pending for a synthetic AI-only comparison |
| GET | `/api/organisation/state` | Read simulated virtual-organisation state |
| POST | `/api/organisation/reset` | Reset virtual state; preserves evidence and response audit (Overseer) |
| POST | `/api/organisation/sync` | Sync verified synthetic snapshot sessions (Overseer) |
| GET | `/api/responses/options?investigation_id={id}` | Read simulated actions and virtual targets |
| POST | `/api/responses/preview` | Produce a read-only policy and impact preview |
| POST | `/api/responses/evaluate` | Persist a deterministic decision and proposal audit |
| POST | `/api/responses/execute` | Execute an allowlisted action in virtual state after human approval and policy recheck (Overseer) |
| GET | `/api/responses/audit?investigation_id={id}` | Read organisation response audit |
| GET | `/api/reports` | List organisation reports |
| POST | `/api/reports` | Generate a report from an owned investigation |
| GET | `/api/reports/{report_id}` | Get an owned report |

Investigation, report, evidence, device and response data are resolved only inside the active organisation's stores. Guessed IDs belonging to another organisation are not returned.

## Demonstration and sandbox APIs

Demonstration mode is explicit (`SENTINEL_DEMO_MODE=true`) and defaults off. Startup rejects the combination of production environment and enabled demo mode. Demo data is stored in an organisation-specific realm separate from live data.

Demo investigations, evaluations, reports, response and virtual organisation routes use the same operations as the live routes with `/api/demo` in place of `/api`. The demo dashboard, integrity verification and checkpoint reconciliation also use this prefix. All demo operations are Overseer-only and return `404` when demo mode is disabled:

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/simulation/start` | Generate a selected synthetic scenario in the demo realm |
| POST | `/api/simulation/stop` | Stop the latest running scenario and preserve its evidence |
| POST | `/api/simulation/reset` | Stop active runs; preserve synthetic evidence |
| GET | `/api/demo/events` | Read synthetic demo evidence |
| GET | `/api/demo/devices` | Read synthetic demo devices |
| GET | `/api/demo/integrity/status` | Verify the demo evidence chain |
| POST | `/api/demo/tamper` | Modify a record only in the demo sandbox copy |
| POST | `/api/demo/remove-evidence` | Remove a record only from the demo sandbox copy |
| POST | `/api/demo/restore` | Restore the demo sandbox from the demo vault |
| POST | `/api/demo/verify` | Verify the demo sandbox copy |

The live-realm sandbox is separate and also Overseer-only. `/api/sandbox/tamper` accepts an optional `{ "event_id": "..." }`; `/api/sandbox/remove-evidence`, `/api/sandbox/restore` and `/api/sandbox/verify` affect or verify only that organisation's sandbox copy. None modifies original evidence.

## Security and response constraints

All session-authenticated mutations use CSRF protection. No client-supplied organisation, account role, or device identity is trusted to select a tenant. Client roles cannot issue credentials/invitations, reset virtual organisation state, modify sandbox copies, start simulations, verify-and-record live integrity, or execute response actions.

Response execution accepts only `REVOKE_SUSPICIOUS_SESSION`. The request must include `human_approved: true`; execution rechecks investigation freshness, evidence integrity, deterministic claim support, contradictions and exact virtual target. It changes virtual state only. No real remote containment is implemented.

AI provider configuration/status responses do not disclose keys. Non-synthetic evidence is not sent externally by default. AI output remains a proposal and does not override deterministic evidence validation.
