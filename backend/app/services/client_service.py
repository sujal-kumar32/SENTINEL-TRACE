from datetime import datetime, timezone

from ..database import connect
from .integrity import verify
from .auth_service import list_device_registry, reporting_status_for_heartbeat


class ClientDeviceNotFound(RuntimeError):
    pass


def _telemetry_rows(device_id=None):
    con = connect()
    try:
        query = """SELECT d.*, (SELECT e.event_type FROM evidence e WHERE e.device_id=d.device_id
                               ORDER BY e.chain_sequence DESC LIMIT 1) AS last_event_type FROM devices d"""
        if device_id is not None:
            query += " WHERE d.device_id=?"
        rows = con.execute(query, (device_id,) if device_id is not None else ())
        return {row["device_id"]: dict(row) for row in rows}
    finally:
        con.close()


def _reporting_status(telemetry, last_event_type):
    if not telemetry or not telemetry.get("last_heartbeat"):
        return "Unknown"
    if last_event_type == "device_disconnection":
        return "Not reporting"
    try:
        heartbeat = datetime.fromisoformat(
            str(telemetry["last_heartbeat"]).replace("Z", "+00:00")
        )
        age = (datetime.now(timezone.utc) - heartbeat).total_seconds()
    except (TypeError, ValueError):
        return "Unknown"
    return "Not reporting" if age >= 30 else "Online"


def _heartbeat_state(registry, telemetry):
    collector_time = registry.get("last_heartbeat")
    evidence_time = telemetry.get("last_heartbeat")
    last_type = telemetry.get("last_event_type")
    if collector_time:
        collector = datetime.fromisoformat(collector_time)
        if not evidence_time or collector >= datetime.fromisoformat(evidence_time):
            status = reporting_status_for_heartbeat(collector_time)
            if last_type == "device_disconnection" and datetime.fromisoformat(telemetry["last_received_event"]) >= collector:
                status = "Not reporting"
            return collector_time, status
    return evidence_time, _reporting_status(telemetry, last_type)


def _safe_device(registry, telemetry):
    telemetry = telemetry or {}
    last_heartbeat, status = _heartbeat_state(registry, telemetry)
    if registry["credential_status"] in {"revoked", "expired"} or registry["registration_status"] == "disabled":
        status = "Not reporting"
    return {
        "device_id": registry["device_id"],
        "display_name": registry["display_name"],
        "registration_status": registry["registration_status"],
        "credential_status": registry["credential_status"],
        "created_at": registry["created_at"],
        "updated_at": registry["updated_at"],
        "computer_name": registry.get("computer_name"),
        "hostname": registry.get("hostname"),
        "operating_system": registry.get("operating_system"),
        "collector_version": registry.get("collector_version"),
        "enrolled_at": registry.get("enrolled_at"),
        "last_heartbeat": last_heartbeat,
        "last_received_event": telemetry.get("last_received_event"),
        "total_received_events": telemetry.get("total_received_events", 0),
        "reporting_status": status,
    }


def _owned_device(user, device_id):
    items = list_device_registry(user.organisation_id, device_id=device_id, owner_user_id=user.user_id)
    if not items:
        raise ClientDeviceNotFound("Device not found.")
    return _safe_device(items[0], _telemetry_rows(device_id).get(device_id))


def overseer_devices(organisation_id, *, device_id=None, registry_only=False):
    telemetry = _telemetry_rows(device_id)
    items = []
    for registry in list_device_registry(organisation_id, device_id=device_id):
        row = telemetry.pop(registry["device_id"], {})
        items.append({**registry, **_safe_device(registry, row), "device_name": registry["display_name"]})
    if not registry_only:
        for row in telemetry.values():
            row["reporting_status"] = _reporting_status(row, row.pop("last_event_type"))
            items.append(row)
    return {"items": items, "total": len(items)}


def client_devices(user):
    items = []
    for registry in list_device_registry(user.organisation_id, owner_user_id=user.user_id):
        device_id = registry["device_id"]
        items.append(_safe_device(registry, _telemetry_rows(device_id).get(device_id)))
    result = {
        "items": items,
        "total": len(items),
        "data_realm": "live",
        "client_scoped": True,
    }
    if not items:
        result["empty_state"] = (
            "No device has been assigned to your account yet. "
            "Ask an Overseer in your organisation to register a device and assign it to you."
        )
    return result


def client_device(user, device_id):
    return _owned_device(user, device_id)


def client_device_status(user, device_id):
    device = _owned_device(user, device_id)
    return {
        "device_id": device["device_id"],
        "display_name": device["display_name"],
        "connection_status": device["reporting_status"],
        "last_heartbeat": device["last_heartbeat"],
        "last_received_event": device["last_received_event"],
        "total_received_events": device["total_received_events"],
        "credential_status": device["credential_status"],
        "registration_status": device["registration_status"],
        "collector_status": "enrolled" if device["enrolled_at"] else "not_enrolled",
        "collector_installation_available": False,
        "message": (
            "Collector installation is not available in this stage. "
            "Connection status uses the last heartbeat received for this device."
        ),
        "data_realm": "live",
    }


def _permitted_event(row, integrity, failed_ids):
    event_id = row["event_id"]
    if integrity["status"] == "verified":
        state = "verified"
    elif event_id in failed_ids:
        state = "integrity_failed"
    else:
        state = "unverified"
    return {
        "event_id": event_id,
        "timestamp": row["timestamp"],
        "receipt_timestamp": row["receipt_timestamp"],
        "event_type": row["event_type"],
        "severity": row["severity"],
        "source_type": row["source_type"],
        "description": row["description"],
        "integrity_status": state,
    }


def client_device_telemetry(user, device_id, page=1, page_size=50):
    device = _owned_device(user, device_id)
    con = connect()
    try:
        total = con.execute(
            """SELECT COUNT(*) AS n FROM evidence
               WHERE device_id=? AND synthetic=0 AND provenance='live_device'""",
            (device_id,),
        ).fetchone()["n"]
        rows = con.execute(
            """SELECT event_id,timestamp,receipt_timestamp,event_type,severity,
                      source_type,description
               FROM evidence
               WHERE device_id=? AND synthetic=0 AND provenance='live_device'
               ORDER BY chain_sequence DESC LIMIT ? OFFSET ?""",
            (device_id, page_size, (page - 1) * page_size),
        ).fetchall()
    finally:
        con.close()
    integrity = verify()
    failed_ids = {
        violation["event_id"]
        for violation in integrity["violations"]
        if violation.get("event_id")
        and violation["type"] in {"record_modified", "chain_break"}
    }
    result = {
        "device_id": device_id,
        "display_name": device["display_name"],
        "items": [_permitted_event(row, integrity, failed_ids) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
        "data_realm": "live",
        "client_scoped": True,
    }
    if total == 0:
        result["empty_state"] = "No permitted live telemetry has been received for this device yet."
    return result


def client_overview(user):
    devices = client_devices(user)
    online = sum(1 for item in devices["items"] if item["reporting_status"] == "Online")
    not_reporting = len(devices["items"]) - online
    return {
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "full_name": user.full_name,
        },
        "organisation": {
            "organisation_id": user.organisation_id,
            "name": user.organisation_name,
        },
        "membership": {
            "role": "client",
            "organisation_id": user.organisation_id,
            "organisation_name": user.organisation_name,
        },
        "device_summary": {
            "assigned": len(devices["items"]),
            "online": online,
            "not_reporting": not_reporting,
        },
        "devices": devices["items"],
        "empty_state": devices.get("empty_state"),
        "monitoring_policy": {
            "visibility": "Only devices explicitly assigned to your account are visible.",
            "telemetry": "Only permitted live telemetry from your assigned devices is returned.",
            "organisation_wide_data": "Organisation-wide evidence, investigations, reports, responses and audit records are not available to Client accounts.",
            "collector": "An Overseer may authorise enrolment. The Windows collector package is not available yet.",
        },
        "collector": {
            "available": False,
            "status": "enrolled" if any(item["enrolled_at"] for item in devices["items"]) else "not_enrolled",
            "message": "Collector installation is not available in this stage.",
        },
        "data_realm": "live",
        "client_scoped": True,
    }
