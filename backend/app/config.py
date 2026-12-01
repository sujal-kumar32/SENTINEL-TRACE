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
CORS_ORIGINS = [x.strip() for x in os.getenv("SENTINEL_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")]
AI_PROVIDER = os.getenv("AI_PROVIDER", "opencode").strip().lower()
AI_ENABLED = os.getenv("AI_ENABLED", "true").strip().lower() == "true"
OPENCODE_API_KEY = os.getenv("OPENCODE_API_KEY")
OPENCODE_BASE_URL = os.getenv(
    "OPENCODE_BASE_URL",
    "https://opencode.ai/inference/openai/v1",
).rstrip("/")
OPENCODE_MODEL = os.getenv("OPENCODE_MODEL", "deepseek-v4.1-flash").strip()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
ANTHROPIC_BASE_URL = os.getenv(
    "ANTHROPIC_BASE_URL", "https://api.anthropic.com",
).rstrip("/")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "").strip()
AI_TIMEOUT_SECONDS = int(os.getenv("AI_TIMEOUT_SECONDS", "30"))
AI_MAX_OUTPUT_TOKENS = int(os.getenv("AI_MAX_OUTPUT_TOKENS", "2048"))
AI_ALLOW_NON_SYNTHETIC = os.getenv("AI_ALLOW_NON_SYNTHETIC", "false").strip().lower() == "true"

# Backward-compatible aliases. Gemini startup is no longer required.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
GEMINI_TIMEOUT = AI_TIMEOUT_SECONDS
GEMINI_MAX_OUTPUT_TOKENS = AI_MAX_OUTPUT_TOKENS
GEMINI_ALLOW_NON_SYNTHETIC = AI_ALLOW_NON_SYNTHETIC
PLATFORM_DB_PATH = configured_path(
    "SENTINEL_PLATFORM_DB_PATH", ROOT / "backend" / "data" / "platform.db",
)
TENANT_DATA_ROOT = configured_path(
    "SENTINEL_TENANT_DATA_ROOT", ROOT / "backend" / "data" / "tenants",
)
AUTH_COOKIE_SECURE = os.getenv("SENTINEL_AUTH_COOKIE_SECURE", "false").strip().lower() == "true"
APP_ENV = os.getenv("SENTINEL_ENV", "development").strip().lower()
DEMO_MODE_ENABLED = os.getenv(
    "SENTINEL_DEMO_MODE",
    "true" if APP_ENV != "production" else "false",
).strip().lower() == "true"
AUTH_SESSION_TTL_HOURS = int(os.getenv("SENTINEL_AUTH_SESSION_TTL_HOURS", "12"))
AUTH_INVITATION_TTL_HOURS = int(os.getenv("SENTINEL_AUTH_INVITATION_TTL_HOURS", "24"))
AUTH_LOGIN_ATTEMPT_LIMIT = int(os.getenv("SENTINEL_AUTH_LOGIN_ATTEMPT_LIMIT", "10"))
AUTH_LOGIN_WINDOW_MINUTES = int(os.getenv("SENTINEL_AUTH_LOGIN_WINDOW_MINUTES", "15"))
INGEST_RATE_LIMIT_PER_MINUTE = int(
    os.getenv("SENTINEL_INGEST_RATE_LIMIT_PER_MINUTE", "600")
)
MAX_EVENT_REQUEST_BYTES = int(
    os.getenv("SENTINEL_MAX_EVENT_REQUEST_BYTES", "65536")
)
MAX_METADATA_BYTES = int(os.getenv("SENTINEL_MAX_METADATA_BYTES", "16384"))
MAX_METADATA_DEPTH = int(os.getenv("SENTINEL_MAX_METADATA_DEPTH", "5"))
ENROLMENT_CODE_TTL_MINUTES = int(
    os.getenv("SENTINEL_ENROLMENT_CODE_TTL_MINUTES", "15")
)
ENROLMENT_ATTEMPT_LIMIT = int(
    os.getenv("SENTINEL_ENROLMENT_ATTEMPT_LIMIT", "10")
)
ENROLMENT_ATTEMPT_WINDOW_MINUTES = int(
    os.getenv("SENTINEL_ENROLMENT_ATTEMPT_WINDOW_MINUTES", "15")
)
COLLECTOR_HEARTBEAT_INTERVAL_SECONDS = int(
    os.getenv("SENTINEL_COLLECTOR_HEARTBEAT_INTERVAL_SECONDS", "60")
)
COLLECTOR_OFFLINE_AFTER_SECONDS = int(
    os.getenv("SENTINEL_COLLECTOR_OFFLINE_AFTER_SECONDS", "180")
)

if not 1 <= GEMINI_TIMEOUT <= 120:
    raise ValueError("GEMINI_TIMEOUT must be between 1 and 120 seconds.")
if not 256 <= GEMINI_MAX_OUTPUT_TOKENS <= 8192:
    raise ValueError("GEMINI_MAX_OUTPUT_TOKENS must be between 256 and 8192.")
if not 1 <= AI_TIMEOUT_SECONDS <= 120:
    raise ValueError("AI_TIMEOUT_SECONDS must be between 1 and 120 seconds.")
if not 256 <= AI_MAX_OUTPUT_TOKENS <= 8192:
    raise ValueError("AI_MAX_OUTPUT_TOKENS must be between 256 and 8192.")
if AUTH_SESSION_TTL_HOURS < 1 or AUTH_SESSION_TTL_HOURS > 168:
    raise ValueError("SENTINEL_AUTH_SESSION_TTL_HOURS must be between 1 and 168.")
if AUTH_INVITATION_TTL_HOURS < 1 or AUTH_INVITATION_TTL_HOURS > 168:
    raise ValueError("SENTINEL_AUTH_INVITATION_TTL_HOURS must be between 1 and 168.")
if AUTH_LOGIN_ATTEMPT_LIMIT < 1 or AUTH_LOGIN_WINDOW_MINUTES < 1:
    raise ValueError("Login rate-limit settings must be positive.")
if INGEST_RATE_LIMIT_PER_MINUTE < 1 or MAX_EVENT_REQUEST_BYTES < 1024:
    raise ValueError("Ingestion limits must be positive and the request limit at least 1024 bytes.")
if MAX_METADATA_BYTES < 256 or not 1 <= MAX_METADATA_DEPTH <= 10:
    raise ValueError("Metadata limits are invalid.")
if not 5 <= ENROLMENT_CODE_TTL_MINUTES <= 60:
    raise ValueError("SENTINEL_ENROLMENT_CODE_TTL_MINUTES must be between 5 and 60.")
if not 1 <= ENROLMENT_ATTEMPT_LIMIT <= 100:
    raise ValueError("SENTINEL_ENROLMENT_ATTEMPT_LIMIT must be between 1 and 100.")
if not 1 <= ENROLMENT_ATTEMPT_WINDOW_MINUTES <= 1440:
    raise ValueError("SENTINEL_ENROLMENT_ATTEMPT_WINDOW_MINUTES must be between 1 and 1440.")
if not 10 <= COLLECTOR_HEARTBEAT_INTERVAL_SECONDS <= 3600:
    raise ValueError("SENTINEL_COLLECTOR_HEARTBEAT_INTERVAL_SECONDS must be between 10 and 3600.")
if COLLECTOR_OFFLINE_AFTER_SECONDS <= COLLECTOR_HEARTBEAT_INTERVAL_SECONDS:
    raise ValueError("SENTINEL_COLLECTOR_OFFLINE_AFTER_SECONDS must exceed the heartbeat interval.")
if APP_ENV == "production" and not AUTH_COOKIE_SECURE:
    raise RuntimeError("SENTINEL_AUTH_COOKIE_SECURE must be true in production.")
if APP_ENV == "production" and DEMO_MODE_ENABLED:
    raise RuntimeError("SENTINEL_DEMO_MODE must be false in production.")

def validate_security_settings():
    if not HMAC_SECRET or len(HMAC_SECRET) < 32:
        raise RuntimeError("SENTINEL_HMAC_SECRET must contain at least 32 characters.")
