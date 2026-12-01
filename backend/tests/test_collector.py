import sys
from pathlib import Path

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
