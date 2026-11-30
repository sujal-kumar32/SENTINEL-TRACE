from datetime import datetime, timedelta, timezone
import uuid

SCENARIOS = {
    "A": {
        "name": "Normal employee activity",
        "description": "Ordinary logins and file access.",
        "ground_truth": "benign_normal_activity",
        "events": [
            ("successful_login", "low", "alice.james", "192.0.2.20", "Signed in from managed workstation", "normal login"),
            ("normal_file_access", "low", "alice.james", "192.0.2.20", "Opened project planning document", "normal file access"),
        ],
    },
    "B": {
        "name": "Suspected account compromise",
        "description": "Authentication anomalies, sensitive access and outbound transfer.",
        "ground_truth": "suspicious_account_compromise",
        "events": [
            ("failed_login", "medium", "sam.chen", "198.51.100.77", "Five failed login attempts", "authentication anomaly"),
            ("unusual_login", "high", "sam.chen", "198.51.100.77", "Login at unusual time from unfamiliar network", "authentication anomaly"),
            ("sensitive_file_access", "high", "sam.chen", "198.51.100.77", "Sensitive payroll folder accessed", "sensitive access"),
            ("unusual_outbound_data_transfer", "critical", "sam.chen", "198.51.100.77", "Large synthetic transfer to external address", "outbound transfer"),
        ],
    },
    "C": {
        "name": "Legitimate admin or VPN activity",
        "description": "Administrative activity with a benign explanation.",
        "ground_truth": "legitimate_administration",
        "events": [
            ("authorized_administrative_activity", "medium", "admin.robin", "203.0.113.40", "Approved VPN maintenance activity", "administrative"),
            ("privilege_change", "medium", "admin.robin", "203.0.113.40", "Temporary maintenance role granted", "administrative"),
            ("normal_file_access", "low", "admin.robin", "203.0.113.40", "Reviewed system configuration", "administrative"),
        ],
    },
}

def generate_scenario_events(scenario_id, device_id="device-alpha", source_sequence=1):
    scenario = SCENARIOS[scenario_id]
    source_id = f"{device_id}-{scenario_id}-{uuid.uuid4().hex[:8]}"
    session_id = f"session-{uuid.uuid4().hex[:8]}"
    timestamp = datetime.now(timezone.utc)
    events = []
    scenario_events = [
        ("device_heartbeat", "low", None, "192.0.2.10", "Synthetic device heartbeat", "device status"),
        *scenario["events"],
    ]
    for offset, (event_type, severity, username, source_ip, description, category) in enumerate(scenario_events):
        sequence = source_sequence + offset
        metadata = {"category": category, "simulated": True}
        if scenario_id == "B" and event_type == "unusual_outbound_data_transfer":
            metadata.update({
                "authorization_status": "denied",
                "destination_type": "external",
                "data_classification": "sensitive",
            })
        events.append({
            "event_id": str(uuid.uuid4()),
            "scenario_id": scenario_id,
            "device_id": device_id,
            "source_id": source_id,
            "source_type": "synthetic_endpoint",
            "source_sequence": sequence,
            "timestamp": timestamp + timedelta(seconds=offset * 30),
            "event_type": event_type,
            "severity": severity,
            "username": username,
            "session_id": session_id,
            "source_ip": source_ip,
            "description": description,
            "metadata": metadata,
            "synthetic": True,
        })
    return events
