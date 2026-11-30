# AI Usage

## Tools
- GitHub Copilot/Copilot CLI was used to create and validate the Phase 1 implementation.

## Actual development tasks
- Created the FastAPI, SQLite, integrity and simulation backend structure
- Created the React and Tailwind dashboard
- Created the standalone synthetic event generator
- Created test, architecture and setup documentation

## External libraries
- FastAPI, Uvicorn, Pydantic, python-dotenv, requests, Pytest
- React, Vite, Tailwind CSS, Lucide React, Axios, Three.js

## Verification status
- Backend Pytest: 18 passed during the 2026-11-30 Phase 1 acceptance audit.
- Frontend Vite production build: passed during the 2026-11-30 audit; a non-blocking bundle-size warning remains.
- Follow-up archive and fresh-vault setup: legacy database/checkpoint plus WAL/SHM sidecars were copied with matching SHA-256 checksums; new random local secrets were generated without printing them.
- Fresh vault initialized with a valid empty checkpoint; Scenario B ingested 5 synthetic events; the same records and valid integrity status persisted after backend restart.
- Final Pytest run: 18 passed, 2 FastAPI deprecation warnings.
- Final frontend production build: passed; bundle-size warning left unchanged by request.
- Browser verification from the prior audit confirmed WebGL2 rendering/rotation and a guided navigation button. Follow-up zoom, node hover/click, and all guided buttons remain pending manual verification; exact steps are in `TEST_RESULTS.md`.
