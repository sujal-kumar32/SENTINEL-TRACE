import os
import json
from pathlib import Path


COLLECTOR_VERSION = "0.1.0"
DEFAULT_CONFIG_PATH = Path(os.environ.get(
    "SENTINEL_COLLECTOR_CONFIG",
    Path.home() / ".sentinel-trace" / "collector.json",
))
DEFAULT_QUEUE_PATH = Path(os.environ.get(
    "SENTINEL_COLLECTOR_QUEUE",
    Path.home() / ".sentinel-trace" / "queue.jsonl",
))


def load_config():
    if not DEFAULT_CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_config(values):
    DEFAULT_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = DEFAULT_CONFIG_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(values, indent=2), encoding="utf-8")
    temp.replace(DEFAULT_CONFIG_PATH)
