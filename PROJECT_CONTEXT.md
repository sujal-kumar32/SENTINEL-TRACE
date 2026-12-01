# SENTINEL TRACE project context

The application uses FastAPI, a React/Vite dashboard, a platform SQLite database for accounts and devices, and separate live and demo evidence stores for each organisation. New accounts do not inherit historical evidence. The Evidence Survival Engine and simulated response policy operate on the selected realm.

The final Stage 2 gate passed 88 backend tests and the frontend production build. Three added regressions cover same-organisation Client telemetry isolation, concurrent first ingestion and an actual checkpoint-write failure. The check matrix and historical results are in [TEST_RESULTS.md](TEST_RESULTS.md).

## Stage 3 handoff

**PASS — enrolment foundation.** Each code authorises one new computer for one active member of the issuing organisation, including the Overseer. Device IDs are server-generated UUIDs. Code redemption, registration, device credential issuance, consumption and audit commit together in the platform database. A revoked credential cannot send heartbeats or events. Heartbeats capture server receipt time and do not append evidence.

| Area | Implementation |
|---|---|
| Enrolment and heartbeat | `backend/app/routes/enrolment.py`, `backend/app/services/enrolment_service.py`, `backend/app/auth_schemas.py` |
| Platform storage and credential lifecycle | `backend/app/services/platform_store.py`, `backend/app/services/auth_service.py` |
| Device status and Client visibility | `backend/app/services/client_service.py`, `backend/app/routes/client.py` |
| Browser controls | `frontend/src/components/DeviceEnrolment.jsx`, `frontend/src/App.jsx` |
| Regression coverage | `backend/tests/test_stage2_security.py`, `backend/tests/test_device_enrolment.py` |

**Database changes:** additive `device_enrolment_codes` (binding, verifier, lifecycle) and `enrolment_attempts` (hashed source address and time). `device_registry` gains nullable `computer_name`, `hostname`, `operating_system`, `collector_version`, `enrolled_at`, `enrolment_code_id`, `last_heartbeat`. Existing sessions, membership, device IDs and credential hashes remain usable. Redemption reuses `device_credentials` and `platform_audit_log`. There is no Stage 3 evidence-row or checkpoint-format migration.

**Verification:** Stage 3 passed 104 backend tests; the current worktree passed all 115 and the Vite production build. Separate Chrome sessions exercised two organisations and two Clients. An HTTP client redeemed the code and sent the heartbeat and event; revocation in the dashboard stopped submissions and the original event still verified. A local collector build is recorded in [TEST_RESULTS.md](TEST_RESULTS.md). Physical cross-device operation, real Windows collector execution and live OpenCode generation remain **NOT TESTED**.

**Ready for Stage 4 collector development.** Implement only the three transmission operations in the [collector contract](docs/API_CONTRACT.md#device-enrolment-and-windows-collector-contract). Windows packaging, secure OS storage, installation, offline delivery/retry and deployment remain **NOT TESTED** on a real collector. The existing response feature remains simulation-only.
