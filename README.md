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
- Optional Gemini Investigator and Skeptic agents using structured, validated JSON
- Evidence dependency graph, investigation snapshots and isolated stress testing
- Recovery-source recommendations and a simulation-only response eligibility result
- Isolated virtual organisation with evidence-gated response previews, approval and append-only audit events
- Persisted investigation reports built from deterministic claims, verified evidence summaries and response history
- Professional responsive dashboard with React Flow investigation graph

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
Copy-Item backend\.env.example backend\.env
```

Replace `SENTINEL_HMAC_SECRET` with a random value of at least 32 characters and `SENTINEL_INGESTION_TOKEN` with a random value of at least 16 characters in `backend\.env`. The backend fails closed if either is missing or too short. Do not expose the backend publicly.

Gemini is optional. To enable it, configure `GEMINI_API_KEY` and `GEMINI_MODEL` in `backend\.env` using a model currently available to your Google Gen AI account. The backend uses the Google Gen AI SDK Interactions API and sends requests without server-side storage. `GEMINI_TIMEOUT` and `GEMINI_MAX_OUTPUT_TOKENS` are bounded settings. Requests are subject to the account's model quota and rate limits. Without credentials, deterministic investigation remains available and the UI explicitly reports deterministic-only mode. Non-synthetic records are not sent to Gemini unless `GEMINI_ALLOW_NON_SYNTHETIC=true` is deliberately enabled after reviewing data-handling requirements. Never place Gemini credentials in frontend files.

The original inconsistent demonstration vault is preserved under `backend\data\archive\2026-11-30\`. The current local `.env` points to a separate fresh demo vault at `backend\data\demo-vault.db` and its checkpoint; do not repoint the app to the archived files unless you are intentionally investigating them.

## Run the application

Backend:
```powershell
cd backend
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Frontend:
```powershell
npm --prefix frontend run dev
```

Open `http://localhost:5173`. API documentation is at `http://127.0.0.1:8000/docs`.

## Run one synthetic scenario
With the backend running:
```powershell
python simulator\event_generator.py --once --scenario A
python simulator\event_generator.py --once --scenario B
python simulator\event_generator.py --once --scenario C
```

For continuous generation:
```powershell
python simulator\event_generator.py --scenario B --device device-alpha
```

Press Ctrl+C to stop generation. The device will stop reporting while records remain in the evidence vault.

## Single-laptop fallback
Use `http://localhost:8000` and the token configured in `backend\.env`. The simulator sends events over HTTP to the backend.

## Two-laptop demonstration
1. On the trusted backend laptop, set `SENTINEL_CORS_ORIGINS` to the frontend origin and run Uvicorn on its local-network address.
2. Configure the frontend laptop with `VITE_API_URL=http://BACKEND-IP:8000` and run npm.
3. Set the simulator's `SENTINEL_BACKEND_URL` and `SENTINEL_INGESTION_TOKEN` to match the backend.
4. Restrict access to a trusted local network and never expose port 8000 publicly.

Example:
```powershell
$env:SENTINEL_BACKEND_URL="http://192.168.1.25:8000"
$env:SENTINEL_INGESTION_TOKEN="your-local-token"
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
- Gemini receives only verified evidence fields, not hashes, checkpoint keys, ingestion tokens, environment contents or scenario ground truth.
- Stress-test exclusions and simulated contradictions are stored in investigation snapshots, not the original evidence chain.
- Recovery sources are recommendations; no external system is queried.
- Response eligibility only describes whether an action may be simulated. No real remediation is executed.

## Phase 3 response safety
- The Response Center works only against a separate local virtual-organisation database.
- Session revocation requires fresh, integrity-verified synthetic evidence supporting both required deterministic claims, an exact matching active virtual session, and explicit human approval.
- Only `REVOKE_SUSPICIOUS_SESSION` can change virtual state. Other response options are previews only.
- Evidence loss, contradictory claims, stale investigations, integrity failures and target mismatches block execution. The original evidence vault is not modified by response actions or organisation reset.
- Reports preserve the investigation snapshot status and limitations; they do not imply real-world attribution or remediation.
- Gemini quota exhaustion leaves any live Gemini-only baseline marked pending/unavailable. No scores are fabricated.

See [docs/EVIDENCE_SURVIVAL_ENGINE.md](docs/EVIDENCE_SURVIVAL_ENGINE.md) for rule semantics and limitations.

## Next phase
Phase 3 implementation is in progress. Real-world remediation, external account changes, firewall changes, process termination and unrestricted automatic execution are intentionally out of scope.
