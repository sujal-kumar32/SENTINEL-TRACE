# Test Results

## 2026-11-30

- Backend pytest: **14 passed**, 2 FastAPI deprecation warnings.
- Frontend production build: **Passed** with Vite; 1,636 modules transformed.
- Backend health check: **Passed** at `http://127.0.0.1:8000/api/health`.
- Synthetic HTTP ingestion: **Passed**; Scenario B sent 4 events to the backend.
- Dashboard data: **Passed**; 4 total events, 3 suspicious events and verified chain status.
- Stop simulation: **Passed**; dashboard reported the device as not reporting while all 4 evidence records remained.
- Isolated sandbox tamper: **Passed**; `/api/demo/verify` reported `record_modified` for the sandbox copy.
- Sandbox restore: **Passed**; original evidence vault remained unchanged.
