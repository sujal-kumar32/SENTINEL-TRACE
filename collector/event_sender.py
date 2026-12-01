import time

import requests


class Sender:
    def __init__(self, backend, credential, timeout=10):
        self.backend = backend.rstrip("/")
        self.credential = credential
        self.timeout = timeout
        self.session = requests.Session()

    def send_event(self, event):
        response = self.session.post(
            self.backend + "/api/events",
            json=event,
            headers={"X-Device-Credential": self.credential},
            timeout=self.timeout,
        )
        if response.status_code in {201, 409}:
            return True
        if response.status_code == 401:
            raise RuntimeError("Device credential was revoked or is invalid.")
        if response.status_code in {408, 429, 500, 502, 503, 504}:
            raise RuntimeError(f"Temporary server failure (HTTP {response.status_code}).")
        raise RuntimeError(f"Live event was rejected (HTTP {response.status_code}).")
