"""Persistent short-term and long-term SQLite memory with provenance and owner isolation."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any


class PersonalMemoryStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS personal_short_memory(
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    ts_utc TEXT NOT NULL,
                    digest_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS personal_long_memory(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    provenance TEXT NOT NULL,
                    ts_utc TEXT NOT NULL,
                    valid INTEGER NOT NULL DEFAULT 1,
                    UNIQUE(owner_id, kind, key)
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

    def record_turn(self, owner_id: str, conversation_id: str, digest: dict[str, Any]) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO personal_short_memory(owner_id, conversation_id, ts_utc, digest_json) VALUES(?,?,?,?)",
                (owner_id, conversation_id, dt.datetime.now(dt.timezone.utc).isoformat(), json.dumps(digest, ensure_ascii=False)),
            )
            conn.commit()
        finally:
            conn.close()

    def recent_turns(self, owner_id: str, conversation_id: str, limit: int = 5) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT digest_json FROM personal_short_memory WHERE owner_id=? AND conversation_id=? ORDER BY seq DESC LIMIT ?",
                (owner_id, conversation_id, limit),
            ).fetchall()
            return [json.loads(r["digest_json"]) for r in reversed(rows)]
        finally:
            conn.close()

    def set_long_term(self, owner_id: str, kind: str, key: str, value: Any, provenance: str) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO personal_long_memory(owner_id, kind, key, value_json, provenance, ts_utc, valid)
                VALUES(?,?,?,?,?,?,1)
                """,
                (owner_id, kind, key, json.dumps(value, ensure_ascii=False), provenance, dt.datetime.now(dt.timezone.utc).isoformat()),
            )
            conn.commit()
        finally:
            conn.close()

    def list_long_term(self, owner_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, kind, key, value_json, provenance, ts_utc FROM personal_long_memory WHERE owner_id=? AND valid=1 ORDER BY id",
                (owner_id,),
            ).fetchall()
            return [{**dict(r), "value": json.loads(r["value_json"])} for r in rows]
        finally:
            conn.close()

    def clear_conversations(self, owner_id: str) -> int:
        """Delete conversational state while retaining explicit long-term knowledge."""
        conn = self._connect()
        try:
            removed = conn.execute("DELETE FROM personal_short_memory WHERE owner_id=?", (owner_id,)).rowcount
            conn.commit()
            return removed
        finally:
            conn.close()

    def clear_owner_memory(self, owner_id: str) -> int:
        conn = self._connect()
        try:
            c1 = conn.execute("DELETE FROM personal_short_memory WHERE owner_id=?", (owner_id,)).rowcount
            c2 = conn.execute("DELETE FROM personal_long_memory WHERE owner_id=?", (owner_id,)).rowcount
            conn.commit()
            return c1 + c2
        finally:
            conn.close()
