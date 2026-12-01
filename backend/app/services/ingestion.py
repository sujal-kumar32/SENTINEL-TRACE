import json
import re
import threading
import time
from collections import defaultdict, deque

from ..config import (
    INGEST_RATE_LIMIT_PER_MINUTE,
    MAX_METADATA_BYTES,
    MAX_METADATA_DEPTH,
)


ALLOWED_EVENT_TYPES = {
    "device_heartbeat",
    "device_disconnection",
    "successful_login",
    "failed_login",
    "unusual_login",
    "impossible_travel_login",
    "normal_file_access",
    "sensitive_file_access",
    "unusual_outbound_data_transfer",
    "authorized_administrative_activity",
    "approved_vpn_activity",
    "privilege_change",
    "process_start",
    "process_termination",
    "network_connection",
    "dns_query",
    "file_created",
    "file_modified",
    "account_created",
    "account_disabled",
    "system_error_event",
}

ALLOWED_SOURCE_TYPES = {
    "windows_endpoint",
    "linux_endpoint",
    "macos_endpoint",
    "network_sensor",
    "identity_provider",
    "file_server",
    "vpn_gateway",
    "manual",
}

ALLOWED_SEVERITIES = {"low", "medium", "high", "critical"}

ALLOWED_LIVE_SCENARIOS = {"A", "B", "C", "live"}

DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
SOURCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|passwd|secret|token|credential|api[_-]?key|private[_-]?key|hmac|cookie|bearer)",
    re.IGNORECASE,
)


class IngestionRejected(ValueError):
    pass


class IngestionForbidden(IngestionRejected):
    pass


class IngestionRateLimited(RuntimeError):
    pass


def _walk_metadata(value, depth, budget):
    if depth > MAX_METADATA_DEPTH:
        raise IngestionRejected("Event metadata is nested too deeply.")
    if isinstance(value, dict):
        if len(value) > 50:
            raise IngestionRejected("Event metadata contains too many keys at one level.")
        for key, item in value.items():
            budget["keys"] += 1
            if budget["keys"] > 200:
                raise IngestionRejected("Event metadata contains too many keys.")
            if not isinstance(key, str) or len(key) > 64:
                raise IngestionRejected("Event metadata keys must be short strings.")
            if SENSITIVE_KEY_PATTERN.search(key):
                raise IngestionRejected("Event metadata must not contain credentials or secrets.")
            _walk_metadata(item, depth + 1, budget)
    elif isinstance(value, list):
        if len(value) > 100:
            raise IngestionRejected("Event metadata contains too many list entries.")
        for item in value:
            _walk_metadata(item, depth + 1, budget)
    elif isinstance(value, str):
        if len(value) > 2000:
            raise IngestionRejected("Event metadata contains an oversized string value.")
    elif value is None or isinstance(value, (bool, int, float)):
        return
    else:
        raise IngestionRejected("Event metadata contains an unsupported value type.")


def validate_metadata(metadata):
    if metadata is None:
        return {}
    if not isinstance(metadata, dict):
        raise IngestionRejected("Event metadata must be a JSON object.")
    _walk_metadata(metadata, 0, {"keys": 0})
    try:
        encoded = json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise IngestionRejected("Event metadata must be JSON serialisable.") from exc
    if len(encoded.encode("utf-8")) > MAX_METADATA_BYTES:
        raise IngestionRejected("Event metadata exceeds the configured size limit.")
    return metadata


def validate_live_event(event):
    if event.synthetic:
        raise IngestionForbidden("Live ingestion cannot submit synthetic demonstration events.")
    if not DEVICE_ID_PATTERN.fullmatch(event.device_id or ""):
        raise IngestionRejected("The device ID is not valid.")
    if not SOURCE_ID_PATTERN.fullmatch(event.source_id or ""):
        raise IngestionRejected("The source ID is not valid.")
    if event.source_type not in ALLOWED_SOURCE_TYPES:
        raise IngestionRejected("The source type is not permitted for live ingestion.")
    if event.event_type not in ALLOWED_EVENT_TYPES:
        raise IngestionRejected("The event type is not permitted for live ingestion.")
    if event.severity not in ALLOWED_SEVERITIES:
        raise IngestionRejected("The severity is not permitted for live ingestion.")
    if event.scenario_id not in ALLOWED_LIVE_SCENARIOS:
        raise IngestionRejected("The live scenario partition is not valid.")
    if event.timestamp.tzinfo is None or event.timestamp.utcoffset() is None:
        raise IngestionRejected("Event timestamps must include a UTC-compatible timezone.")
    if event.timestamp.year < 2000 or event.timestamp.year > 2100:
        raise IngestionRejected("The event timestamp is outside the accepted range.")
    if event.source_sequence < 0:
        raise IngestionRejected("The source sequence cannot be negative.")
    if len(event.description) > 2000:
        raise IngestionRejected("The event description is too large.")
    validate_metadata(event.metadata)
    return event


_rate_events = defaultdict(deque)
_rate_lock = threading.Lock()


def check_rate_limit(device_id):
    limit = INGEST_RATE_LIMIT_PER_MINUTE
    now = time.monotonic()
    cutoff = now - 60
    with _rate_lock:
        events = _rate_events[device_id]
        while events and events[0] <= cutoff:
            events.popleft()
        if len(events) >= limit:
            raise IngestionRateLimited(
                "This device has exceeded the live ingestion rate limit. Retry later."
            )
        events.append(now)


def reset_rate_limits():
    with _rate_lock:
        _rate_events.clear()
