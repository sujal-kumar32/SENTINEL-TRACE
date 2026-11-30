# API Contract

All ingestion event timestamps are ISO-8601 UTC strings. Event IDs and device IDs are stable identifiers used by future AI analysis.

Important endpoints:

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Backend health |
| POST | `/api/events` | Validated evidence ingestion |
| GET | `/api/events` | Paginated filtering |
| GET | `/api/events/{event_id}` | Evidence detail |
| GET | `/api/devices` | Device reporting states |
| POST | `/api/integrity/verify` | Full verification |
| GET | `/api/integrity/status` | Latest verification result |
| GET | `/api/dashboard/stats` | Dashboard values |
| GET | `/api/scenarios` | Synthetic scenarios |
| POST | `/api/simulation/start` | Start demo state |
| POST | `/api/simulation/stop` | Stop demo state |
| POST | `/api/simulation/reset` | Reset synthetic data |
| POST | `/api/demo/tamper` | Modify an isolated sandbox copy; optional body `{ "event_id": "..." }` targets a record |
| POST | `/api/demo/remove-evidence` | Remove isolated sandbox record |
| POST | `/api/demo/restore` | Restore isolated sandbox |
| GET | `/api/ai/status` | Gemini configuration state only; no credentials returned |
| POST | `/api/investigations` | Create and persist an evidence snapshot and deterministic results |
| GET | `/api/investigations` | List saved investigation metadata |
| GET | `/api/investigations/{id}` | Get agents, validated claims, graph, recovery and response eligibility |
| GET | `/api/investigations/{id}/graph` | Serialized dependency graph |
| GET | `/api/investigations/{id}/claims` | Deterministic claim states |
| GET | `/api/investigations/{id}/recovery` | Recommended evidence sources |
| POST | `/api/investigations/{id}/revalidate` | Refresh stale evidence and reevaluate claims |
| POST | `/api/investigations/{id}/stress-test` | Exclude evidence, apply actual sandbox violations or add a labelled simulated contradiction |
| POST | `/api/investigations/{id}/stress-test/reset` | Restore the saved investigation's unmodified stress snapshot |
| POST | `/api/investigations/{id}/stress-test/add-alternative` | Re-include an existing verified snapshot record |
| POST | `/api/evaluations/baseline` | Run or report pending for a synthetic Gemini-only baseline |

Ingestion requires `X-Ingestion-Token` matching `SENTINEL_INGESTION_TOKEN`.

Investigation and stress-test bodies are Pydantic validated. Stress-test changes never update the source evidence table. `/api/ai/status` reports whether model/key configuration exists without returning either secret. Gemini calls require backend-only configuration and are skipped for non-synthetic evidence by default.
