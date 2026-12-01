# SENTINEL TRACE

**Evidence-Resilient AI Cyber Investigation and Response System**

Tagline: **Even when the system falls, the truth survives.**

SENTINEL TRACE is a defensive investigation prototype for NEXTGEN AI Hackathon 2026. It preserves synthetic security evidence, verifies integrity, and re-evaluates investigation claims when evidence is missing, excluded or changed in an isolated sandbox.

## Implemented functionality
- Synthetic cybersecurity event generator with scenarios A, B and C
- FastAPI event ingestion with validation, duplicate rejection and sequence metadata
- Independent SQLite evidence vault
- Canonical JSON hashing and hash-chain verification
- HMAC-SHA256 checkpoint stored separately from the evidence database
- Isolated tamper and removal demonstrations
- Online, not-reporting and unknown simulated device states
- Deterministic Evidence Survival Engine with explicit AND/OR evidence requirements
- Optional Anthropic Claude or OpenCode Investigator and Skeptic agents using validated JSON
- Evidence dependency graph, investigation snapshots and isolated stress testing
- Recovery-source recommendations and a simulation-only response eligibility result
- Isolated virtual organisation with evidence-gated response previews, approval and append-only audit events
- Persisted investigation reports built from deterministic claims, verified evidence summaries and response history
- Professional responsive dashboard with React Flow investigation graph
- Member-bound, single-use device enrolment, collector heartbeats and an owner-scoped Client portal

## Stack
- React, Vite, JavaScript, Tailwind CSS, Lucide React, Axios, Three.js, React Flow
- Python 3.13, FastAPI, Uvicorn, Pydantic, SQLite
- hashlib, hmac, python-dotenv, requests, NetworkX, Google Gen AI SDK
- Pytest

## Repository structure
```text
backend/app/          API, database and evidence services
backend/tests/        Automated Pytest coverage
simulator/            Synthetic event generator and scenarios
frontend/src/         Dashboard UI
docs/                 Architecture and API contract
```

## Windows 11 setup
Open PowerShell in the repository root.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
pip install -r simulator\requirements.txt
npm --prefix frontend install
if (-not (Test-Path backend\.env)) { Copy-Item backend\.env.example backend\.env }
```

Replace `SENTINEL_HMAC_SECRET` with a random value of at least 32 characters in `backend\.env`. The backend fails closed if it is missing or too short. For local demonstrations only, explicitly set `SENTINEL_DEMO_MODE=true`; keep it `false` in production. Production deployments must also set `SENTINEL_ENV=production` and `SENTINEL_AUTH_COOKIE_SECURE=true`, and use HTTPS. Do not expose this prototype publicly.

AI inference is optional. OpenCode remains the default provider. To use Claude, set `AI_PROVIDER=anthropic`, then configure `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` in `backend\.env`; the default API base is `https://api.anthropic.com`. A Claude Max subscription is separate from Anthropic API billing; use an API key from the Anthropic Console. Without a configured provider, deterministic investigation remains available. Live evidence is not sent externally unless `AI_ALLOW_NON_SYNTHETIC=true` is deliberately enabled after privacy review. Keep all provider keys in the backend environment, never in frontend files or source control.

The original inconsistent demonstration vault is preserved under `backend\data\archive\2026-11-30\`. Authenticated APIs use `SENTINEL_PLATFORM_DB_PATH` and `SENTINEL_TENANT_DATA_ROOT`. Legacy `SENTINEL_DB_PATH` and `SENTINEL_CHECKPOINT_PATH` are not the live stores for newly registered organisations.

## Run the application

Backend:
```powershell
cd backend
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Frontend:
```powershell
npm --prefix frontend run dev
```

Open `http://localhost:5173`. API documentation is at `http://127.0.0.1:8000/docs`.

## Enrol an authorised computer (Stage 3)

1. Sign in as an **Overseer**. Open **Live → Organisation → Add Device**. Select a member or leave **Myself (this Overseer)** selected.
2. Select **Generate Enrolment Code**, check the expiration and use **Copy Code**. Share it privately with the assigned member. The default lifetime is 15 minutes. **Pending enrolments → Revoke Enrolment Code** cancels an unused code.
3. The collector contract accepts the code at `POST /api/devices/enrol` and returns a new device ID and scoped credential once. **There is no Windows installer in this stage.** To exercise the API on an authorised test computer, use the [enrolment, heartbeat and event examples](docs/API_CONTRACT.md#device-enrolment-and-windows-collector-contract); no administrative password or browser session is sent.
4. Refresh the **Organisation** registry to see the assigned member, computer metadata, last heartbeat and reporting status. Open **Credentials → Revoke Device Credential** to stop future transmissions. Prior evidence remains in the vault.
5. An invited **Client** can open **Device Enrolment** for their own pending instructions, **My Devices** for permitted telemetry, **Connection Status** for heartbeats and **Monitoring Policy** for visibility rules.

Live enrolment works with demo mode off. The existing **Manual device registration** workflow remains available for previously configured devices.

## Run one synthetic scenario
Create an Overseer account in the dashboard and opt in to demo mode in `backend\.env`. With the backend running, use that account's credentials in the current PowerShell session:
```powershell
$env:SENTINEL_DEMO_EMAIL="overseer@example.com"
$env:SENTINEL_DEMO_PASSWORD="your-overseer-password"
python simulator\event_generator.py --once --scenario A
python simulator\event_generator.py --once --scenario B
python simulator\event_generator.py --once --scenario C
```

The authenticated simulator calls the organisation-scoped demo API; it cannot inject synthetic events into live evidence. `--once` starts one run for the dashboard to manage. For repeated runs:
```powershell
python simulator\event_generator.py --scenario B --device device-alpha
```

Press Ctrl+C to stop repeated runs; the simulator stops its current run and revokes its session. Simulation reset stops active runs but preserves demonstration evidence.

## Authentication and organisation isolation
Dashboard APIs require an authenticated organisation membership. Collector enrolment uses a one-time code; heartbeat and live event ingestion use the resulting organisation/device-bound credential. Overseers can also issue single-use Client invitations. Passwords are Argon2id-hashed; sessions are opaque server-side records delivered in HttpOnly cookies; session-authenticated mutations require the CSRF token in `X-CSRF-Token`.

Evidence, checkpoints, investigations, sandbox copies, response state, audits, reports and simulation data are stored under separate organisation directories. Live evidence and synthetic demonstration data use separate realms. Existing legacy databases and archived evidence have not been re-hashed or migrated into these stores; verified pre-migration copies are retained under `backend\data\security-backups\`. Review [docs/SECURITY.md](docs/SECURITY.md) for boundaries, limitations and verification status. This prototype is not certified or independently assessed for public deployment.

## Two-laptop demonstration
1. On the backend, set `SENTINEL_CORS_ORIGINS` to the exact trusted frontend origin and run Uvicorn on its local-network address.
2. Configure the frontend with `VITE_API_URL=http://BACKEND-IP:8000` and start it.
3. Use an authenticated Overseer account; issue a Client invitation for the second account if needed.
4. Restrict access to a trusted network. Use HTTPS for any non-local network and never expose this prototype publicly.

Example:
```powershell
$env:SENTINEL_BACKEND_URL="http://192.168.1.25:8000"
$env:SENTINEL_DEMO_EMAIL="overseer@example.com"
$env:SENTINEL_DEMO_PASSWORD="your-overseer-password"
python simulator\event_generator.py --once --scenario B
```

## Testing
```powershell
cd backend
python -m pytest -q
npm --prefix ..\frontend run build
```

Record executed outcomes in `TEST_RESULTS.md`; do not infer that a test passed until it is run.

## Integrity and limitations
SHA-256 detects modification and chain inconsistencies in a later verification. The HMAC checkpoint authenticates the stored checkpoint with a secret. This prototype checkpoint stored on the same server is not independent protection against complete server compromise. Hashing does not establish that an event is true or prevent direct database modification.

## Phase 2 safety notes
- AI summaries are proposals; deterministic rules and evidence integrity remain authoritative.
- The configured AI provider receives only verified, redacted evidence fields, not hashes, checkpoint keys, ingestion tokens, environment contents or scenario ground truth.
- Stress-test exclusions and simulated contradictions are stored in investigation snapshots, not the original evidence chain.
- Recovery sources are recommendations; no external system is queried.
- Response eligibility only describes whether an action may be simulated. No real remediation is executed.

## Phase 3 response safety
- The Response Center works only against a separate local virtual-organisation database.
- Session revocation requires fresh, integrity-verified synthetic evidence supporting both required deterministic claims, an exact matching active virtual session, and explicit human approval.
- Only `REVOKE_SUSPICIOUS_SESSION` can change virtual state. Other response options are previews only.
- Evidence loss, contradictory claims, stale investigations, integrity failures and target mismatches block execution. The original evidence vault is not modified by response actions or organisation reset.
- Reports preserve the investigation snapshot status and limitations; they do not imply real-world attribution or remediation.
- AI provider authentication or quota failures leave the deterministic investigation active. No AI results are fabricated.

See [docs/EVIDENCE_SURVIVAL_ENGINE.md](docs/EVIDENCE_SURVIVAL_ENGINE.md) for rule semantics and limitations.

## Security status
The Stage 2 gate passed 88 backend tests. Stage 3 passed 104, including checkpoint recovery; the current backend suite passes **128** tests. The frontend production build and isolated Chrome enrolment workflow passed. Anthropic integration is covered by mocked API tests; no live Claude API request has been made. See [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) and [TEST_RESULTS.md](TEST_RESULTS.md) for verification scope.

The multi-tenant foundation is implemented and covered by automated direct-API tests. Local browser checks used two organisations and both account roles. Production deployment readiness remains unverified; see [TEST_RESULTS.md](TEST_RESULTS.md) and [docs/SECURITY.md](docs/SECURITY.md). Real-world remediation, external account changes, firewall changes, process termination and unrestricted automatic execution remain intentionally out of scope.
