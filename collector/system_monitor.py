import os
import platform
import shutil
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


def allowed_windows_events(device_id, source_sequence):
    events = []
    if platform.system() == "Windows":
        try:
            import subprocess
            output = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-EventLog -LogName System -Newest 5 -EntryType Error,Critical "
                    "| Select-Object TimeGenerated,EventID,Source | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if output.stdout.strip():
                events.append({
                    "event_id": str(uuid.uuid4()),
                    "scenario_id": "live",
                    "device_id": device_id,
                    "source_id": f"{device_id}-windows-system",
                    "source_type": "windows_endpoint",
                    "source_sequence": source_sequence,
                    "timestamp": utc_now(),
                    "event_type": "system_error_event",
                    "severity": "medium",
                    "username": None,
                    "session_id": None,
                    "source_ip": None,
                    "description": "Selected Windows system Error/Critical event summary",
                    "metadata": {"windows_event_summary": output.stdout[:4000]},
                    "synthetic": False,
                })
        except (OSError, subprocess.SubprocessError):
            pass
    return events
