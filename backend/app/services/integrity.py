import hashlib
import hmac
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from ..config import HMAC_SECRET, CHECKPOINT_PATH
from ..database import connect, vault_write_lock
from ..tenant_context import current_data_realm, current_organisation_id, tenant_paths


class CheckpointConsistencyError(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def hash_record(record: dict) -> str:
    fields = [
        "event_id","scenario_id","device_id","source_id","source_type","source_sequence",
        "timestamp","event_type","severity","username","session_id","source_ip",
        "description","metadata","synthetic","receipt_timestamp","previous_record_hash","chain_sequence"
    ]
    payload = {key: record.get(key) for key in fields}
    if record.get("simulation_run_id") is not None:
        payload["simulation_run_id"] = record["simulation_run_id"]
    return hashlib.sha256(canonical(payload).encode()).hexdigest()

def checkpoint_payload(chain_sequence: int, latest_hash: str) -> dict:
    secret = _checkpoint_secret()
    if not secret:
        raise RuntimeError("SENTINEL_HMAC_SECRET is not configured.")
    payload = {"chain_sequence": chain_sequence, "latest_hash": latest_hash}
    payload["hmac"] = hmac.new(secret, canonical(payload).encode(), hashlib.sha256).hexdigest()
    return payload


def _checkpoint_secret():
    if not HMAC_SECRET:
        return None
    organisation_id = current_organisation_id()
    if organisation_id:
        return hmac.new(
            HMAC_SECRET,
            f"sentinel-tenant-checkpoint:{organisation_id}:{current_data_realm()}".encode(),
            hashlib.sha256,
        ).digest()
    return HMAC_SECRET


def checkpoint_path_for(db_path=None, checkpoint_path=None):
    if checkpoint_path:
        return Path(checkpoint_path)
    if db_path:
        return Path(db_path).with_suffix(".checkpoint.json")
    organisation_id = current_organisation_id()
    if organisation_id:
        return tenant_paths(organisation_id).checkpoint
    return CHECKPOINT_PATH


def _state_row(con):
    try:
        return con.execute("SELECT * FROM checkpoint_state WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        return None


def _chain_state(con):
    rows = con.execute("SELECT * FROM evidence ORDER BY chain_sequence ASC").fetchall()
    violations = []
    expected_seq = 1
    previous = ""
    source_sequences = {}
    for row in rows:
        record = dict(row)
        record["metadata"] = json.loads(record["metadata_json"])
        record["synthetic"] = bool(record["synthetic"])
        if record["chain_sequence"] != expected_seq:
            violations.append({"type":"sequence_inconsistency","event_id":record["event_id"],"expected":expected_seq,"actual":record["chain_sequence"]})
        if record["previous_record_hash"] != previous:
            violations.append({"type":"chain_break","event_id":record["event_id"]})
        if record["event_hash"] != hash_record(record):
            violations.append({"type":"record_modified","event_id":record["event_id"]})
        source_key = (record["device_id"], record["source_id"])
        previous_source_sequence = source_sequences.get(source_key)
        if previous_source_sequence is not None and record["source_sequence"] != previous_source_sequence + 1:
            violations.append({"type":"source_sequence_gap","event_id":record["event_id"],"source_id":record["source_id"],"expected":previous_source_sequence + 1,"actual":record["source_sequence"]})
        source_sequences[source_key] = record["source_sequence"]
        previous = record["event_hash"]
        expected_seq += 1
    return rows, violations, previous, expected_seq - 1


def _unresolved_checkpoint_failures(con):
    try:
        return con.execute(
            "SELECT COUNT(*) FROM checkpoint_failures WHERE resolved_at IS NULL"
        ).fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def _authenticated_checkpoint(path):
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        sequence, latest_hash = saved["chain_sequence"], saved["latest_hash"]
        if type(sequence) is int and sequence >= 0 and isinstance(latest_hash, str):
            expected = checkpoint_payload(sequence, latest_hash)["hmac"]
            if hmac.compare_digest(expected, saved["hmac"]):
                return sequence, latest_hash
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    return None


def assert_checkpoint_ready(con, head, path):
    state = _state_row(con)
    if state and state["pending_checkpoint"]:
        raise CheckpointConsistencyError(
            "A previous evidence checkpoint update did not complete. "
            "Run the explicit checkpoint reconciliation workflow before ingesting more evidence."
        )
    tip = (head["chain_sequence"], head["event_hash"]) if head else (0, "")
    if not state and not head and not path.exists():
        return  # First append to a newly initialised empty vault.
    if ((state and (state["expected_sequence"], state["expected_hash"]) != tip)
            or _authenticated_checkpoint(path) != tip):
        raise CheckpointConsistencyError("Evidence and its checkpoint disagree. Review before reconciliation.")


def mark_checkpoint_pending(con, chain_sequence, event_hash):
    now = utc_now()
    con.execute(
        """INSERT INTO checkpoint_state(
             id,expected_sequence,expected_hash,pending_checkpoint,updated_at
           ) VALUES(1,?,?,1,?)
           ON CONFLICT(id) DO UPDATE SET
             expected_sequence=excluded.expected_sequence,
             expected_hash=excluded.expected_hash,
             pending_checkpoint=1,
             updated_at=excluded.updated_at""",
        (chain_sequence, event_hash, now),
    )


def record_checkpoint_failure(db_path, chain_sequence, error):
    try:
        con = connect(db_path)
    except Exception:
        return
    try:
        now = utc_now()
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            """INSERT INTO checkpoint_failures(detected_at,chain_sequence,error)
               VALUES(?,?,?)""",
            (now, chain_sequence, str(error)[:2000]),
        )
        con.execute(
            """INSERT INTO checkpoint_state(
                 id,expected_sequence,expected_hash,pending_checkpoint,last_error,failed_at,updated_at
               ) VALUES(1,?,'',1,?,?,?)
               ON CONFLICT(id) DO UPDATE SET
                 pending_checkpoint=1,
                 last_error=excluded.last_error,
                 failed_at=excluded.failed_at,
                 updated_at=excluded.updated_at""",
            (chain_sequence, str(error)[:2000], now, now),
        )
        con.commit()
    except Exception:
        try:
            con.rollback()
        except Exception:
            pass
    finally:
        con.close()


def create_checkpoint(db_path=None, checkpoint_path=None):
    con = connect(db_path)
    try:
        row = con.execute("SELECT chain_sequence,event_hash FROM evidence ORDER BY chain_sequence DESC LIMIT 1").fetchone()
        chain_sequence = row["chain_sequence"] if row else 0
        latest_hash = row["event_hash"] if row else ""
        target = checkpoint_path_for(db_path, checkpoint_path)
        existing = None
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except Exception:
            existing = None
        if (
            isinstance(existing, dict)
            and isinstance(existing.get("chain_sequence"), int)
            and existing["chain_sequence"] > chain_sequence
        ):
            return existing
        payload = checkpoint_payload(chain_sequence, latest_hash)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(target)
        now = utc_now()
        try:
            unresolved = _unresolved_checkpoint_failures(con)
            con.execute(
                """INSERT INTO checkpoint_state(
                     id,expected_sequence,expected_hash,checkpoint_sequence,checkpoint_hash,
                     pending_checkpoint,last_error,failed_at,updated_at
                   ) VALUES(1,?,?,?,?,?,NULL,NULL,?)
                   ON CONFLICT(id) DO UPDATE SET
                     checkpoint_sequence=excluded.checkpoint_sequence,
                     checkpoint_hash=excluded.checkpoint_hash,
                     pending_checkpoint=CASE
                       WHEN ? > 0 THEN 1
                       ELSE 0
                     END,
                     last_error=CASE WHEN ? > 0 THEN last_error ELSE NULL END,
                     failed_at=CASE WHEN ? > 0 THEN failed_at ELSE NULL END,
                     updated_at=excluded.updated_at""",
                (
                    chain_sequence, latest_hash, chain_sequence, latest_hash,
                    1 if unresolved else 0, now, unresolved, unresolved, unresolved,
                ),
            )
            con.commit()
        except sqlite3.OperationalError as exc:
            if "no such table: checkpoint_state" not in str(exc):
                raise
        return payload
    finally:
        con.close()


def reconcile_checkpoint(db_path=None, checkpoint_path=None):
    with vault_write_lock(db_path):
        return _reconcile_locked(db_path, checkpoint_path)


def _reconcile_locked(db_path, checkpoint_path):
    con = connect(db_path)
    try:
        rows, violations, latest_hash, sequence = _chain_state(con)
        state = _state_row(con)
    finally:
        con.close()
    if violations or not state or (state["expected_sequence"], state["expected_hash"]) != (sequence, latest_hash):
        raise CheckpointConsistencyError(
            "The evidence chain is not valid against its recorded head; reconciliation was refused."
        )
    anchor = _authenticated_checkpoint(checkpoint_path_for(db_path, checkpoint_path))
    if anchor:
        old_sequence, old_hash = anchor
        if old_sequence > sequence or old_hash != (rows[old_sequence - 1]["event_hash"] if old_sequence else ""):
            raise CheckpointConsistencyError("The authenticated checkpoint does not belong to this chain.")
    payload = create_checkpoint(db_path, checkpoint_path)
    if (payload["chain_sequence"], payload["latest_hash"]) != (sequence, latest_hash):
        raise CheckpointConsistencyError("The saved checkpoint is ahead of the evidence; reconciliation was refused.")
    con = connect(db_path)
    try:
        now = utc_now()
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "UPDATE checkpoint_failures SET resolved_at=? WHERE resolved_at IS NULL",
            (now,),
        )
        con.execute(
            """UPDATE checkpoint_state SET
                 checkpoint_sequence=?,checkpoint_hash=?,pending_checkpoint=0,
                 last_error=NULL,failed_at=NULL,updated_at=?
               WHERE id=1""",
            (payload["chain_sequence"], payload["latest_hash"], now),
        )
        con.commit()
    finally:
        con.close()
    return _verify(db_path, checkpoint_path)


def verify(db_path=None, checkpoint_path=None):
    with vault_write_lock(db_path):
        return _verify(db_path, checkpoint_path)


def _verify(db_path, checkpoint_path):
    con = connect(db_path)
    try:
        rows, violations, previous, latest_seq = _chain_state(con)
        state = _state_row(con)
        unresolved_failures = _unresolved_checkpoint_failures(con)
    finally:
        con.close()
    checkpoint_ok = True
    try:
        saved = json.loads(checkpoint_path_for(db_path, checkpoint_path).read_text(encoding="utf-8"))
        payload = {"chain_sequence":saved["chain_sequence"],"latest_hash":saved["latest_hash"]}
        expected_hmac = hmac.new(_checkpoint_secret(), canonical(payload).encode(), hashlib.sha256).hexdigest()
        checkpoint_ok = hmac.compare_digest(expected_hmac, saved.get("hmac",""))
        if not checkpoint_ok:
            violations.append({"type":"checkpoint_authentication_failed"})
        latest_hash = previous
        if saved["chain_sequence"] != latest_seq or saved["latest_hash"] != latest_hash:
            violations.append({"type":"checkpoint_mismatch","expected":latest_seq,"actual":saved["chain_sequence"]})
    except Exception:
        checkpoint_ok = False
        violations.append({"type":"checkpoint_missing"})
    if state and state["pending_checkpoint"]:
        violations.append({
            "type": "checkpoint_update_pending",
            "detail": state["last_error"] or "A checkpoint update did not complete.",
        })
    if unresolved_failures:
        violations.append({
            "type": "checkpoint_failure_unresolved",
            "count": unresolved_failures,
        })
    status = "verified" if not violations else "integrity_failed"
    return {"status":status,"violations":violations,"record_count":len(rows),"checkpoint_ok":checkpoint_ok}
