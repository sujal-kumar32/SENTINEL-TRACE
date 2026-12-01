from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


def pytest_configure(config):
    # Set these before pytest imports any app modules (which load backend/.env).
    directory = TemporaryDirectory(prefix="sentinel-pytest-")
    root = Path(directory.name)
    env = pytest.MonkeyPatch()
    for key, value in {
        "SENTINEL_PLATFORM_DB_PATH": root / "platform.db",
        "SENTINEL_TENANT_DATA_ROOT": root / "tenants",
        "SENTINEL_DB_PATH": root / "evidence.db",
        "SENTINEL_CHECKPOINT_PATH": root / "checkpoint.json",
        "SENTINEL_HMAC_SECRET": "isolated-pytest-only-checkpoint-secret",
        "SENTINEL_ENV": "development", "SENTINEL_AUTH_COOKIE_SECURE": "false",
        "GEMINI_API_KEY": "", "GEMINI_MODEL": "",
    }.items():
        env.setenv(key, str(value))
    config.add_cleanup(directory.cleanup)
    config.add_cleanup(env.undo)


@pytest.fixture
def tenant_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config
    from app.main import app
    from app.services import platform_store
    import app.tenant_context as tenant_context

    platform_path = tmp_path / "platform.db"
    monkeypatch.setattr(platform_store, "PLATFORM_DB_PATH", platform_path)
    monkeypatch.setattr(tenant_context, "TENANT_DATA_ROOT", tmp_path / "tenants")
    monkeypatch.setattr(config, "DEMO_MODE_ENABLED", True)
    app.dependency_overrides.clear()

    with TestClient(app) as client:
        registration = client.post(
            "/api/auth/register-overseer",
            json={
                "full_name": "Test Overseer",
                "email": f"owner-{tmp_path.name}@example.com",
                "password": "a-long-test-password-123",
                "confirm_password": "a-long-test-password-123",
                "organisation_name": "Test Organisation",
                "organisation_type": "business",
            },
        )
        assert registration.status_code == 201, registration.text
        client.headers.update({"X-CSRF-Token": registration.json()["csrf_token"]})
        yield SimpleNamespace(
            client=client,
            organisation_id=registration.json()["organisation"]["organisation_id"],
            owner_user_id=registration.json()["user"]["user_id"],
            platform_path=platform_path,
        )

    app.dependency_overrides.clear()
