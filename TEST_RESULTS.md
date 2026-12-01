# Stage 3 secure device enrolment — 2026-12-01

| Verification | Result | Executed check |
|---|---|---|
| Full backend suite | **PASS** | `cd backend; python -m pytest -q` on the current worktree: **130 passed**, two existing FastAPI startup-event deprecation warnings. Test setup uses temporary platform, tenant, fallback vault and checkpoint paths. |
| Frontend production build | **PASS** | `npm --prefix frontend run build`: 1,665 modules; Vite's existing >500 kB minified chunk warning remains. |
| Enrolment lifecycle | **PASS** | `tests/test_device_enrolment.py`: member and Overseer self-enrolment, unknown/expired/used/revoked codes, invalid assignments, current membership recheck, distinct UUIDs and credentials even with identical hostnames. |
| Atomicity and guessing protection | **PASS** | Six simultaneous requests for one code: one `201`, five `401`; exactly one device, credential and redemption audit. Injected audit-write failure rolled everything back and retry succeeded. Failed guesses reached `429` and redemption recovered after the window. |
| Role, tenant and secret boundaries | **PASS** | Denied cross-organisation assignment, enumeration and revocation; denied Client administration, missing CSRF and collector-supplied identity fields. Verifiers and device secrets absent from listing/audit output; plaintext secrets absent from the database dump. |
| Collector and evidence | **PASS** | Registered device submits heartbeat and live event. Wrong device ID, revoked credential, oversized streaming request and excess heartbeats rejected. Heartbeat/registration/revocation preserve original event contents, hashes and checkpoint bytes. |
| Missing checkpoint or lost evidence | **PASS** | `test_missing_checkpoint_recovery_and_shortened_tail_refusal`: a missing checkpoint blocked the next append; explicit reconciliation restored the original bytes. After removal of the final evidence row in the isolated test vault, both append and reconciliation refused to replace the checkpoint. |
| Existing installation upgrade | **PASS** | Reapplied platform initialisation twice to a temporary pre-enrolment registry; the existing device, owner, user session and credential still worked. |
| Local browser workflow | **PASS** | Headless Chrome, production frontend build and isolated loopback Uvicorn. From the landing page, an Overseer signed in, selected a member, generated/copied a code, viewed expiry, revoked it and issued another. The assigned Client saw the pending reference and instructions; a peer Client and a separate organisation saw no pending code. |
| Sign-in and organisation creation | **PASS** | Chrome successfully created an Overseer organisation, opened the dashboard, logged out to sign-in, and signed back in using the created account. |
| OpenCode model catalog and connection | **PASS** | The configured key was not disclosed. Model catalog and connection discovery returned HTTP 200. |
| OpenCode live generation | **FAIL — entitlement/limit** | Paid DeepSeek variant returned HTTP 402; explicit free variant returned HTTP 429. Deterministic fallback remained active. |
| Browser after redemption | **PASS** | A direct HTTP client redeemed the second code and sent a heartbeat and one live event. Chrome showed the registered computer/OS/version, owned telemetry and `Online` status. Overseer revoked the credential in the UI; next heartbeat returned `401`, Client refreshed to `Not reporting`, the original event still verified. No browser page errors observed. |
| Previous historical archive | **FAIL — historical result** | The previously recorded four-record archive mismatch is preserved. It was not repaired or re-audited in this stage. |
| Windows collector executable and DPAPI | **PASS** | Fixed PyInstaller's missing collector search path/output directory, corrected DPAPI `DATA_BLOB` typing, isolated offline queues per device, fixed the collector heartbeat interval, made delivery failures visible, and added bounded Windows System Error/Critical event collection without full event messages or usernames. The rebuilt `collector/dist/SentinelTraceCollector.exe` is 14,425,574 bytes; SHA-256 `19a9644ab584961b9d48cf84ade68714d7d1175314ff0c63f213be075ce1136c`. Collector regression tests pass. The executable is unsigned; physical endpoint monitoring remains untested. |
| Anthropic provider integration | **PASS (mocked API)** | Validated provider dispatch, status key secrecy, Messages API URL/headers/body, structured JSON schema validation, token usage parsing and sanitized auth/billing/quota errors. No live Claude API request was made. |
| Real Windows collector, production and independent review | **NOT TESTED** | No physical Windows enrolment, DPAPI credential redemption, real endpoint collection or public deployment was exercised. No live Claude API call or production load test was performed. |

**Readiness:** PASS for beginning Stage 4 integration against the documented collector API. Production readiness is not established.

## Complete local site simulation - 2026-12-01

| Verification | Result | Observed outcome |
|---|---|---|
| Current backend suite | **PASS** | `python -m pytest -q --tb=short`: 116 passed; two existing FastAPI deprecation warnings. |
| Current frontend production build | **PASS** | `npm --prefix frontend run build`: 1,665 modules built. Existing Vite warning for a minified chunk over 500 kB remains. |
| Overseer and Client authentication | **PASS** | Local browser sign-in, sign-out, session persistence, Client invitation/acceptance, and role-specific navigation worked. |
| Client device and connection views | **PASS** | The assigned test device appeared only for its Client; status correctly showed Not reporting, no heartbeat, zero preserved events, and revoked credentials. |
| Device ownership and credentials | **PASS** | Device registration, owner assignment/reassignment/unassignment, enrolment-code generation/revocation, credential issue/rotation/revocation returned expected success statuses. No device credential remains active. |
| Synthetic demonstration and evidence workflows | **PASS** | Scenario generation, evidence verification, sandbox tamper detection/restoration, investigation and deterministic stress/revalidation actions, simulated response approval/execution/reset, and report generation completed. Simulation reset preserved the six synthetic records. |
| Client-side and server-side validation | **PASS** | Browser accepted a valid device ID and rejected an invalid one. A server-side password mismatch returned HTTP 422 and displayed readable text without a React render error. |
| Client invitation routing | **PASS** | Reproduced the 422 caused by an empty invitation token (minimum length 32). Without a token, the UI explains that an Overseer invitation link is required and hides the registration form. With a token-shaped query after signing in as an Overseer, the browser showed the Client acceptance form instead of the prior dashboard; the placeholder token was not submitted. |
| Invitation to an existing Client | **FAIL** | The API returned `201` and created a redundant single-use invitation for an already active synthetic Client. No invitation-revocation control is exposed; this test invitation expires automatically. |
| Report JSON download | **NOT TESTED** | Report generation and display succeeded, but browser automation did not capture a completed download event. |
| OpenCode live inference | **FAIL - entitlement** | The live inference request returned HTTP 402. Deterministic investigation output remained available; no successful live model response is claimed. |
| Physical collector, public deployment, and production verification | **NOT TESTED** | No physical endpoint enrollment/collection, public deployment, production browser run, or independent security review was performed. |

The local test organisation retains its synthetic demonstration evidence, generated report, and response audit history. No live evidence was added or deleted. The test device remains assigned to the synthetic Client and has no active credential. One redundant invitation created during validation remains until automatic expiry; its token is not reproduced here. These local results do not establish production readiness.

# Stage 2 acceptance gate — 2026-12-01

**PASS:** `cd backend; python -m pytest -q` ran 88 tests (the previous 85 plus three explicit regressions), with two FastAPI `on_event` warnings. **PASS:** `npm --prefix frontend run build` completed with the Vite chunk-size warning.

| Direct API check | Result | Evidence in `backend/tests/test_stage2_security.py` |
|---|---|---|
| Two Clients in one organisation cannot read each other's devices or telemetry | PASS | `test_client_to_client_device_and_telemetry_isolation` |
| Cross-organisation access and Client restrictions on investigations, reports and responses | PASS | `test_overseer_cross_organisation_resource_access_is_denied`, `test_client_scope_own_devices_telemetry_and_denied_org_wide_routes` |
| Revoking and rotating credentials stops the old credential | PASS | `test_credential_lifecycle_revocation_rotation_and_org_boundary` |
| Demo → investigation → stress test → approved simulated response → report | PASS | `test_full_demo_workflow_investigation_stress_response_and_report` |
| Concurrent first ingestion and chain appends | PASS after fix | `test_concurrent_live_ingestion_serialises_chain_appends`: 16 accepted, contiguous sequences, verified final checkpoint. Previously concurrent requests returned 503 during first-store creation or the interval between append and checkpoint publication. |
| Failed checkpoint write and explicit recovery | PASS | `test_checkpoint_write_failure_blocks_ingestion_and_reconciles` preserves the committed row, blocks another append, reconciles, then accepts the next sequence. `test_checkpoint_consistency_blocks_ingestion_until_explicit_reconcile` rejects a broken chain. |
| Original evidence retained | PASS | Sandbox restore, simulation reset, stress-test and virtual response checks also run in `test_platform_tenant_security.py`, `test_phase2.py` and `test_phase3_response.py`. |

# Historical multi-tenant security verification

This earlier 74-test verification predates the Stage 2 gate above.

## Results

| Check | Result | Evidence |
|---|---|---|
| Full backend suite | **PASS** | `python -m pytest -q`: 74 passed, 2 existing FastAPI startup-event deprecation warnings |
| Frontend production build | **PASS** | `npm --prefix frontend run build` completed; existing Vite chunk-size warning remains |
| Simulator syntax | **PASS** | `python -m py_compile simulator\event_generator.py` |
| Authenticated simulator | **PASS** | Ran Scenario C through the authenticated demo API in a temporary isolated backend; 4 synthetic events created |
| Unauthenticated API rejection | **PASS** | Direct API tests reject unauthenticated evidence, investigation, report, sandbox, simulation and response requests |
| Role authorization | **PASS** | Direct API tests reject Client access to Overseer-only invitation, device, simulation, demo, sandbox, integrity-verification and response-execution operations |
| Organisation A/B data isolation | **PASS** | Direct API tests cover evidence, devices, investigations, reports, response IDs, demo data, live sandbox and independently verified checkpoints |
| Simulation reset preserves evidence | **PASS** | Direct API tests confirm reset stops runs and retains original synthetic records |
| Session logout invalidation | **PASS** | Auth test confirms the server-side session is revoked and subsequent `/api/auth/me` returns 401 |
| Credential/session secrecy | **PASS** | Tests verify session/device credentials are not returned by unrelated APIs and device credential storage is hashed |
| Two-organisation browser check | **PASS (local only)** | Separate Org A and Org B accounts were created; each had an Overseer and invited Client. Scenario A created three demo records in Org A; Org B showed zero. Both Client dashboards hid Overseer-only navigation; logout returned to sign-in and consumed invitation URLs were removed. |
| Archived legacy evidence | **FAIL (pre-existing archive)** | The preserved four-record archive's historical chain/checkpoint did not verify during pre-migration inventory. It was not regenerated or rewritten. |
| Production deployment readiness | **NOT TESTED** | No production environment, independent security review, deployment configuration review or penetration test was performed. |

Public deployment readiness is **NOT ESTABLISHED**. The browser check used temporary local databases and does not constitute independent verification.

## Caveats at the time of the 74-test verification

- Two existing FastAPI `on_event` deprecation warnings remain.
- Vite reports a minified JavaScript chunk larger than 500 kB.
- Device credential rotation revokes the previous credential, but there is no separate listing/revocation endpoint yet.
- Legacy databases are retained outside tenant APIs; organization ownership was not inferred or migrated.

---

# Historical Phase 1 Acceptance Audit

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
