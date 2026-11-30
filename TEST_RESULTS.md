# Phase 1 Acceptance Audit

Audit performed 2026-11-30 against an isolated audit database. The regular local evidence database was not used for destructive tests.

## Automated checks

- Backend Pytest: **18 passed**, with 2 FastAPI startup-event deprecation warnings.
- Frontend production build: **Passed**; Vite transformed 1,638 modules. The bundle-size warning was not optimized, as requested.

## Acceptance results

| Criterion | Result | Evidence |
|---|---|---|
| Backend starts with configured security values | PASS | Isolated Uvicorn startup and API checks succeeded |
| Backend tests | PASS | `python -m pytest -q`: 18 passed |
| Frontend starts | PASS | Browser loaded the dashboard; Vite page returned HTTP 200 |
| Frontend production build | PASS | `npm run build` completed successfully |
| Scenario A | PASS | Simulator sent 3 events, including a heartbeat; backend returned all three |
| Scenario B | PASS | Simulator sent 5 events, including a heartbeat; backend returned all five |
| Scenario C | PASS | Simulator sent 4 events, including a heartbeat; backend returned all four |
| Duplicate event handling | PASS | Automated test confirms duplicate event IDs do not create duplicate evidence |
| Device heartbeat and disconnection states | PASS | Fresh heartbeat reported Online; stop generated a synthetic disconnection and reported Not reporting |
| Persistence after simulator disconnection | PASS | Stop added a disconnection record while preserving all previously received evidence |
| Persistence after backend restart | PASS | Same 16 event IDs and hashes remained; chain and checkpoint verified after restart |
| SHA-256 chain verification | PASS | Full 16-record chain returned verified |
| HMAC checkpoint verification | PASS | Valid checkpoint accepted; deliberately altered HMAC rejected as integrity failure |
| Modified sandbox evidence | PASS | Verification reported modification; original vault IDs and hashes were unchanged |
| Missing sandbox evidence | PASS | Verification reported chain/sequence/checkpoint violations; original vault remained unchanged |
| Sandbox restore | PASS | Restore endpoint completed without altering the original evidence vault |
| Frontend-to-backend data | PASS | Browser dashboard loaded 9 actual events and backend-derived event/integrity counts |
| WebGL rendering | PASS | Browser showed a canvas backed by WebGL2 (`WebKit WebGL`) |
| WebGL rotation | PASS | Canvas screenshots differed over time while automatic rotation was enabled |
| WebGL zoom | NOT TESTED | No reliable post-change browser interaction result recorded |
| WebGL hover labels | NOT TESTED | Node positions were adjusted after the initial pointer probe; interaction was not rerun |
| WebGL node selection | NOT TESTED | No reliable post-change click result recorded |
| Guided workflow button | PASS | Browser click navigated to Evidence Integrity |
| Source secret scan | PASS | No real secret found; `.env` is absent, production hard-coded secret/token defaults were removed, and `.env.example` contains placeholders only |
| Missing security configuration | PASS | Startup validation rejects absent/too-short HMAC and ingestion keys |
| Fake/dummy display review | PASS | Arbitrary decorative vault bars were removed; Phase 2 modules are labelled planned and no AI findings are fabricated |
| Legacy local vault consistency | FAIL (archived) | Its 4 records (sequences 1–4) still disagree with its sequence-1 checkpoint; original files were preserved unchanged for investigation |
| Setup instructions | PASS | README documents Windows setup and required security configuration |

## Audit fixes made

- Prevented backend startup from regenerating an existing checkpoint, which could have concealed database loss/modification.
- Made checkpoint verification fail when its HMAC is invalid.
- Removed production fallback HMAC and ingestion credentials; startup now requires configured values.
- Fixed ingestion of simulator-generated timestamps and loaded configuration from `backend/.env`.
- Fixed event-list pagination returning an empty list despite a nonzero total.
- Connected the simulation start endpoint to actual synthetic event generation for all three scenarios.
- Made scenarios emit explicit heartbeat records and device stop emit a synthetic disconnection record; monitor status now uses heartbeat age and disconnection evidence.
- Added source-sequence gap checks and prevented test database writes from replacing the production checkpoint.
- Used SQLite's backup API for sandbox copies and fixed sandbox cleanup on Windows.
- Removed the misleading hard-coded vault activity graphic.

## Follow-up blocker resolution — 2026-11-30

- **Legacy vault archive:** archived `sentinel.db`, `checkpoint.json`, and SQLite WAL/SHM sidecars under `backend/data/archive/2026-11-30/`. SHA-256 checksums of each archive copy matched its original. No original file was overwritten or deleted. The historical mismatch remains preserved for investigation.
- **Secret configuration:** created `backend/.env` with cryptographically random local HMAC/token values. Values were not printed. Configuration was confirmed to load as 64-byte HMAC material and a 43-character ingestion token. `.env` and the archive directory are explicitly ignored.
- **Fresh vault initialization:** `backend/data/demo-vault.db` and `demo-vault-checkpoint.json` were created separately. Initial verification returned 0 records, a valid empty chain and an authenticated checkpoint at sequence 0.
- **Scenario B:** the simulator sent 5 synthetic events, including a heartbeat. Backend returned all 5; the chain and HMAC checkpoint verified.
- **Restart:** after stopping and restarting Uvicorn using the local `.env`, the same 5 records remained and both chain and checkpoint verified.
- **Final backend tests:** **18 passed**, 2 deprecation warnings.
- **Final frontend production build:** **Passed**; the non-critical bundle warning was left unchanged.
- **Manual WebGL checks:** browser automation was unavailable for this follow-up, so use the manual steps below. Zoom, drag, hover labels, node selection and all three guided buttons are **NOT TESTED** after the node repositioning.

## Remaining verification notes

- The archived legacy vault still contains a checkpoint/database mismatch; the new configured demo vault is independent and verified.
- Guided workflow button navigation was browser-tested previously; rerun the three buttons manually against the new configured vault.
- FastAPI reports two deprecation warnings for `on_event`; they do not fail startup, tests or API calls.
- The production bundle has a size warning; it was intentionally not optimized per audit instructions.

## Manual browser verification

1. Start the backend and frontend using the README commands and open `http://localhost:5173` in a WebGL-enabled desktop browser.
2. On Overview, confirm the dashboard displays 5 events and a verified evidence chain.
3. In the 3D globe, left-drag to rotate and use the mouse wheel over the globe to zoom.
4. Hover each glowing Evidence, Integrity and Checkpoint node; confirm its tooltip appears. Click each node and confirm the FOCUS label and matching guided step update.
5. Click the guided buttons: “Review preserved evidence” should open Cyber Black Box; “Check the cryptographic chain” should open Evidence Integrity; “Confirm device reporting” should open Device Monitor.
6. On Incident Simulation, select Scenario B and click Start simulation. Confirm new synthetic events appear, then stop the device and confirm evidence remains.

## Phase 2 final verification - 2026-11-30

These results are newer than the Phase 1 audit entries above and describe the current Phase 2 implementation.

- **Full backend suite:** `python -m pytest -q` - **45 passed**, with 2 FastAPI `on_event` deprecation warnings. Gemini was disabled in the test process to prevent outbound requests.
- **Frontend production build:** `npm --prefix frontend run build` - **passed**. The existing bundle-size warning remains non-critical and was not optimized.
- **Whitespace validation:** `git diff --check` - **passed**.
- **Live API and vault:** backend health returned `healthy`; the original vault had 27 records, a valid HMAC checkpoint, and a verified SHA-256 chain with no violations.
- **Verify Evidence UI:** clicked in the browser; it displayed that 27 records were checked and the chain and checkpoint were valid. The verification history is recorded without changing the evidence records.
- **Sandbox UI:** tampering was detected as an altered record and a checkpoint mismatch. Restore Sandbox then refreshed the isolated copy to 27 records and returned `verified`; the original vault remained verified and unchanged.
- **Investigation workflow:** the browser-generated Scenario B was investigated using deterministic claims and an evidence graph. Excluding the outbound-transfer evidence downgraded dependent claims; restoring it as an alternative returned the claim to its prior supported state.
- **Interactive frontend:** browser checks confirmed React Flow node selection, zoom and pan; Three.js globe rendering, zoom, drag/rotation, hover labels and node selection; and all three guided workflow buttons.
- **Live Gemini API diagnosis:** The key can list and access `gemini-3.8-flash`; Google says `gemini-2.5-flash` is no longer available to new users. The installed SDK 1.75.0 used a legacy Interactions request format, which Google rejected and explicitly required SDK 2.0+. The backend now uses SDK 2.x and the Interactions API, sends a JSON Schema response format, keeps Pydantic validation locally, and sets `store=false`. A synthetic-only request now reaches Google's quota handling but is blocked with HTTP 429: the free tier has reached its 20-request daily limit. No further live generation was made. A successful response requires quota reset or an account plan with available quota; the UI labels configuration as “Gemini configured,” not “Gemini available.”
- **Dependency validation:** The backend suite passes with `google-genai` 2.34.0 and Pydantic 2.14.4. `pip check` reports an unrelated pre-existing environment conflict: installed Streamlit 1.67.0 requires Starlette >=0.46.0, while this backend's FastAPI 0.115.6 environment has Starlette 0.41.3.
- **Historical local-data caveat:** during earlier verification, the prior 13-record local demo state unexpectedly reset to empty. Its cause was not established, and that exact dataset was not recovered. The current 27-record vault is verified; this historical issue is not a current hash-chain failure.

Phase 2 deterministic investigation and integrity workflows are verified for demonstration. Live Gemini behavior and recovery of the earlier local dataset remain unverified; response eligibility remains simulation-only.

## Phase 3 implementation verification

- **Focused response/report tests:** `python -m pytest -q tests/test_phase3_response.py` - **13 passed**. Coverage includes read-only preview, explicit approval, simulated-only session revocation, repeated execution rejection, evidence loss and contradictions, stale/wrong/inactive targets, integrity failure at evaluation and execution recheck, synthetic-only sync, audit persistence, organisation reset isolation, report persistence and report API retrieval.
- **Full backend suite:** `python -m pytest -q` - **58 passed**, with 2 existing FastAPI startup-event deprecation warnings.
- **Frontend production build:** `npm --prefix frontend run build` - **passed** with the existing Vite chunk-size warning.
- **Whitespace validation:** `git diff --check` - **passed**.
- **API routes:** the restarted backend returned healthy with 27 records at startup; OpenAPI contained the organisation, response and report routes. The simulated organisation initialized with 11 sample entities.
- **Browser workflow:** Reports generated, displayed and persisted a JSON report. Response Center revalidated a stale investigation, synced verified synthetic sessions, previewed a supported exact-session revocation, recorded the policy proposal, and completed explicit human-approved simulated revocation. Audit showed PROPOSED, APPROVED and EXECUTED; the virtual session and connection changed to `REVOKED_SIMULATION` and `CLOSED_SIMULATION`. No host or network actions were performed.
- **Evidence vault:** During validation, an additional five-record synthetic Scenario B sequence appeared for `device-alpha` (14:35:43–14:37:43 UTC). I did not initiate scenario generation. The records were preserved; no reset or deletion was performed. The active vault now has **32 records**, with a verified chain, valid HMAC checkpoint and zero violations. The active checkpoint fingerprint differs from the pre-Phase-3 baseline because the chain advanced; the historic database-file fingerprint therefore also does not match.
- **Gemini live baseline:** remains pending/unavailable because the current account quota is exhausted; no additional live request was made.

The implemented simulation and report workflows passed the listed checks. The live Gemini baseline remains untested after quota exhaustion. Real-world containment remains intentionally unsupported.
