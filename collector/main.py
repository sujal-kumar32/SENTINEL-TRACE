import argparse
import threading
import time
import uuid
import sys
from pathlib import Path

import requests

from config import COLLECTOR_VERSION, load_config, save_config, DEFAULT_QUEUE_PATH
from credential_store import CredentialStorageUnavailable, load_credential, save_credential
from enrollment import redeem
from event_sender import Sender
from local_queue import PersistentQueue
from system_monitor import allowed_windows_events, base_metadata, heartbeat_event


def _device_queue_path(base_path, device_id):
    base_path = Path(base_path)
    return base_path.with_name(f"{base_path.stem}-{device_id}{base_path.suffix}")


class Collector:
    def __init__(self, backend, heartbeat_interval=60):
        self.backend = backend
        self.heartbeat_interval = heartbeat_interval
        self.running = False
        self.thread = None
        self.device_id = None
        self.credential = None
        config = load_config()
        self.config = config
        configured_queue_path = config.get("queue_path")
        self.queue_root = Path(
            config.get("queue_root") or configured_queue_path or DEFAULT_QUEUE_PATH
        )
        if configured_queue_path:
            self.queue = PersistentQueue(configured_queue_path)
        elif config.get("device_id"):
            self.queue = PersistentQueue(
                _device_queue_path(self.queue_root, config["device_id"])
            )
            legacy_queue = PersistentQueue(self.queue_root)
            existing_ids = {
                event.get("event_id") for event in self.queue.peek()
            }
            legacy_events = legacy_queue.peek()
            matching_events = [
                event
                for event in legacy_events
                if event.get("device_id") == config["device_id"]
                and event.get("event_id") not in existing_ids
            ]
            for event in matching_events:
                self.queue.add(event)
            other_device_count = sum(
                event.get("device_id") != config["device_id"]
                for event in legacy_events
            )
            if other_device_count:
                print(
                    f"Preserved {other_device_count} queued event(s) for other "
                    "device(s); they will not be sent with this credential.",
                    file=sys.stderr,
                )
            config["queue_root"] = str(self.queue_root)
            config["queue_path"] = str(self.queue.path)
            save_config(config)
        else:
            self.queue = PersistentQueue(DEFAULT_QUEUE_PATH)
        configured_sequence = config.get("next_source_sequence", 1)
        if not isinstance(configured_sequence, int) or configured_sequence < 1:
            configured_sequence = 1
        heartbeat_source_id = f"{config.get('device_id')}-collector"
        queued_sequences = [
            event["source_sequence"] + 1
            for event in self.queue.peek()
            if event.get("device_id") == config.get("device_id")
            and event.get("source_id") == heartbeat_source_id
            and isinstance(event.get("source_sequence"), int)
            and event["source_sequence"] >= 0
        ]
        self.source_sequence = max([configured_sequence, *queued_sequences])
        configured_windows_sequence = config.get("windows_event_source_sequence", 1)
        if not isinstance(configured_windows_sequence, int) or configured_windows_sequence < 1:
            configured_windows_sequence = 1
        windows_source_id = f"{config.get('device_id')}-windows-system"
        queued_windows_sequences = [
            event["source_sequence"] + 1
            for event in self.queue.peek()
            if event.get("device_id") == config.get("device_id")
            and event.get("source_id") == windows_source_id
            and isinstance(event.get("source_sequence"), int)
            and event["source_sequence"] >= 0
        ]
        self.windows_event_source_sequence = max([
            configured_windows_sequence, *queued_windows_sequences,
        ])
        self.windows_event_record_cursor = config.get("windows_event_record_cursor")
        if not isinstance(self.windows_event_record_cursor, int):
            self.windows_event_record_cursor = None

    def register(self, code, computer_name=None):
        config = load_config()
        metadata = base_metadata(computer_name)
        result = redeem(self.backend, code, {
            "computer_name": metadata["computer_name"],
            "hostname": metadata["hostname"],
            "operating_system": metadata["operating_system"],
            "collector_version": COLLECTOR_VERSION,
        })
        protected = save_credential(result["device_id"], result["device_credential"])
        queue_path = _device_queue_path(self.queue_root, result["device_id"])
        self.queue = PersistentQueue(queue_path)
        self.source_sequence = 1
        self.windows_event_source_sequence = 1
        config.update({
            "backend": self.backend,
            "device_id": result["device_id"],
            "protected_credential": protected,
            "queue_root": str(self.queue_root),
            "queue_path": str(queue_path),
            "next_source_sequence": self.source_sequence,
            "windows_event_record_cursor": None,
            "windows_event_source_sequence": self.windows_event_source_sequence,
        })
        save_config(config)
        self.config = config
        self.device_id = result["device_id"]
        self.credential = result["device_credential"]
        return result

    def load(self):
        config = load_config()
        self.config = config
        if not config.get("protected_credential"):
            return False
        device_id, credential = load_credential(config["protected_credential"])
        if not device_id or not credential:
            return False
        self.backend = config.get("backend", self.backend)
        self.device_id = device_id
        self.credential = credential
        return True

    def start(self):
        if not self.credential:
            raise RuntimeError("Register the collector before monitoring.")
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join(timeout=5)

    def _loop(self):
        sender = Sender(self.backend, self.credential)
        backoff = 1
        while self.running:
            if self.queue.size() == 0:
                self.queue.add(heartbeat_event(self.device_id, self.source_sequence))
                self.source_sequence += 1
                self.config["next_source_sequence"] = self.source_sequence
                try:
                    windows_events, cursor = allowed_windows_events(
                        self.device_id,
                        self.windows_event_source_sequence,
                        self.windows_event_record_cursor,
                    )
                except RuntimeError as exc:
                    print(
                        f"Could not collect Windows System error events: {exc}",
                        file=sys.stderr,
                    )
                else:
                    for event in windows_events:
                        self.queue.add(event)
                    self.windows_event_source_sequence += len(windows_events)
                    self.windows_event_record_cursor = cursor
                    self.config["windows_event_record_cursor"] = cursor
                    self.config["windows_event_source_sequence"] = (
                        self.windows_event_source_sequence
                    )
                save_config(self.config)

            retry_delay = None
            for queued in list(self.queue.peek()):
                try:
                    delivered = sender.send_event(queued)
                    self.queue.remove(queued["event_id"])
                    if queued.get("event_type") == "device_heartbeat":
                        if delivered:
                            print("Heartbeat delivered to backend.")
                        else:
                            print("Heartbeat was already recorded; no new check-in was made.")
                except RuntimeError as exc:
                    retry_delay = min(backoff, self.heartbeat_interval)
                    print(
                        f"Collector could not deliver telemetry: {exc} "
                        f"Retrying in {retry_delay} seconds.",
                        file=sys.stderr,
                    )
                    backoff = min(backoff * 2, 60)
                    break

            if retry_delay is None:
                backoff = 1
                time.sleep(self.heartbeat_interval)
            else:
                time.sleep(retry_delay)


def cli():
    parser = argparse.ArgumentParser(description="Sentinel Trace Collector")
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    parser.add_argument("--code")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--heartbeat-seconds", type=int, default=60)
    args = parser.parse_args()
    if args.heartbeat_seconds < 1:
        parser.error("--heartbeat-seconds must be at least 1.")
    collector = Collector(args.backend, args.heartbeat_seconds)
    if args.stop:
        collector.stop()
        return
    if args.code:
        print("Registering collector...")
        result = collector.register(args.code)
        print(f"Registered device: {result['device_id']}")
    elif not collector.load():
        parser.error("No protected credential found. Use --code to register.")
    if args.start:
        collector.start()
        print("Monitoring started. Press Ctrl+C to stop.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            collector.stop()
            print("Monitoring stopped.")


if __name__ == "__main__":
    cli()
