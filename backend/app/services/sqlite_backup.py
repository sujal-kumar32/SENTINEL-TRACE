import sqlite3
from pathlib import Path
from ..database import DB_PATH
from ..tenant_context import current_organisation_id, tenant_paths

def backup_database(destination: Path, source: Path | None = None):
    organisation_id = current_organisation_id()
    source_path = source or (
        tenant_paths(organisation_id).evidence_db if organisation_id else DB_PATH
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_connection = sqlite3.connect(str(source_path))
    destination_connection = sqlite3.connect(str(destination))
    try:
        source_connection.backup(destination_connection)
    finally:
        destination_connection.close()
        source_connection.close()
