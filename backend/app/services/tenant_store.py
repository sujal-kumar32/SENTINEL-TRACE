from ..database import init_db, vault_write_lock
from ..services.integrity import create_checkpoint
from ..services.response_store import init_response_db
from ..tenant_context import tenant_paths


class TenantStoreUnavailable(RuntimeError):
    pass


def initialize_organisation_store(organisation_id: str):
    # Concurrent first requests for a new organisation must not observe the
    # database before its checkpoint has been created.
    paths = tenant_paths(organisation_id)
    with vault_write_lock(paths.evidence_db):
        is_new_store = not paths.evidence_db.exists()
        init_db(paths.evidence_db)
        if is_new_store and not paths.checkpoint.exists():
            try:
                create_checkpoint(paths.evidence_db, paths.checkpoint)
            except OSError as exc:
                raise TenantStoreUnavailable("Could not initialise the organisation checkpoint.") from exc
        # For an existing store verification must report a missing checkpoint.
        # Ingestion refuses to advance it; only explicit reconciliation may restore it.
    init_response_db(paths.response_db)
