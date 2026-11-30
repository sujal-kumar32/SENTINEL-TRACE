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
- Updated setup, architecture, API, test and Evidence Survival Engine documentation

## External libraries
- FastAPI, Uvicorn, Pydantic, python-dotenv, requests, Pytest
- React, Vite, Tailwind CSS, Lucide React, Axios, Three.js, React Flow
- NetworkX and Google Gen AI SDK

## Verification status
- The Phase 1 acceptance results remain historical; current combined tests and frontend build are recorded in `TEST_RESULTS.md`.
- Gemini calls have been exercised with mocked SDK responses only. A live Gemini request was not made unless explicitly recorded in the current test results.
- The new AI integration is optional; deterministic findings remain functional without Gemini credentials.
- Browser verification of the new React Flow investigation workflow is recorded separately from build/API tests and must not be inferred from them.
- Gemini output is not treated as ground truth. The Investigator and Skeptic may use the same underlying model and are not guaranteed to be independently correct.
