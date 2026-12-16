"""SQLite A0 transactional knowledge store with individual support tokens & fail-closed revocation.

P0.3 upgrades over 08.3.1:
- Stores individual support tokens in `support_tokens` (two distinct events asserting the
  same atom produce two independent active tokens; retracting one keeps the atom active).
- Consistent read snapshots inside explicit `BEGIN DEFERRED ... COMMIT`.
- Live `(state_epoch, auth_epoch)` query for pre-publish freshness barrier.
- Fail-closed revocation: writes monotonic external watermark BEFORE SQLite commit so a
  crash between steps fails closed rather than leaving a revoked session active.
- Enforces BOTH `session.role` (ROLE_ALLOWED_ACTIONS) AND `session.allowed_actions`.
"""
from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from contracts.types import (
    ContractError,
    HornRule,
    OperationType,
    Polarity,
    ROLE_ALLOWED_ACTIONS,
    SignedAtom,
    TrustedSession,
    canonical_json_bytes,
    sha256_hex,
    validate_id,
    validate_text,
)


class StorageError(RuntimeError):
    """Base storage error."""


class IdempotencyConflictError(StorageError):
    """Raised when an event_id is reused with a different payload."""


class AuthorizationError(PermissionError):
    """Raised when session owner, role, action, or auth_epoch is unauthorized."""


class StaleRestoreError(StorageError):
    """Raised when a backup restore or DB state lags behind the persisted revocation watermark."""


@dataclass(frozen=True, slots=True)
class KnowledgeSnapshot:
    owner_id: str
    state_epoch: int
    auth_epoch: int
    rule_version: str
    base_atoms: frozenset[SignedAtom]
    active_tokens: tuple[tuple[str, str], ...]  # (token_id, canonical_key)
    rules: tuple[HornRule, ...]
    snapshot_hash: str


class SQLiteKnowledgeStore:
    def __init__(self, db_path: str | Path, watermark_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if watermark_path is None:
            self.watermark_path = self.db_path.with_suffix(self.db_path.suffix + ".revocation_watermark.json")
        else:
            self.watermark_path = Path(watermark_path)
        self._init_schema()
        self._verify_against_watermark()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = FULL;")
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS owner_state (
                    owner_id TEXT PRIMARY KEY,
                    state_epoch INTEGER NOT NULL DEFAULT 0,
                    auth_epoch INTEGER NOT NULL DEFAULT 1,
                    rule_version TEXT NOT NULL DEFAULT 'v1'
                );

                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    op_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    resulting_state_epoch INTEGER NOT NULL,
                    resulting_auth_epoch INTEGER NOT NULL,
                    created_seq INTEGER NOT NULL,
                    FOREIGN KEY(owner_id) REFERENCES owner_state(owner_id)
                );

                CREATE TABLE IF NOT EXISTS support_tokens (
                    token_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    canonical_key TEXT NOT NULL,
                    predicate TEXT NOT NULL,
                    args_json TEXT NOT NULL,
                    polarity TEXT NOT NULL,
                    active INTEGER NOT NULL CHECK(active IN (0, 1)),
                    asserted_event_id TEXT NOT NULL,
                    retracted_event_id TEXT,
                    FOREIGN KEY(owner_id) REFERENCES owner_state(owner_id),
                    FOREIGN KEY(asserted_event_id) REFERENCES events(event_id)
                );

                CREATE INDEX IF NOT EXISTS idx_support_tokens_owner_active
                    ON support_tokens(owner_id, active, canonical_key);

                CREATE TABLE IF NOT EXISTS horn_rules (
                    owner_id TEXT NOT NULL,
                    rule_id TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    premises_json TEXT NOT NULL,
                    head_json TEXT NOT NULL,
                    active INTEGER NOT NULL CHECK(active IN (0, 1)),
                    PRIMARY KEY (owner_id, rule_id),
                    FOREIGN KEY(owner_id) REFERENCES owner_state(owner_id)
                );

                CREATE TABLE IF NOT EXISTS revocations (
                    event_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    target_session_id TEXT NOT NULL,
                    new_auth_epoch INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    FOREIGN KEY(owner_id) REFERENCES owner_state(owner_id),
                    FOREIGN KEY(event_id) REFERENCES events(event_id)
                );
                COMMIT;
                """
            )
        finally:
            conn.close()

    def _read_watermark(self) -> dict[str, int]:
        if not self.watermark_path.exists():
            return {}
        data = json.loads(self.watermark_path.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data.items()}

    def _write_watermark(self, owner_id: str, auth_epoch: int) -> None:
        wm = self._read_watermark()
        if auth_epoch > wm.get(owner_id, 0):
            wm[owner_id] = auth_epoch
            tmp = self.watermark_path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(wm, sort_keys=True))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.watermark_path)

    def _verify_against_watermark(self) -> None:
        wm = self._read_watermark()
        if not wm:
            return
        conn = self._connect()
        try:
            for owner_id, min_epoch in wm.items():
                row = conn.execute(
                    "SELECT auth_epoch FROM owner_state WHERE owner_id = ?",
                    (owner_id,),
                ).fetchone()
                current_epoch = int(row["auth_epoch"]) if row is not None else 0
                if current_epoch < min_epoch:
                    raise StaleRestoreError(
                        f"Stale DB detected for owner {owner_id}: db auth_epoch={current_epoch} < watermark={min_epoch}"
                    )
        finally:
            conn.close()

    def _ensure_owner(self, conn: sqlite3.Connection, owner_id: str) -> sqlite3.Row:
        validate_id(owner_id, "owner_id")
        conn.execute(
            "INSERT OR IGNORE INTO owner_state(owner_id, state_epoch, auth_epoch, rule_version) VALUES (?, 0, 1, 'v1')",
            (owner_id,),
        )
        row = conn.execute(
            "SELECT owner_id, state_epoch, auth_epoch, rule_version FROM owner_state WHERE owner_id = ?",
            (owner_id,),
        ).fetchone()
        assert row is not None
        return row

    def _check_session(
        self,
        conn: sqlite3.Connection,
        session: TrustedSession,
        target_owner_id: str,
        required_action: str,
    ) -> sqlite3.Row:
        if not isinstance(session, TrustedSession):
            raise AuthorizationError("TrustedSession required")
        if session.owner_id != target_owner_id:
            raise AuthorizationError("Cross-owner access denied")
        role_perms = ROLE_ALLOWED_ACTIONS.get(session.role, frozenset())
        if required_action not in role_perms:
            raise AuthorizationError(f"Role {session.role.value} cannot perform {required_action}")
        if required_action not in session.allowed_actions:
            raise AuthorizationError(f"Action {required_action} not permitted for session")
        row = self._ensure_owner(conn, target_owner_id)
        db_auth_epoch = int(row["auth_epoch"])
        wm_epoch = self._read_watermark().get(target_owner_id, 0)
        effective_epoch = max(db_auth_epoch, wm_epoch)
        if session.auth_epoch != effective_epoch:
            raise AuthorizationError(
                f"Revoked or stale session auth_epoch={session.auth_epoch}, expected={effective_epoch}"
            )
        return row

    def _check_idempotency(
        self,
        conn: sqlite3.Connection,
        event_id: str,
        owner_id: str,
        op_type: str,
        payload_hash: str,
    ) -> int | None:
        row = conn.execute(
            "SELECT owner_id, op_type, payload_hash, resulting_state_epoch FROM events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        if row is None:
            return None
        if (
            row["owner_id"] == owner_id
            and row["op_type"] == op_type
            and row["payload_hash"] == payload_hash
        ):
            return int(row["resulting_state_epoch"])
        raise IdempotencyConflictError(
            f"Event ID {event_id!r} already exists with different payload/owner/op"
        )

    def _next_seq(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT COALESCE(MAX(created_seq), 0) AS m FROM events").fetchone()
        return int(row["m"]) + 1

    def get_auth_epoch(self, owner_id: str) -> int:
        validate_id(owner_id, "owner_id")
        conn = self._connect()
        try:
            row = self._ensure_owner(conn, owner_id)
            return max(int(row["auth_epoch"]), self._read_watermark().get(owner_id, 0))
        finally:
            conn.close()

    def get_live_epochs(self, owner_id: str) -> tuple[int, int]:
        """Return (state_epoch, effective_auth_epoch) for pre-publish freshness barrier."""
        validate_id(owner_id, "owner_id")
        conn = self._connect()
        try:
            row = self._ensure_owner(conn, owner_id)
            eff_auth = max(int(row["auth_epoch"]), self._read_watermark().get(owner_id, 0))
            return int(row["state_epoch"]), eff_auth
        finally:
            conn.close()

    def assert_atom(
        self,
        event_id: str,
        owner_id: str,
        atom: SignedAtom,
        source: str,
        session: TrustedSession,
    ) -> int:
        """Assert a base atom, creating an individual support token keyed by event_id."""
        validate_id(event_id, "event_id")
        validate_text(source, "source", max_bytes=256)
        if not isinstance(atom, SignedAtom):
            raise ContractError("atom must be SignedAtom")
        payload = {"atom": atom.to_dict(), "source": source}
        payload_bytes = canonical_json_bytes(payload)
        payload_hash = sha256_hex(payload_bytes)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = self._check_session(conn, session, owner_id, "ASSERT")
            existing_epoch = self._check_idempotency(
                conn, event_id, owner_id, OperationType.ASSERT.value, payload_hash
            )
            if existing_epoch is not None:
                conn.execute("ROLLBACK;")
                return existing_epoch

            new_state_epoch = int(row["state_epoch"]) + 1
            auth_epoch = int(row["auth_epoch"])
            seq = self._next_seq(conn)

            conn.execute(
                "UPDATE owner_state SET state_epoch = ? WHERE owner_id = ?",
                (new_state_epoch, owner_id),
            )
            conn.execute(
                """
                INSERT INTO events(event_id, owner_id, op_type, payload_json, payload_hash,
                                   session_id, resulting_state_epoch, resulting_auth_epoch, created_seq)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    owner_id,
                    OperationType.ASSERT.value,
                    payload_bytes.decode("utf-8"),
                    payload_hash,
                    session.session_id,
                    new_state_epoch,
                    auth_epoch,
                    seq,
                ),
            )
            conn.execute(
                """
                INSERT INTO support_tokens(token_id, owner_id, canonical_key, predicate, args_json, polarity, active, asserted_event_id)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    event_id,
                    owner_id,
                    atom.canonical_key(),
                    atom.predicate,
                    json.dumps(list(atom.args)),
                    atom.polarity.value,
                    event_id,
                ),
            )
            conn.execute("COMMIT;")
            return new_state_epoch
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def retract_token(
        self,
        event_id: str,
        owner_id: str,
        token_id: str,
        reason: str,
        session: TrustedSession,
    ) -> int:
        """Retract a single support token by token_id; other active tokens for the same atom remain."""
        validate_id(event_id, "event_id")
        validate_id(token_id, "token_id")
        validate_text(reason, "reason", max_bytes=256)
        payload = {"token_id": token_id, "reason": reason}
        payload_bytes = canonical_json_bytes(payload)
        payload_hash = sha256_hex(payload_bytes)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = self._check_session(conn, session, owner_id, "RETRACT")
            existing_epoch = self._check_idempotency(
                conn, event_id, owner_id, OperationType.RETRACT.value, payload_hash
            )
            if existing_epoch is not None:
                conn.execute("ROLLBACK;")
                return existing_epoch

            new_state_epoch = int(row["state_epoch"]) + 1
            auth_epoch = int(row["auth_epoch"])
            seq = self._next_seq(conn)

            conn.execute(
                "UPDATE owner_state SET state_epoch = ? WHERE owner_id = ?",
                (new_state_epoch, owner_id),
            )
            conn.execute(
                """
                INSERT INTO events(event_id, owner_id, op_type, payload_json, payload_hash,
                                   session_id, resulting_state_epoch, resulting_auth_epoch, created_seq)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    owner_id,
                    OperationType.RETRACT.value,
                    payload_bytes.decode("utf-8"),
                    payload_hash,
                    session.session_id,
                    new_state_epoch,
                    auth_epoch,
                    seq,
                ),
            )
            conn.execute(
                """
                UPDATE support_tokens SET active = 0, retracted_event_id = ?
                WHERE owner_id = ? AND token_id = ? AND active = 1
                """,
                (event_id, owner_id, token_id),
            )
            conn.execute("COMMIT;")
            return new_state_epoch
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def retract_atom(
        self,
        event_id: str,
        owner_id: str,
        atom: SignedAtom,
        reason: str,
        session: TrustedSession,
    ) -> int:
        """Retract all active support tokens for `atom`."""
        validate_id(event_id, "event_id")
        validate_text(reason, "reason", max_bytes=256)
        if not isinstance(atom, SignedAtom):
            raise ContractError("atom must be SignedAtom")
        payload = {"atom": atom.to_dict(), "reason": reason}
        payload_bytes = canonical_json_bytes(payload)
        payload_hash = sha256_hex(payload_bytes)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = self._check_session(conn, session, owner_id, "RETRACT")
            existing_epoch = self._check_idempotency(
                conn, event_id, owner_id, OperationType.RETRACT.value, payload_hash
            )
            if existing_epoch is not None:
                conn.execute("ROLLBACK;")
                return existing_epoch

            new_state_epoch = int(row["state_epoch"]) + 1
            auth_epoch = int(row["auth_epoch"])
            seq = self._next_seq(conn)

            conn.execute(
                "UPDATE owner_state SET state_epoch = ? WHERE owner_id = ?",
                (new_state_epoch, owner_id),
            )
            conn.execute(
                """
                INSERT INTO events(event_id, owner_id, op_type, payload_json, payload_hash,
                                   session_id, resulting_state_epoch, resulting_auth_epoch, created_seq)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    owner_id,
                    OperationType.RETRACT.value,
                    payload_bytes.decode("utf-8"),
                    payload_hash,
                    session.session_id,
                    new_state_epoch,
                    auth_epoch,
                    seq,
                ),
            )
            conn.execute(
                """
                UPDATE support_tokens SET active = 0, retracted_event_id = ?
                WHERE owner_id = ? AND canonical_key = ? AND active = 1
                """,
                (event_id, owner_id, atom.canonical_key()),
            )
            conn.execute("COMMIT;")
            return new_state_epoch
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def correct_atom(
        self,
        event_id: str,
        owner_id: str,
        old_atom: SignedAtom,
        new_atom: SignedAtom,
        reason: str,
        session: TrustedSession,
    ) -> int:
        validate_id(event_id, "event_id")
        validate_text(reason, "reason", max_bytes=256)
        payload = {"old_atom": old_atom.to_dict(), "new_atom": new_atom.to_dict(), "reason": reason}
        payload_bytes = canonical_json_bytes(payload)
        payload_hash = sha256_hex(payload_bytes)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = self._check_session(conn, session, owner_id, "CORRECT")
            existing_epoch = self._check_idempotency(
                conn, event_id, owner_id, OperationType.CORRECT.value, payload_hash
            )
            if existing_epoch is not None:
                conn.execute("ROLLBACK;")
                return existing_epoch

            new_state_epoch = int(row["state_epoch"]) + 1
            auth_epoch = int(row["auth_epoch"])
            seq = self._next_seq(conn)

            conn.execute(
                "UPDATE owner_state SET state_epoch = ? WHERE owner_id = ?",
                (new_state_epoch, owner_id),
            )
            conn.execute(
                """
                INSERT INTO events(event_id, owner_id, op_type, payload_json, payload_hash,
                                   session_id, resulting_state_epoch, resulting_auth_epoch, created_seq)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    owner_id,
                    OperationType.CORRECT.value,
                    payload_bytes.decode("utf-8"),
                    payload_hash,
                    session.session_id,
                    new_state_epoch,
                    auth_epoch,
                    seq,
                ),
            )
            conn.execute(
                """
                UPDATE support_tokens SET active = 0, retracted_event_id = ?
                WHERE owner_id = ? AND canonical_key = ? AND active = 1
                """,
                (event_id, owner_id, old_atom.canonical_key()),
            )
            conn.execute(
                """
                INSERT INTO support_tokens(token_id, owner_id, canonical_key, predicate, args_json, polarity, active, asserted_event_id)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    event_id,
                    owner_id,
                    new_atom.canonical_key(),
                    new_atom.predicate,
                    json.dumps(list(new_atom.args)),
                    new_atom.polarity.value,
                    event_id,
                ),
            )
            conn.execute("COMMIT;")
            return new_state_epoch
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def set_rules(
        self,
        event_id: str,
        owner_id: str,
        rules: Sequence[HornRule],
        rule_version: str,
        session: TrustedSession,
    ) -> int:
        validate_id(event_id, "event_id")
        validate_id(rule_version, "rule_version")
        payload = {"rule_version": rule_version, "rules": [r.to_dict() for r in rules]}
        payload_bytes = canonical_json_bytes(payload)
        payload_hash = sha256_hex(payload_bytes)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = self._check_session(conn, session, owner_id, "SET_RULES")
            existing_epoch = self._check_idempotency(
                conn, event_id, owner_id, "SET_RULES", payload_hash
            )
            if existing_epoch is not None:
                conn.execute("ROLLBACK;")
                return existing_epoch

            new_state_epoch = int(row["state_epoch"]) + 1
            auth_epoch = int(row["auth_epoch"])
            seq = self._next_seq(conn)

            conn.execute(
                "UPDATE owner_state SET state_epoch = ?, rule_version = ? WHERE owner_id = ?",
                (new_state_epoch, rule_version, owner_id),
            )
            conn.execute(
                """
                INSERT INTO events(event_id, owner_id, op_type, payload_json, payload_hash,
                                   session_id, resulting_state_epoch, resulting_auth_epoch, created_seq)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    owner_id,
                    "SET_RULES",
                    payload_bytes.decode("utf-8"),
                    payload_hash,
                    session.session_id,
                    new_state_epoch,
                    auth_epoch,
                    seq,
                ),
            )
            conn.execute("UPDATE horn_rules SET active = 0 WHERE owner_id = ?", (owner_id,))
            for r in rules:
                conn.execute(
                    """
                    INSERT INTO horn_rules(owner_id, rule_id, rule_version, premises_json, head_json, active)
                    VALUES (?, ?, ?, ?, ?, 1)
                    ON CONFLICT(owner_id, rule_id) DO UPDATE SET
                        rule_version = excluded.rule_version,
                        premises_json = excluded.premises_json,
                        head_json = excluded.head_json,
                        active = 1
                    """,
                    (
                        owner_id,
                        r.rule_id,
                        rule_version,
                        json.dumps([p.to_dict() for p in r.premises]),
                        json.dumps(r.head.to_dict()),
                    ),
                )
            conn.execute("COMMIT;")
            return new_state_epoch
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def revoke_session(
        self,
        event_id: str,
        owner_id: str,
        target_session_id: str,
        reason: str,
        session: TrustedSession,
        fail_after_watermark: bool = False,
    ) -> int:
        """Fail-closed revocation: persists watermark BEFORE SQLite commit."""
        validate_id(event_id, "event_id")
        validate_id(target_session_id, "target_session_id")
        validate_text(reason, "reason", max_bytes=256)
        payload = {"target_session_id": target_session_id, "reason": reason}
        payload_bytes = canonical_json_bytes(payload)
        payload_hash = sha256_hex(payload_bytes)

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = self._check_session(conn, session, owner_id, "REVOKE")
            existing_epoch = self._check_idempotency(
                conn, event_id, owner_id, OperationType.REVOKE.value, payload_hash
            )
            if existing_epoch is not None:
                conn.execute("ROLLBACK;")
                return int(row["auth_epoch"])

            new_state_epoch = int(row["state_epoch"]) + 1
            new_auth_epoch = int(row["auth_epoch"]) + 1
            seq = self._next_seq(conn)

            # Fail-closed: advance durable watermark BEFORE DB commit
            self._write_watermark(owner_id, new_auth_epoch)
            if fail_after_watermark:
                raise StorageError("Simulated failure between watermark write and DB commit")

            conn.execute(
                "UPDATE owner_state SET state_epoch = ?, auth_epoch = ? WHERE owner_id = ?",
                (new_state_epoch, new_auth_epoch, owner_id),
            )
            conn.execute(
                """
                INSERT INTO events(event_id, owner_id, op_type, payload_json, payload_hash,
                                   session_id, resulting_state_epoch, resulting_auth_epoch, created_seq)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    owner_id,
                    OperationType.REVOKE.value,
                    payload_bytes.decode("utf-8"),
                    payload_hash,
                    session.session_id,
                    new_state_epoch,
                    new_auth_epoch,
                    seq,
                ),
            )
            conn.execute(
                """
                INSERT INTO revocations(event_id, owner_id, target_session_id, new_auth_epoch, reason)
                VALUES (?, ?, ?, ?, ?)
                """,
                (event_id, owner_id, target_session_id, new_auth_epoch, reason),
            )
            conn.execute("COMMIT;")
            return new_auth_epoch
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def read_snapshot(self, owner_id: str, session: TrustedSession) -> KnowledgeSnapshot:
        """Consistent transactional read snapshot."""
        conn = self._connect()
        try:
            conn.execute("BEGIN DEFERRED;")
            row = self._check_session(conn, session, owner_id, "QUERY")
            tok_rows = conn.execute(
                """
                SELECT token_id, canonical_key, predicate, args_json, polarity
                FROM support_tokens
                WHERE owner_id = ? AND active = 1
                ORDER BY token_id
                """,
                (owner_id,),
            ).fetchall()
            rule_rows = conn.execute(
                """
                SELECT rule_id, rule_version, premises_json, head_json
                FROM horn_rules
                WHERE owner_id = ? AND active = 1
                ORDER BY rule_id
                """,
                (owner_id,),
            ).fetchall()
            conn.execute("COMMIT;")

            atoms = frozenset(
                SignedAtom(
                    predicate=r["predicate"],
                    args=tuple(json.loads(r["args_json"])),
                    polarity=Polarity(r["polarity"]),
                )
                for r in tok_rows
            )
            active_tokens = tuple((str(r["token_id"]), str(r["canonical_key"])) for r in tok_rows)
            rules = tuple(
                HornRule(
                    rule_id=r["rule_id"],
                    premises=tuple(SignedAtom.from_dict(p) for p in json.loads(r["premises_json"])),
                    head=SignedAtom.from_dict(json.loads(r["head_json"])),
                    rule_version=r["rule_version"],
                )
                for r in rule_rows
            )
            snap_payload = {
                "owner_id": owner_id,
                "state_epoch": int(row["state_epoch"]),
                "auth_epoch": int(row["auth_epoch"]),
                "rule_version": str(row["rule_version"]),
                "atoms": sorted(a.canonical_key() for a in atoms),
                "active_tokens": [list(t) for t in active_tokens],
                "rules": [r.to_dict() for r in rules],
            }
            return KnowledgeSnapshot(
                owner_id=owner_id,
                state_epoch=int(row["state_epoch"]),
                auth_epoch=int(row["auth_epoch"]),
                rule_version=str(row["rule_version"]),
                base_atoms=atoms,
                active_tokens=active_tokens,
                rules=rules,
                snapshot_hash=sha256_hex(canonical_json_bytes(snap_payload)),
            )
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def backup_to(self, backup_path: str | Path) -> Path:
        dst = Path(backup_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        src_conn = self._connect()
        dst_conn = sqlite3.connect(str(dst))
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()
        return dst

    def restore_from(self, backup_path: str | Path) -> None:
        src = Path(backup_path)
        if not src.exists():
            raise StorageError(f"Backup file not found: {src}")
        wm = self._read_watermark()
        check_conn = sqlite3.connect(str(src))
        check_conn.row_factory = sqlite3.Row
        try:
            for owner_id, min_epoch in wm.items():
                row = check_conn.execute(
                    "SELECT auth_epoch FROM owner_state WHERE owner_id = ?",
                    (owner_id,),
                ).fetchone()
                b_epoch = int(row["auth_epoch"]) if row is not None else 0
                if b_epoch < min_epoch:
                    raise StaleRestoreError(
                        f"Refused stale backup restore for {owner_id}: backup auth_epoch={b_epoch} < watermark={min_epoch}"
                    )
        finally:
            check_conn.close()

        src_conn = sqlite3.connect(str(src))
        dst_conn = self._connect()
        try:
            src_conn.backup(dst_conn)
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()

    def db_footprint_bytes(self) -> dict[str, int]:
        db_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
        wal_path = Path(str(self.db_path) + "-wal")
        shm_path = Path(str(self.db_path) + "-shm")
        wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
        shm_bytes = shm_path.stat().st_size if shm_path.exists() else 0
        return {
            "db_bytes": db_bytes,
            "wal_bytes": wal_bytes,
            "shm_bytes": shm_bytes,
            "total_bytes": db_bytes + wal_bytes + shm_bytes,
        }
