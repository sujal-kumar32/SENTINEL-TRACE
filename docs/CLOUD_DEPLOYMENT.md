# Cloud deployment preparation

No public deployment is claimed or performed.

## Prerequisites

- HTTPS and a reverse proxy or managed TLS.
- Persistent volume for the platform database and tenant directories.
- Persistent backup target for evidence/checkpoints.
- Restricted CORS origin list.
- `SENTINEL_ENV=production`.
- `SENTINEL_AUTH_COOKIE_SECURE=true`.
- `SENTINEL_DEMO_MODE=false`.
- Secure `SENTINEL_HMAC_SECRET`.
- Optional OpenCode variables with `AI_ALLOW_NON_SYNTHETIC=false`.

## Commands

```powershell
cd backend
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

```powershell
$env:VITE_API_URL="https://sentinel-backend.example"
npm --prefix frontend run build
```

SQLite is acceptable only for a controlled single-instance deployment with persistent storage and tested backups. Public deployment requires independent security review, HTTPS/cookie testing, backup restoration, restricted CORS and executable signing/distribution decisions.
