import argparse
import threading
import time
import uuid
import sys

import requests

from config import COLLECTOR_VERSION, load_config, save_config, DEFAULT_QUEUE_PATH
from credential_store import CredentialStorageUnavailable, load_credential, save_credential
from enrollment import redeem
from event_sender import Sender
from local_queue import PersistentQueue
from system_monitor import base_metadata, heartbeat_event


class Collector:
    def __init__(self, backend, heartbeat_interval=60):
        self.backend = backend
        self.heartbeat_interval = heartbeat_interval
        self.running = False
        self.thread = None
        self.device_id = None
        self.credential = None
        config = load_config()
        self.queue = PersistentQueue(config.get("queue_path") or DEFAULT_QUEUE_PATH)
        self.source_sequence = 1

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
        config.update({
            "backend": self.backend,
            "device_id": result["device_id"],
            "protected_credential": protected,
        })
        save_config(config)
        self.device_id = result["device_id"]
        self.credential = result["device_credential"]
        return result

    def load(self):
        config = load_config()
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
            event = heartbeat_event(self.device_id, self.source_sequence)
            self.queue.add(event)
            transmitted = 0
            for queued in list(self.queue.peek()):
                try:
                    sender.send_event(queued)
                    self.queue.remove(queued["event_id"])
                    transmitted += 1
                    backoff = 1
                except RuntimeError:
                    backoff = min(backoff * 2, 60)
                    break
            self.source_sequence += 1
            time.sleep(min(self.heartbeat_interval, backoff))


def cli():
    parser = argparse.ArgumentParser(description="Sentinel Trace Collector")
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    parser.add_argument("--code")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--heartbeat-seconds", type=int, default=60)
    args = parser.parse_args()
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
