import json
from collections import deque
from pathlib import Path


class PersistentQueue:
    def __init__(self, path, limit=500):
        self.path = Path(path)
        self.limit = limit
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.items = deque(self._read(), maxlen=limit)

    def _read(self):
        if not self.path.exists():
            return []
        items = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line:
                    items.append(json.loads(line))
        except (OSError, json.JSONDecodeError):
            return []
        return items[-self.limit:]

    def size(self):
        return len(self.items)

    def add(self, event):
        if len(self.items) >= self.limit:
            raise RuntimeError("Offline queue limit reached; collection gap cannot be represented safely.")
        self.items.append(event)
        self._write()

    def peek(self):
        return list(self.items)

    def remove(self, event_id):
        self.items = deque(
            (item for item in self.items if item["event_id"] != event_id),
            maxlen=self.limit,
        )
        self._write()

    def _write(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(
            "".join(json.dumps(item, separators=(",", ":")) + "\n" for item in self.items),
            encoding="utf-8",
        )
        temp.replace(self.path)
