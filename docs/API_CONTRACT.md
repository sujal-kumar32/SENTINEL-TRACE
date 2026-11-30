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
| POST | `/api/demo/tamper` | Modify isolated sandbox copy |
| POST | `/api/demo/remove-evidence` | Remove isolated sandbox record |
| POST | `/api/demo/restore` | Restore isolated sandbox |

Ingestion requires `X-Ingestion-Token` matching `SENTINEL_INGESTION_TOKEN`.
