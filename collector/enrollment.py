import requests


def redeem(backend, code, metadata):
    response = requests.post(
        backend.rstrip("/") + "/api/devices/enrol",
        json={"code": code, **metadata},
        timeout=15,
    )
    if response.status_code != 201:
        raise RuntimeError(f"Enrolment failed (HTTP {response.status_code}).")
    return response.json()
