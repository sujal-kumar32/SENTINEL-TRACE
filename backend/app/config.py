import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

def configured_path(name, default):
    value = os.getenv(name)
    if not value:
        return default
    path = Path(value)
    return path if path.is_absolute() else ROOT / path

DB_PATH = configured_path("SENTINEL_DB_PATH", ROOT / "backend" / "data" / "sentinel.db")
CHECKPOINT_PATH = configured_path("SENTINEL_CHECKPOINT_PATH", ROOT / "backend" / "data" / "checkpoint.json")
HMAC_SECRET = os.getenv("SENTINEL_HMAC_SECRET", "development-only-change-me").encode()
INGESTION_TOKEN = os.getenv("SENTINEL_INGESTION_TOKEN", "sentinel-demo-token")
CORS_ORIGINS = [x.strip() for x in os.getenv("SENTINEL_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")]
