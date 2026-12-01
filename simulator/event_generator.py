import argparse
import os
import time

import requests


def authenticate(session, backend, email, password):
    response = session.post(
        backend.rstrip("/") + "/api/auth/login",
        json={"email": email, "password": password},
        timeout=10,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Sign-in failed with HTTP {response.status_code}.")
    session.headers.update({"X-CSRF-Token": response.json()["csrf_token"]})


def start_scenario(session, backend, scenario_id, device_id):
    response = session.post(
        backend.rstrip("/") + "/api/simulation/start",
        json={"scenario_id": scenario_id, "device_id": device_id},
        timeout=30,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Simulation was rejected with HTTP {response.status_code}.")
    return response.json()


def stop_scenario(session, backend):
    response = session.post(backend.rstrip("/") + "/api/simulation/stop", timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"Simulation stop was rejected with HTTP {response.status_code}.")


def main():
    parser = argparse.ArgumentParser(
        description="Run synthetic scenarios in the authenticated organisation demo vault."
    )
    parser.add_argument("--scenario", "-s", choices=["A", "B", "C"], default="A")
    parser.add_argument("--device", "-d", default="device-alpha")
    parser.add_argument("--backend", default=os.getenv("SENTINEL_BACKEND_URL", "http://localhost:8000"))
    parser.add_argument("--email", default=os.getenv("SENTINEL_DEMO_EMAIL"))
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    password = os.getenv("SENTINEL_DEMO_PASSWORD")
    if not args.email or not password:
        parser.error("Set SENTINEL_DEMO_EMAIL and SENTINEL_DEMO_PASSWORD for an Overseer account.")

    session = requests.Session()
    authenticate(session, args.backend, args.email, password)
    run_active = False
    try:
        while True:
            if run_active:
                stop_scenario(session, args.backend)
                run_active = False
            result = start_scenario(session, args.backend, args.scenario, args.device)
            run_active = True
            print(
                f"Started scenario {result['scenario_id']} for {result['device_id']}: "
                f"{result['events_created']} new synthetic events."
            )
            if args.once:
                break
            time.sleep(10)
    except KeyboardInterrupt:
        print("Simulation stopped.")
    finally:
        if run_active and not args.once:
            stop_scenario(session, args.backend)
        response = session.post(args.backend.rstrip("/") + "/api/auth/logout", timeout=10)
        if response.status_code != 200:
            raise RuntimeError(f"Session logout failed with HTTP {response.status_code}.")


if __name__ == "__main__":
    main()
