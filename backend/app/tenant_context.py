from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .config import TENANT_DATA_ROOT


_organisation_id: ContextVar[str | None] = ContextVar("sentinel_organisation_id", default=None)
_data_realm: ContextVar[str] = ContextVar("sentinel_data_realm", default="live")


@dataclass(frozen=True)
class TenantPaths:
    organisation_id: str
    realm: str
    evidence_db: Path
    checkpoint: Path
    response_db: Path
    sandbox_db: Path


def current_organisation_id() -> str | None:
    return _organisation_id.get()


def current_data_realm() -> str:
    return _data_realm.get()


@contextmanager
def organisation_scope(organisation_id: str):
    normalized_id = str(UUID(organisation_id))
    token: Token = _organisation_id.set(normalized_id)
    try:
        yield normalized_id
    finally:
        _organisation_id.reset(token)


@contextmanager
def data_realm_scope(realm: str):
    if realm not in {"live", "demo"}:
        raise ValueError("Unsupported organisation data realm.")
    token = _data_realm.set(realm)
    try:
        yield realm
    finally:
        _data_realm.reset(token)


def tenant_paths(organisation_id: str | None = None, realm: str | None = None) -> TenantPaths:
    raw_id = organisation_id or current_organisation_id()
    if not raw_id:
        raise RuntimeError("An active organisation scope is required.")
    normalized_id = str(UUID(raw_id))
    active_realm = realm or current_data_realm()
    if active_realm not in {"live", "demo"}:
        raise ValueError("Unsupported organisation data realm.")
    directory = TENANT_DATA_ROOT / normalized_id
    if active_realm == "demo":
        directory = directory / "demo"
    return TenantPaths(
        organisation_id=normalized_id,
        realm=active_realm,
        evidence_db=directory / "evidence.db",
        checkpoint=directory / "checkpoint.json",
        response_db=directory / "response-simulation.db",
        sandbox_db=directory / "sandbox-evidence.db",
    )
