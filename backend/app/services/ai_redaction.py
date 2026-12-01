import re


ALLOWED_METADATA_KEYS = {
    "category",
    "simulated",
    "authorization_status",
    "destination_type",
    "data_classification",
    "protocol",
    "port",
    "action",
    "result",
    "event_code",
    "process_name",
    "file_extension",
    "bytes_out",
    "bytes_in",
    "direction",
    "vpn",
    "maintenance_window",
    "change_reference",
    "ticket_id",
}

SENSITIVE_TEXT_PATTERNS = (
    re.compile(
        r"(?i)\b(password|passwd|secret|token|api[_-]?key|access[_-]?key|"
        r"private[_-]?key|hmac[_-]?secret|credential)\b\s*[:=]\s*[^\s,;]+"
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]+=*"),
    re.compile(r"(?i)\b(session|auth|access|refresh)[_-]?token\b\s*[:=]\s*[^\s,;]+"),
)


def redact_text(value, max_length=500):
    if value is None:
        return None
    text = str(value)[:max_length]
    for pattern in SENSITIVE_TEXT_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def _safe_metadata_value(value):
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_text(value, 300)
    if isinstance(value, list) and len(value) <= 20:
        return [
            redact_text(item, 200) if isinstance(item, str) else item
            for item in value
            if item is None or isinstance(item, (bool, int, float, str))
        ]
    return "[REDACTED]"


def sanitize_metadata(metadata):
    if not isinstance(metadata, dict):
        return {}
    return {
        key: _safe_metadata_value(value)
        for key, value in metadata.items()
        if key in ALLOWED_METADATA_KEYS
    }


def redact_event_for_ai(event):
    synthetic = bool(event.get("synthetic"))
    return {
        "event_id": event.get("event_id"),
        "timestamp": event.get("timestamp"),
        "event_type": event.get("event_type"),
        "severity": event.get("severity"),
        "device_id": event.get("device_id"),
        "source_id": event.get("source_id"),
        "source_type": event.get("source_type"),
        "session_id": event.get("session_id"),
        "username": (
            redact_text(event.get("username"), 128)
            if synthetic
            else "[identity-redacted]"
        ),
        "source_ip": (
            redact_text(event.get("source_ip"), 64)
            if synthetic
            else "[ip-redacted]"
        ),
        "description": redact_text(event.get("description"), 500),
        "metadata": sanitize_metadata(event.get("metadata")),
        "synthetic": synthetic,
    }


def redact_events_for_ai(events):
    return [redact_event_for_ai(event) for event in events]
