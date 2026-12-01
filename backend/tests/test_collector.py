import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def test_collector_persistent_queue_is_duplicate_safe(tmp_path):
    from collector.local_queue import PersistentQueue

    queue = PersistentQueue(tmp_path / "queue.jsonl")
    event = {"event_id": "event-1", "description": "heartbeat"}
    queue.add(event)
    assert queue.size() == 1
    queue.remove("event-1")
    assert queue.size() == 0
    reloaded = PersistentQueue(tmp_path / "queue.jsonl")
    assert reloaded.size() == 0


def test_collector_queue_limit_reports_gap(tmp_path):
    from collector.local_queue import PersistentQueue

    queue = PersistentQueue(tmp_path / "queue.jsonl", limit=1)
    queue.add({"event_id": "event-1"})
    with pytest.raises(RuntimeError, match="queue limit"):
        queue.add({"event_id": "event-2"})


def test_collector_heartbeat_has_unique_id_and_live_flags():
    from collector.system_monitor import heartbeat_event

    event = heartbeat_event("device-test", 7)
    assert event["scenario_id"] == "live"
    assert event["device_id"] == "device-test"
    assert event["source_sequence"] == 7
    assert event["synthetic"] is False
    assert event["event_type"] == "device_heartbeat"


def test_collector_waits_heartbeat_interval_after_delivery(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "collector"))
    from collector import main as collector_main

    monkeypatch.setattr(collector_main, "DEFAULT_QUEUE_PATH", tmp_path / "queue.jsonl")
    monkeypatch.setattr(collector_main, "load_config", lambda: {})
    monkeypatch.setattr(collector_main, "save_config", lambda values: None)
    monkeypatch.setattr(collector_main, "allowed_windows_events", lambda *args: ([], 0))
    collector = collector_main.Collector("http://backend", heartbeat_interval=60)
    collector.device_id = "device-test"
    collector.credential = "test-credential"
    collector.running = True
    waits = []

    class Sender:
        def __init__(self, *args):
            pass

        def send_event(self, event):
            collector.running = False
            return True

    monkeypatch.setattr(collector_main, "Sender", Sender)
    monkeypatch.setattr(collector_main.time, "sleep", waits.append)
    collector._loop()

    assert waits == [60]
    assert collector.queue.size() == 0


def test_collector_migrates_only_its_device_events_from_legacy_queue(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "collector"))
    from collector import main as collector_main
    from collector.local_queue import PersistentQueue

    legacy_path = tmp_path / "queue.jsonl"
    monkeypatch.setattr(collector_main, "DEFAULT_QUEUE_PATH", legacy_path)
    config = {"device_id": "device-current"}
    monkeypatch.setattr(collector_main, "load_config", lambda: config)
    monkeypatch.setattr(collector_main, "save_config", lambda values: config.update(values))

    legacy_queue = PersistentQueue(legacy_path)
    legacy_queue.add({
        "event_id": "current-1",
        "device_id": "device-current",
        "source_id": "device-current-collector",
        "source_sequence": 1,
    })
    legacy_queue.add({
        "event_id": "other-1",
        "device_id": "device-other",
        "source_sequence": 1,
    })
    legacy_queue.add({
        "event_id": "current-4",
        "device_id": "device-current",
        "source_id": "device-current-collector",
        "source_sequence": 4,
    })

    collector = collector_main.Collector("http://backend")

    assert [event["event_id"] for event in collector.queue.peek()] == [
        "current-1",
        "current-4",
    ]
    assert legacy_queue.size() == 3
    assert collector.source_sequence == 5
    assert Path(config["queue_path"]) == collector.queue.path


def test_collector_reports_delivery_failure_and_retries(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(ROOT / "collector"))
    from collector import main as collector_main

    monkeypatch.setattr(collector_main, "DEFAULT_QUEUE_PATH", tmp_path / "queue.jsonl")
    monkeypatch.setattr(collector_main, "load_config", lambda: {})
    monkeypatch.setattr(collector_main, "save_config", lambda values: None)
    monkeypatch.setattr(collector_main, "allowed_windows_events", lambda *args: ([], 0))
    collector = collector_main.Collector("http://backend", heartbeat_interval=60)
    collector.device_id = "device-test"
    collector.credential = "test-credential"
    collector.running = True
    waits = []

    class Sender:
        def __init__(self, *args):
            pass

        def send_event(self, event):
            raise RuntimeError("Live event was rejected (HTTP 403).")

    def sleep_and_stop(seconds):
        waits.append(seconds)
        collector.running = False

    monkeypatch.setattr(collector_main, "Sender", Sender)
    monkeypatch.setattr(collector_main.time, "sleep", sleep_and_stop)
    collector._loop()

    assert waits == [1]
    assert collector.queue.size() == 1
    assert "HTTP 403" in capsys.readouterr().err


def test_collector_sender_surfaces_network_failures_without_credentials(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "collector"))
    from collector import event_sender

    class Session:
        def post(self, *args, **kwargs):
            raise event_sender.requests.ConnectionError("private connection detail")

    monkeypatch.setattr(event_sender.requests, "Session", lambda: Session())
    sender = event_sender.Sender("http://backend", "test-device-credential")

    with pytest.raises(RuntimeError, match="ConnectionError") as error:
        sender.send_event({"event_id": "event-1"})

    assert "private connection detail" not in str(error.value)
    assert "test-device-credential" not in str(error.value)


def test_windows_system_error_events_are_minimized_and_sequenced(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "collector"))
    import subprocess

    from collector import system_monitor

    monkeypatch.setattr(system_monitor.platform, "system", lambda: "Windows")
    response = {
        "cursor": 125,
        "events": [
            {
                "record_id": 121,
                "event_id": 41,
                "source": "Disk",
                "timestamp": "2026-12-01T10:00:00Z",
                "level": 2,
                "message": "must not be included",
            },
            {
                "record_id": 125,
                "event_id": 6008,
                "source": "EventLog",
                "timestamp": "2026-12-01T10:01:00Z",
                "level": 1,
                "message": "must not be included",
            },
        ],
    }
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout=json.dumps(response),
        ),
    )

    events, cursor = system_monitor.allowed_windows_events(
        "device-test",
        source_sequence=4,
        last_record_id=120,
    )

    assert cursor == 125
    assert [event["source_sequence"] for event in events] == [4, 5]
    assert [event["severity"] for event in events] == ["high", "critical"]
    assert [event["event_type"] for event in events] == [
        "system_error_event",
        "system_error_event",
    ]
    assert events[0]["event_id"] == "device-test-system-121"
    assert events[0]["metadata"] == {
        "record_id": 121,
        "windows_event_id": 41,
        "provider": "Disk",
    }
    assert "must not be included" not in repr(events)


def test_windows_system_event_initial_poll_uses_recent_records(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "collector"))
    import subprocess

    from collector import system_monitor

    monkeypatch.setattr(system_monitor.platform, "system", lambda: "Windows")
    commands = []

    def run_powershell(args, **kwargs):
        commands.append(args[-1])
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "cursor": 128,
                "events": [{
                    "record_id": 128,
                    "event_id": 41,
                    "source": "Disk",
                    "timestamp": "2026-12-01T10:02:00Z",
                    "level": 2,
                }],
            }),
        )

    monkeypatch.setattr(subprocess, "run", run_powershell)

    events, cursor = system_monitor.allowed_windows_events(
        "device-test",
        source_sequence=1,
        last_record_id=None,
    )

    assert cursor == 128
    assert len(events) == 1
    assert events[0]["source_sequence"] == 1
    assert "$lastRecordId = -1" in commands[0]
    assert "-MaxEvents 5" in commands[0]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI is platform-specific")
def test_windows_dpapi_credential_round_trip():
    from collector.credential_store import load_credential, save_credential

    device_id = "device-dpapi-test"
    credential = "collector-dpapi-test-secret"
    protected = save_credential(device_id, credential)

    assert credential not in protected
    assert load_credential(protected) == (device_id, credential)
