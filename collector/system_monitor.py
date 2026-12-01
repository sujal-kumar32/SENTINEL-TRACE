import json
import os
import platform
import uuid
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def base_metadata(computer_name=None):
    usage = None
    try:
        import psutil
        usage = {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "memory_percent": psutil.virtual_memory().percent,
            "storage_percent": psutil.disk_usage("/").percent,
            "storage_free_bytes": psutil.disk_usage("/").free,
        }
    except ImportError:
        usage = {}
    return {
        "computer_name": computer_name or os.environ.get("COMPUTERNAME") or platform.node(),
        "hostname": platform.node(),
        "operating_system": f"{platform.system()} {platform.release()}",
        "collector_version": "0.1.0",
        "system_usage": usage,
    }


def heartbeat_event(device_id, source_sequence):
    metadata = base_metadata()
    return {
        "event_id": str(uuid.uuid4()),
        "scenario_id": "live",
        "device_id": device_id,
        "source_id": f"{device_id}-collector",
        "source_type": "windows_endpoint",
        "source_sequence": source_sequence,
        "timestamp": utc_now(),
        "event_type": "device_heartbeat",
        "severity": "low",
        "username": None,
        "session_id": None,
        "source_ip": None,
        "description": "Authorised Sentinel Trace collector heartbeat",
        "metadata": metadata,
        "synthetic": False,
    }


def allowed_windows_events(device_id, source_sequence, last_record_id=None):
    if platform.system() != "Windows":
        return [], last_record_id

    import subprocess

    last_id = -1 if last_record_id is None else int(last_record_id)
    command = f"""
$lastRecordId = {last_id}
$latest = Get-WinEvent -LogName System -MaxEvents 1 -ErrorAction SilentlyContinue
$currentRecordId = if ($latest) {{ [long]$latest.RecordId }} else {{ [long]0 }}
$events = @()
if ($lastRecordId -lt 0) {{
    $events = @(Get-WinEvent -FilterHashtable @{{LogName='System'; Level=1,2}} `
        -MaxEvents 5 -ErrorAction SilentlyContinue |
        Sort-Object RecordId |
        Select-Object -First 5 `
            @{{Name='record_id';Expression={{[long]$_.RecordId}}}},
            @{{Name='event_id';Expression={{[int]$_.Id}}}},
            @{{Name='source';Expression={{[string]$_.ProviderName}}}},
            @{{Name='timestamp';Expression={{$_.TimeCreated.ToUniversalTime().ToString('o')}}}},
            @{{Name='level';Expression={{[int]$_.Level}}}})
    $cursor = $currentRecordId
}} elseif ($currentRecordId -lt $lastRecordId) {{
    $cursor = $currentRecordId
}} else {{
    $filter = "*[System[(Level=1 or Level=2) and (EventRecordID > $lastRecordId)]]"
    $events = @(Get-WinEvent -LogName System -FilterXPath $filter -ErrorAction SilentlyContinue |
        Sort-Object RecordId |
        Select-Object -First 25 `
            @{{Name='record_id';Expression={{[long]$_.RecordId}}}},
            @{{Name='event_id';Expression={{[int]$_.Id}}}},
            @{{Name='source';Expression={{[string]$_.ProviderName}}}},
            @{{Name='timestamp';Expression={{$_.TimeCreated.ToUniversalTime().ToString('o')}}}},
            @{{Name='level';Expression={{[int]$_.Level}}}})
    if ($events.Count -eq 25) {{
        $cursor = [long]$events[-1].record_id
    }} else {{
        $cursor = $currentRecordId
    }}
}}
[pscustomobject]@{{cursor=$cursor; events=@($events)}} | ConvertTo-Json -Compress -Depth 4
"""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            f"Could not query the Windows System event log ({type(exc).__name__})."
        ) from exc
    if result.returncode != 0:
        raise RuntimeError(
            f"Windows System event log query failed (exit code {result.returncode})."
        )
    try:
        response = json.loads(result.stdout)
        cursor = int(response["cursor"])
        records = response.get("events") or []
        if isinstance(records, dict):
            records = [records]
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Windows System event log returned invalid data.") from exc

    events = []
    for offset, record in enumerate(records):
        record_id = int(record["record_id"])
        event_id = int(record["event_id"])
        level = int(record["level"])
        events.append({
            "event_id": f"{device_id}-system-{record_id}",
            "scenario_id": "live",
            "device_id": device_id,
            "source_id": f"{device_id}-windows-system",
            "source_type": "windows_endpoint",
            "source_sequence": source_sequence + offset,
            "timestamp": record["timestamp"],
            "event_type": "system_error_event",
            "severity": "critical" if level == 1 else "high",
            "username": None,
            "session_id": None,
            "source_ip": None,
            "description": f"Windows System error event {event_id}",
            "metadata": {
                "record_id": record_id,
                "windows_event_id": event_id,
                "provider": str(record["source"]),
            },
            "synthetic": False,
        })
    return events, cursor
