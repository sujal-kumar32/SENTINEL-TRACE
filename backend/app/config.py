import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend" / ".env")
load_dotenv(ROOT / ".env")

def configured_path(name, default):
    value = os.getenv(name)
    if not value:
        return default
    path = Path(value)
    return path if path.is_absolute() else ROOT / path

DB_PATH = configured_path("SENTINEL_DB_PATH", ROOT / "backend" / "data" / "sentinel.db")
CHECKPOINT_PATH = configured_path("SENTINEL_CHECKPOINT_PATH", ROOT / "backend" / "data" / "checkpoint.json")
HMAC_SECRET_VALUE = os.getenv("SENTINEL_HMAC_SECRET")
HMAC_SECRET = HMAC_SECRET_VALUE.encode() if HMAC_SECRET_VALUE else None
INGESTION_TOKEN = os.getenv("SENTINEL_INGESTION_TOKEN")
CORS_ORIGINS = [x.strip() for x in os.getenv("SENTINEL_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")]

def validate_security_settings():
    if not HMAC_SECRET or len(HMAC_SECRET) < 32:
        raise RuntimeError("SENTINEL_HMAC_SECRET must contain at least 32 characters.")
    if not INGESTION_TOKEN or len(INGESTION_TOKEN) < 16:
        raise RuntimeError("SENTINEL_INGESTION_TOKEN must contain at least 16 characters.")
