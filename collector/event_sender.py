import time

import requests


class Sender:
    def __init__(self, backend, credential, timeout=10):
        self.backend = backend.rstrip("/")
        self.credential = credential
        self.timeout = timeout
        self.session = requests.Session()

    def send_event(self, event):
        try:
            response = self.session.post(
                self.backend + "/api/events",
                json=event,
                headers={"X-Device-Credential": self.credential},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Could not reach the backend ({type(exc).__name__})."
            ) from exc
        if response.status_code == 201:
            return True
        if response.status_code == 409:
            return False
        if response.status_code == 401:
            raise RuntimeError("Device credential was revoked or is invalid.")
        if response.status_code == 403:
            raise RuntimeError(
                "The backend rejected the event (HTTP 403); check that its device ID "
                "matches this collector credential."
            )
        if response.status_code in {408, 429, 500, 502, 503, 504}:
            raise RuntimeError(f"Temporary server failure (HTTP {response.status_code}).")
        raise RuntimeError(f"Live event was rejected (HTTP {response.status_code}).")
