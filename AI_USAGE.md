# AI Usage

## Tools
- GitHub Copilot/Copilot CLI was used to implement and validate the Phase 1 and Phase 2 code changes.

## Actual development tasks
- Created the FastAPI, SQLite, integrity and simulation backend structure
- Created the React and Tailwind dashboard
- Created the standalone synthetic event generator
- Created test, architecture and setup documentation
- Implemented deterministic claim templates, evidence revalidation, graph serialization, stress-test isolation and response eligibility scaffolding
- Added structured Gemini Investigator/Skeptic integrations, privacy gating, schema/reference validation and deterministic-only mode
- Added investigation APIs, React Flow workspace, comparative evaluation harness and focused tests
- Added deterministic evidence-gated response policy, virtual-organisation containment, append-only response audit and investigation reports
- Updated setup, architecture, API, test and Evidence Survival Engine documentation

## External libraries
- FastAPI, Uvicorn, Pydantic, python-dotenv, requests, Pytest
- React, Vite, Tailwind CSS, Lucide React, Axios, Three.js, React Flow
- NetworkX and Google Gen AI SDK

## Verification status
- The Phase 1 acceptance results remain historical; current combined tests and frontend build are recorded in `TEST_RESULTS.md`.
- Gemini's SDK integration has been exercised with mocked SDK responses and a synthetic-only live request. The live request reached Google but returned HTTP 429 because the free-tier daily quota was exhausted; no successful live generation has been verified. See `TEST_RESULTS.md`.
- The new AI integration is optional; deterministic findings remain functional without Gemini credentials.
- Browser verification of the new React Flow investigation workflow is recorded separately from build/API tests and must not be inferred from them.
- Gemini output is not treated as ground truth. The Investigator and Skeptic may use the same underlying model and are not guaranteed to be independently correct.
- Phase 3 response actions use deterministic backend policy and explicit human approval, and can affect only the separate virtual organisation. Reports distinguish deterministic claims from optional AI proposals.
- The synthetic comparative evaluation harness reports deterministic metrics and leaves the Gemini-only baseline pending when quota or availability prevents a live run; this session did not make another Gemini request.
