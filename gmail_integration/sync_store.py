"""SQLite personal store with strict consent, 0600 DB permissions, real periods & independent verify."""
from __future__ import annotations

import datetime as _dt
import os
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from agent.formatter import fmt_usd
from contracts.types import validate_date_range
from gmail_integration.extractor import ExtractedTransaction
from gmail_integration.oauth import ALLOWED_PILOT_SOURCES, MAX_PILOT_MESSAGES, PilotPolicyError

GUAYAQUIL_TZ = ZoneInfo("America/Guayaquil")

_SOURCE_SENDER_QUERIES: dict[str, str] = {
    "banco_pichincha": "from:(pichincha.com OR bancopichincha.com)",
    "deuna": "from:(deuna.app OR deuna.ec OR deunaapp.com)",
}


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"\s+", " ", "".join(ch for ch in nfkd if not unicodedata.combining(ch))).strip()


def build_gmail_search_query(sources: Sequence[str], period_start: str, period_end: str) -> str:
    """Build server-side Gmail query strictly bounded to approved sources and canonical dates."""
    if not sources or not set(sources).issubset(ALLOWED_PILOT_SOURCES):
        raise PilotPolicyError(f"Fuentes no permitidas: {sources!r}")
    s, e = validate_date_range(period_start, period_end)
    sender_clauses = " OR ".join(_SOURCE_SENDER_QUERIES[src] for src in sorted(set(sources)))
    return f"({sender_clauses}) after:{s} before:{e}"


class PersonalSyncStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.db_path.parent, 0o700)
        except OSError:
            pass
        self._last_context: dict[tuple[str, str], dict[str, Any]] = {}
        self._init_schema()
        if self.db_path.exists():
            os.chmod(self.db_path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = FULL;")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS pilot_quota (
                    account_email TEXT PRIMARY KEY,
                    used_messages INTEGER NOT NULL DEFAULT 0,
                    max_messages INTEGER NOT NULL DEFAULT 25
                );
                CREATE TABLE IF NOT EXISTS pilot_consents (
                    account_email TEXT PRIMARY KEY,
                    sources_csv TEXT NOT NULL,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    batch_limit INTEGER NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS imported_transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id TEXT NOT NULL,
                    gmail_msg_id TEXT NOT NULL,
                    tx_date TEXT,
                    amount_cents INTEGER,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    merchant TEXT NOT NULL,
                    entity TEXT NOT NULL,
                    tx_type TEXT NOT NULL,
                    operation_status TEXT NOT NULL DEFAULT 'APPROVED',
                    sender_domain_match INTEGER NOT NULL DEFAULT 0,
                    reference TEXT,
                    category TEXT NOT NULL,
                    raw_sha256 TEXT NOT NULL,
                    injection_detected INTEGER NOT NULL DEFAULT 0,
                    verification_status TEXT NOT NULL,
                    UNIQUE(owner_id, gmail_msg_id)
                );
                COMMIT;
                """
            )
            conn.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in conn.execute("PRAGMA table_info(imported_transactions)")}
            if "original_block" not in columns:
                conn.execute("ALTER TABLE imported_transactions ADD COLUMN original_block TEXT")
            conn.execute("""UPDATE imported_transactions SET original_block='DUPLICATE_CANDIDATE'
                WHERE original_block IS NULL AND verification_status='DUPLICATE_CANDIDATE'""")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS retain_gmail_original_block
                BEFORE UPDATE OF original_block ON imported_transactions
                WHEN OLD.original_block IS NOT NULL AND NEW.original_block IS NOT OLD.original_block
                BEGIN SELECT RAISE(ABORT,'original block is immutable'); END""")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS enforce_gmail_original_block
                BEFORE UPDATE OF verification_status ON imported_transactions
                WHEN OLD.original_block IS NOT NULL AND NEW.verification_status NOT IN
                    ('DUPLICATE_CANDIDATE','REJECTED')
                BEGIN SELECT RAISE(ABORT,'original duplicate block'); END""")
            from gmail_integration.category_rules import schema
            schema(conn)
            from finance.classifications import schema as classification_schema
            classification_schema(conn)
            conn.execute("COMMIT")
        finally:
            conn.close()

    def set_pilot_consent(
        self,
        account_email: str,
        sources: Sequence[str],
        period_start: str,
        period_end: str,
        batch_limit: int = 5,
    ) -> dict[str, Any]:
        if not sources or not set(sources).issubset(ALLOWED_PILOT_SOURCES):
            raise PilotPolicyError(f"Fuentes permitidas: {sorted(ALLOWED_PILOT_SOURCES)}")
        s, e = validate_date_range(period_start, period_end)
        if type(batch_limit) is not int or batch_limit < 1 or batch_limit > MAX_PILOT_MESSAGES:
            raise PilotPolicyError(f"batch_limit debe ser un entero entre 1 y {MAX_PILOT_MESSAGES}")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                INSERT INTO pilot_consents(account_email, sources_csv, period_start, period_end, batch_limit, revoked)
                VALUES (?, ?, ?, ?, ?, 0)
                ON CONFLICT(account_email) DO UPDATE SET
                    sources_csv = excluded.sources_csv,
                    period_start = excluded.period_start,
                    period_end = excluded.period_end,
                    batch_limit = excluded.batch_limit,
                    revoked = 0
                """,
                (account_email, ",".join(sorted(set(sources))), s, e, batch_limit),
            )
            conn.execute(
                "INSERT OR IGNORE INTO pilot_quota(account_email, used_messages, max_messages) VALUES (?, 0, ?)",
                (account_email, MAX_PILOT_MESSAGES),
            )
            conn.execute("COMMIT;")
        finally:
            conn.close()
        return self.get_quota_and_consent(account_email)

    def revoke_consent(self, account_email: str) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("UPDATE pilot_consents SET revoked = 1 WHERE account_email = ?", (account_email,))
            conn.execute("COMMIT;")
        finally:
            conn.close()

    def get_quota_and_consent(self, account_email: str) -> dict[str, Any]:
        conn = self._connect()
        try:
            q = conn.execute("SELECT used_messages, max_messages FROM pilot_quota WHERE account_email = ?", (account_email,)).fetchone()
            c = conn.execute("SELECT * FROM pilot_consents WHERE account_email = ?", (account_email,)).fetchone()
            return {
                "used_messages": int(q["used_messages"]) if q else 0,
                "max_messages": int(q["max_messages"]) if q else MAX_PILOT_MESSAGES,
                "consent_active": bool(c and int(c["revoked"]) == 0),
                "consent": dict(c) if c else None,
            }
        finally:
            conn.close()

    def reserve_quota(self, account_email: str, count: int) -> int:
        if type(count) is not int or count < 1:
            return 0
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            c = conn.execute("SELECT revoked, batch_limit FROM pilot_consents WHERE account_email = ?", (account_email,)).fetchone()
            if c is None or int(c["revoked"]) != 0:
                conn.execute("ROLLBACK;")
                raise PilotPolicyError("No existe consentimiento piloto activo para esta cuenta.")
            if count > int(c["batch_limit"]):
                conn.execute("ROLLBACK;")
                raise PilotPolicyError(f"Lote solicitado ({count}) excede el batch_limit consentido ({c['batch_limit']}).")
            conn.execute(
                "INSERT OR IGNORE INTO pilot_quota(account_email, used_messages, max_messages) VALUES (?, 0, ?)",
                (account_email, MAX_PILOT_MESSAGES),
            )
            q = conn.execute("SELECT used_messages, max_messages FROM pilot_quota WHERE account_email = ?", (account_email,)).fetchone()
            used, mx = int(q["used_messages"]), int(q["max_messages"])
            if used + count > mx:
                conn.execute("ROLLBACK;")
                raise PilotPolicyError(f"Cuota piloto excedida: {used}/{mx} usados, solicitados {count}.")
            conn.execute("UPDATE pilot_quota SET used_messages = ? WHERE account_email = ?", (used + count, account_email))
            conn.execute("COMMIT;")
            return used + count
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def ingest_extracted(self, items: Sequence[ExtractedTransaction]) -> dict[str, int]:
        inserted = 0
        skipped_existing = 0
        duplicates_flagged = 0
        inserted_ids = []
        personal_ids = []

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            for it in items:
                exists = conn.execute(
                    "SELECT id FROM imported_transactions WHERE owner_id = ? AND gmail_msg_id = ?",
                    (it.owner_id, it.gmail_msg_id),
                ).fetchone()
                if exists is not None:
                    skipped_existing += 1
                    continue

                status = it.verification_status
                if status == "PENDING_REVIEW" and it.tx_date and it.amount_cents is not None:
                    dup = conn.execute(
                        """
                        SELECT id FROM imported_transactions
                        WHERE owner_id = ? AND tx_date = ? AND amount_cents = ?
                          AND merchant = ? AND tx_type = ? AND currency = ?
                          AND (entity <> ? OR reference IS NULL OR ? IS NULL OR reference = ?)
                          AND verification_status != 'REJECTED'
                        """,
                        (it.owner_id, it.tx_date, it.amount_cents, it.merchant, it.tx_type,
                         it.currency, it.entity, it.reference, it.reference),
                    ).fetchone()
                    if dup is not None:
                        status = "DUPLICATE_CANDIDATE"
                        duplicates_flagged += 1

                cursor = conn.execute(
                    """
                    INSERT INTO imported_transactions(
                        owner_id, gmail_msg_id, tx_date, amount_cents, currency, merchant,
                        entity, tx_type, operation_status, sender_domain_match, reference,
                        category, raw_sha256, injection_detected, verification_status, original_block
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        it.owner_id, it.gmail_msg_id, it.tx_date, it.amount_cents, it.currency, it.merchant,
                        it.entity, it.tx_type, it.operation_status, 1 if it.sender_domain_match else 0,
                        it.reference, it.category, it.raw_sha256, 1 if it.injection_detected else 0, status, status if status == "DUPLICATE_CANDIDATE" else None,
                    ),
                )
                if it.explicit_purchase:
                    inserted_ids.append(cursor.lastrowid)
                if it.explicit_purchase or it.tx_type == 'INCOME':
                    personal_ids.append(cursor.lastrowid)
                inserted += 1
            from gmail_integration.category_rules import apply
            for owner in {it.owner_id for it in items}:
                apply(conn, owner, inserted_ids)
                from finance.classifications import apply_future
                apply_future(conn, owner, personal_ids)
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

        return {"inserted": inserted, "skipped_idempotent": skipped_existing, "duplicates_flagged": duplicates_flagged}

    def set_category(self, owner_id: str, tx_id: int, category: str) -> bool:
        conn = self._connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            try:
                previous = conn.execute("SELECT rule_id FROM personal_category_history WHERE owner_id=? AND tx_id=? AND state='applied' ORDER BY id DESC LIMIT 1", (owner_id,tx_id)).fetchone()
                changed = conn.execute(
                    """UPDATE imported_transactions SET category=?
                       WHERE owner_id=? AND id=? AND verification_status IN ('CONFIRMED','PENDING_REVIEW')""",
                    (category, owner_id, tx_id),
                ).rowcount == 1
                if previous and changed:
                    conn.execute("UPDATE personal_category_history SET state='corrected' WHERE owner_id=? AND tx_id=? AND state='applied'", (owner_id,tx_id))
                    conn.execute("UPDATE personal_category_rules SET active=0 WHERE owner_id=? AND id=?", (owner_id,previous['rule_id']))
                if changed:
                    conn.execute("UPDATE timi_classifications SET state='corrected' WHERE owner_id=? AND record_id=? AND state='active'", (owner_id,'gmail:'+str(tx_id)))
                conn.execute('COMMIT')
                return changed
            except Exception:
                if conn.in_transaction: conn.execute('ROLLBACK')
                raise
        finally:
            conn.close()

    def categorize_from_evidence(self, owner_id: str) -> dict[str, int]:
        from gmail_integration.category_rules import build_rules, apply
        conn = self._connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            rules = build_rules(conn, owner_id)
            changed = apply(conn, owner_id)
            conn.execute('COMMIT')
            return {'rules_created':rules, 'classified':changed}
        except Exception:
            if conn.in_transaction: conn.execute('ROLLBACK')
            raise
        finally: conn.close()

    def revert_automatic_category(self, owner_id: str, tx_id: int) -> bool:
        conn = self._connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute("SELECT * FROM personal_category_history WHERE owner_id=? AND tx_id=? AND state='applied' ORDER BY id DESC LIMIT 1",(owner_id,tx_id)).fetchone()
            if not row:
                conn.execute('ROLLBACK'); return False
            changed=conn.execute('UPDATE imported_transactions SET category=? WHERE owner_id=? AND id=? AND category=?',(row['old_category'],owner_id,tx_id,row['new_category'])).rowcount
            if not changed:
                conn.execute('ROLLBACK'); return False
            conn.execute("UPDATE personal_category_history SET state='reverted' WHERE id=?",(row['id'],))
            conn.execute('UPDATE personal_category_rules SET active=0 WHERE id=? AND owner_id=?',(row['rule_id'],owner_id))
            conn.execute('COMMIT'); return True
        except Exception:
            if conn.in_transaction: conn.execute('ROLLBACK')
            raise
        finally: conn.close()

    def list_transactions(self, owner_id: str, status: str | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            if status:
                rows = conn.execute(
                    "SELECT * FROM imported_transactions WHERE owner_id = ? AND verification_status = ? ORDER BY tx_date DESC, id DESC",
                    (owner_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM imported_transactions WHERE owner_id = ? ORDER BY tx_date DESC, id DESC",
                    (owner_id,),
                ).fetchall()
            auto = {r[0] for r in conn.execute("SELECT tx_id FROM personal_category_history WHERE owner_id=? AND state='applied'", (owner_id,))}
            return [dict(r, category_auto=r['id'] in auto) for r in rows]
        finally:
            conn.close()

    def reprocess_transaction(self, owner_id: str, gmail_msg_id: str, it: ExtractedTransaction) -> dict[str, Any]:
        """Atomically update an existing non-confirmed record by gmail_msg_id without duplicating or auto-confirming."""
        if it.verification_status == "CONFIRMED":
            raise ValueError("El reprocesamiento nunca puede confirmar automáticamente un movimiento.")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                """
                SELECT id, verification_status, original_block, category, merchant, entity
                FROM imported_transactions
                WHERE owner_id = ? AND gmail_msg_id = ?
                """,
                (owner_id, gmail_msg_id),
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK;")
                raise ValueError("Registro no encontrado para reprocesar.")
            if row["verification_status"] == "CONFIRMED":
                conn.execute("ROLLBACK;")
                raise ValueError("Un movimiento ya confirmado no puede sobreescribirse.")
            if row["original_block"] is not None:
                conn.execute("ROLLBACK;")
                raise ValueError("Bloqueo original de duplicado; no puede reprocesarse.")
            history = conn.execute("SELECT rule_id FROM personal_category_history WHERE owner_id=? AND tx_id=? AND state='applied' ORDER BY id DESC LIMIT 1", (owner_id,row['id'])).fetchone()
            same_merchant = row['merchant'] == it.merchant and row['entity'] == it.entity
            if (it.tx_type != 'EXPENSE' or not same_merchant) and history:
                conn.execute("UPDATE personal_category_history SET state='corrected' WHERE owner_id=? AND tx_id=? AND state='applied'", (owner_id,row['id']))
                conn.execute("UPDATE personal_category_rules SET active=0 WHERE owner_id=? AND id=?", (owner_id,history['rule_id']))
            old_category = row['category'] or ''
            category = (old_category if same_merchant and it.tx_type == 'EXPENSE' and old_category.lower() not in ('','sin_clasificar','sin clasificar') else it.category)
            conn.execute(
                """
                UPDATE imported_transactions
                SET tx_date = ?, amount_cents = ?, currency = ?, merchant = ?,
                    entity = ?, tx_type = ?, operation_status = ?, sender_domain_match = ?,
                    reference = ?, category = ?, raw_sha256 = ?, injection_detected = ?,
                    verification_status = ?
                WHERE id = ? AND owner_id = ? AND verification_status != 'CONFIRMED'
                """,
                (
                    it.tx_date, it.amount_cents, it.currency, it.merchant,
                    it.entity, it.tx_type, it.operation_status, 1 if it.sender_domain_match else 0,
                    it.reference, category, it.raw_sha256, 1 if it.injection_detected else 0,
                    it.verification_status, row["id"], owner_id,
                ),
            )
            from gmail_integration.category_rules import apply
            if it.explicit_purchase:
                apply(conn, owner_id, [row['id']])
            conn.execute("COMMIT;")
            return {
                "id": int(row["id"]),
                "gmail_msg_id": gmail_msg_id,
                "amount_cents": it.amount_cents,
                "tx_date": it.tx_date,
                "merchant": it.merchant,
                "reference": it.reference,
                "tx_type": it.tx_type,
                "verification_status": it.verification_status,
            }
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def bulk_review_transactions(self, owner_id: str, tx_ids: Sequence[int], decision: str) -> dict[str, int]:
        """Explicit bulk review for selected PENDING_REVIEW transactions only."""
        if decision not in ("CONFIRMED", "REJECTED"):
            raise ValueError("La revisión masiva solo admite CONFIRMED o REJECTED.")
        updated = 0
        skipped = 0
        for tid in tx_ids:
            try:
                if self.review_transaction(owner_id, int(tid), decision):
                    updated += 1
                else:
                    skipped += 1
            except ValueError:
                skipped += 1
        return {"updated": updated, "skipped": skipped}

    def dashboard_analytics(
        self,
        owner_id: str,
        period_start: str | None = None,
        period_end: str | None = None,
        entity: str | None = None,
        category: str | None = None,
        tx_type: str | None = None,
    ) -> dict[str, Any]:
        """Compute SQLite-backed financial analytics over confirmed movements (never conflating net flow with bank balance)."""
        rows = self.list_transactions(owner_id)
        confirmed = [
            r for r in rows
            if r["verification_status"] == "CONFIRMED"
            and isinstance(r["amount_cents"], int)
            and (not period_start or (r["tx_date"] or "") >= period_start)
            and (not period_end or (r["tx_date"] or "") <= period_end)
            and (not entity or r["entity"] == entity)
            and (not category or r["category"] == category)
            and (not tx_type or r["tx_type"] == tx_type)
        ]
        income = sum(r["amount_cents"] for r in confirmed if r["tx_type"] == "INCOME")
        expense = sum(r["amount_cents"] for r in confirmed if r["tx_type"] == "EXPENSE")
        internal = sum(r["amount_cents"] for r in confirmed if r["tx_type"] == "TRANSFER_INTERNAL")
        by_category: dict[str, int] = {}
        by_month: dict[str, dict[str, int]] = {}
        merchants: dict[str, int] = {}
        for r in confirmed:
            ym = (r["tx_date"] or "sin_fecha")[:7]
            bucket = by_month.setdefault(ym, {"income_cents": 0, "expense_cents": 0, "count": 0})
            bucket["count"] += 1
            if r["tx_type"] == "EXPENSE":
                by_category[r["category"]] = by_category.get(r["category"], 0) + r["amount_cents"]
                merchants[r["merchant"]] = merchants.get(r["merchant"], 0) + r["amount_cents"]
                bucket["expense_cents"] += r["amount_cents"]
            elif r["tx_type"] == "INCOME":
                bucket["income_cents"] += r["amount_cents"]
        top_merchants = sorted(merchants.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        return {
            "total_income_cents": income,
            "total_expense_cents": expense,
            "net_flow_cents": income - expense,
            "net_flow_is_bank_balance": False,
            "internal_transfers_cents": internal,
            "by_category_cents": by_category,
            "by_month": dict(sorted(by_month.items())),
            "top_merchants": [{"merchant": m, "amount_cents": c} for m, c in top_merchants],
            "counts": {
                "total": len(rows),
                "confirmed": sum(1 for r in rows if r["verification_status"] == "CONFIRMED"),
                "pending_review": sum(1 for r in rows if r["verification_status"] == "PENDING_REVIEW"),
                "duplicate_candidate": sum(1 for r in rows if r["verification_status"] == "DUPLICATE_CANDIDATE"),
                "incomplete": sum(1 for r in rows if r["verification_status"] == "INCOMPLETE"),
                "rejected_or_notices": sum(1 for r in rows if r["verification_status"] == "REJECTED"),
            },
        }

    def existing_msg_ids(self, owner_id: str) -> set[str]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT gmail_msg_id FROM imported_transactions WHERE owner_id = ?",
                (owner_id,),
            ).fetchall()
            return {str(r[0]) for r in rows}
        finally:
            conn.close()

    def review_transaction(self, owner_id: str, tx_id: int, decision: str) -> bool:
        """Strict state machine: QUARANTINE/INCOMPLETE/DUPLICATE_CANDIDATE can NEVER be laundered into CONFIRMED."""
        if decision not in ("CONFIRMED", "REJECTED", "PENDING_REVIEW"):
            raise ValueError(f"Invalid review decision: {decision}")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                """
                SELECT amount_cents, tx_date, verification_status, operation_status, sender_domain_match, original_block
                FROM imported_transactions WHERE id = ? AND owner_id = ?
                """,
                (tx_id, owner_id),
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK;")
                return False
            cur_status = str(row["verification_status"])
            if row["original_block"] is not None and decision != "REJECTED":
                raise ValueError("Bloqueo original de duplicado; sólo puede rechazarse.")
            eligible_for_review = (
                int(row["sender_domain_match"]) == 1
                and row["amount_cents"] is not None
                and row["tx_date"] is not None
                and str(row["operation_status"]) == "APPROVED"
            )

            # Strict state machine transitions
            if cur_status == decision:
                conn.execute("ROLLBACK;")
                raise ValueError(f"Transición redundante: el movimiento ya está en {cur_status}.")
            if cur_status in ("QUARANTINE", "INCOMPLETE", "DUPLICATE_CANDIDATE"):
                if decision != "REJECTED":
                    conn.execute("ROLLBACK;")
                    raise ValueError(f"Transición prohibida: {cur_status} solo puede pasar a REJECTED (no a {decision}).")
            elif cur_status == "REJECTED":
                if decision == "CONFIRMED":
                    conn.execute("ROLLBACK;")
                    raise ValueError("Transición prohibida: REJECTED no puede pasar directamente a CONFIRMED.")
                if decision == "PENDING_REVIEW" and not eligible_for_review:
                    conn.execute("ROLLBACK;")
                    raise ValueError("Transición prohibida: el movimiento no cumple criterios de elegibilidad (remitente/fecha/importe/aprobado).")
            elif cur_status == "PENDING_REVIEW":
                if decision == "CONFIRMED" and not eligible_for_review:
                    conn.execute("ROLLBACK;")
                    raise ValueError("No se puede confirmar un movimiento inelegible (sin fecha/importe válido o no aprobado).")

            cur = conn.execute(
                "UPDATE imported_transactions SET verification_status = ? WHERE id = ? AND owner_id = ?",
                (decision, tx_id, owner_id),
            )
            conn.execute("COMMIT;")
            return cur.rowcount == 1
        finally:
            conn.close()

    def delete_all_owner_data(self, owner_id: str) -> int:
        """Delete all imported and documentary financial data for owner_id without resetting cumulative pilot_quota."""
        for key in list(self._last_context):
            if key[0] == owner_id:
                self._last_context.pop(key, None)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute("DELETE FROM imported_transactions WHERE owner_id = ?", (owner_id,))
            deleted = cur.rowcount
            conn.execute("DELETE FROM personal_category_rules WHERE owner_id = ?", (owner_id,))
            conn.execute("DELETE FROM timi_classifications WHERE owner_id = ?", (owner_id,))
            conn.execute("DELETE FROM timi_classification_preferences WHERE owner_id = ?", (owner_id,))
            conn.execute("DELETE FROM timi_amount_rules WHERE owner_id = ?", (owner_id,))
            conn.execute("DELETE FROM timi_family_patterns WHERE owner_id = ?", (owner_id,))
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for tbl in ("bank_statements", "statement_movements", "reconciliation_links"):
                if tbl in tables:
                    deleted += conn.execute(f"DELETE FROM {tbl} WHERE owner_id = ?", (owner_id,)).rowcount
            conn.execute("COMMIT;")
            return deleted
        finally:
            conn.close()

    def _parse_personal_period(self, norm: str, ref: _dt.date) -> tuple[str, str]:
        if re.search(r"\bhoy\b", norm):
            return ref.isoformat(), (ref + _dt.timedelta(days=1)).isoformat()
        if re.search(r"\bayer\b", norm):
            d = ref - _dt.timedelta(days=1)
            return d.isoformat(), (d + _dt.timedelta(days=1)).isoformat()
        if re.search(r"\besta\s+semana\b", norm):
            mon = ref - _dt.timedelta(days=ref.weekday())
            return mon.isoformat(), (mon + _dt.timedelta(days=7)).isoformat()
        if re.search(r"\bmes\s+anterior\b|\bmes\s+pasado\b", norm):
            y, m = (ref.year - 1, 12) if ref.month == 1 else (ref.year, ref.month - 1)
            return _dt.date(y, m, 1).isoformat(), _dt.date(ref.year, ref.month, 1).isoformat()
        m_nov = re.search(r"\bnoviembre\s+(?:de\s+)?(20\d{2})\b", norm)
        if m_nov:
            yr = int(m_nov.group(1))
            return f"{yr}-11-01", f"{yr}-12-01"
        # Default current month
        start = _dt.date(ref.year, ref.month, 1)
        end = _dt.date(ref.year + 1, 1, 1) if ref.month == 12 else _dt.date(ref.year, ref.month + 1, 1)
        return start.isoformat(), end.isoformat()

    def answer_personal_query(
        self,
        owner_id: str,
        question: str,
        ref_date_iso: str | None = None,
        *, conversation_id: str | None = None, period_override: tuple[str, str] | None = None,
    ) -> dict[str, Any]:
        """FINEX Intelligence integrated personal query engine (reuses controlled interpreter + independent verification)."""
        from agent.interpreter import interpret_spanish_query
        from contracts.types import AgentStatus, AllowedIntent

        n = _norm(question)
        if re.fullmatch(
            r"(hola(?:[ ,]+timi)?|buenos dias|buenas tardes|buenas noches|hey|saludos)[!.,?¡¿ ]*", n
        ):
            return {
                "status": "INFO",
                "intent": "GREETING",
                "natural_reply": "¡Hola! Estás en tu modo personal de FINEX. Pregúntame por tus movimientos confirmados.",
            }
        if re.fullmatch(r"(gracias|muchas gracias)[!.,?]*", n):
            return {
                "status": "INFO",
                "intent": "THANKS",
                "natural_reply": "¡Con gusto!",
            }

        ref = (
            _dt.date.fromisoformat(ref_date_iso)
            if ref_date_iso
            else _dt.datetime.now(GUAYAQUIL_TZ).date()
        )
        from finance.personal_intelligence import PersonalFinancialIntelligence
        from finance.canonical import category as canonical_category

        def project(start, stop, intent, category=None, entity=None):
            end = (_dt.date.fromisoformat(stop) - _dt.timedelta(days=1)).isoformat()
            snap = PersonalFinancialIntelligence(self.db_path).snapshot(
                owner_id, start, end
            )
            audit = snap["audit"]
            if audit["errors"]:
                return dict(
                    status="INCONSISTENT",
                    audit=audit,
                    natural_reply="No se pudo conciliar el conjunto. Revisa los detalles técnicos.",
                )
            kind = "INCOME" if intent == "TOTAL_INCOME" else "EXPENSE"
            rows = [
                r
                for r in snap["records"]
                if r["tx_type"] == kind
                and (not category or r["category"] == canonical_category(category))
                and (not entity or r["entity"] == entity)
            ]
            u = snap["provisional_and_uncertainty"]
            result = dict(
                intent=intent,
                period_start=start,
                period_end=stop,
                category=category,
                entity=entity,
                pending_count=u["pending_review_count"]
                + u["duplicate_candidates_count"],
                audit=audit,
            )
            if intent == "TOTAL_EXPENSES":
                self._last_context[(owner_id, conversation_id or owner_id)] = result.copy()
            label = "ingresos" if kind == "INCOME" else "gastos"
            note = (
                " Cobertura parcial de extractos. Hay diferencias con las cabeceras."
                if audit["gaps"]
                else ""
            )
            if u["uncertain_dates"]:
                note += f" Fuera del cálculo: {u['uncertain_dates']} registros sin fecha fiable."
            if not rows:
                return dict(
                    result,
                    status="NO_DATA",
                    natural_reply=f"No hay {label} cuantificables en el período y filtros solicitados."
                    + note,
                )
            if intent == "TOP_MERCHANT":
                from collections import Counter

                amounts = Counter()
                for row in rows:
                    amounts[row["merchant"] or "Sin identificar"] += row["amount_cents"]
                name, total = amounts.most_common(1)[0]
                result["merchant"] = name
                label = f"gastos en {name} (mayor importe agrupado)"
            else:
                total = sum(r["amount_cents"] for r in rows)
            return dict(
                result,
                status="PARTIAL" if audit["gaps"] or audit["provisional"] or audit["uncertain"] else "VERIFIED",
                count=len(rows),
                exact_amount_cents=total,
                natural_reply=f"Subtotal de {label} del {start} al {end}: {fmt_usd(total)}."
                + note,
            )

        # Isolated per-owner follow-up context
        prev = self._last_context.get((owner_id, conversation_id or owner_id))
        if prev and re.search(r"\b(y\s+la\s+semana\s+anterior|semana\s+pasada)\b", n):
            mon = ref - _dt.timedelta(days=ref.weekday() + 7)
            return project(
                mon.isoformat(),
                (mon + _dt.timedelta(days=7)).isoformat(),
                "TOTAL_EXPENSES",
                prev.get("category"),
                prev.get("entity"),
            )
        if prev and re.search(
            r"\b(?:y\s+)?sol(?:o|amente)\s+(?:en\s+)?(?:alimentacion|comida)\b", n
        ):
            return project(
                prev["period_start"],
                prev["period_end"],
                "TOTAL_EXPENSES",
                "alimentacion",
                prev.get("entity"),
            )

        if "duplicad" in n:
            dups = self.list_transactions(owner_id, "DUPLICATE_CANDIDATE")
            return {
                "status": "AMBIGUOUS" if dups else "INFO",
                "intent": "CHECK_DUPLICATES",
                "count": len(dups),
                "natural_reply": f"Tienes {len(dups)} posible(s) duplicado(s) pendiente(s) de revisión.",
            }

        if "comercio" in n and any(w in n for w in ("mas", "mayor")):
            # Use the same calendar and category rules as the expense query.
            parsed_top = interpret_spanish_query(
                "gastos " + question, clock_date=ref.isoformat()
            )
            if parsed_top.status in (
                AgentStatus.CLARIFICATION_REQUIRED,
                AgentStatus.OUT_OF_SCOPE,
            ):
                return {
                    "status": parsed_top.status.value,
                    "intent": None,
                    "natural_reply": parsed_top.note,
                }
            start, end = parsed_top.period_start, parsed_top.period_end
            entity = (
                "deuna"
                if "deuna" in n
                else ("banco_pichincha" if "pichincha" in n else None)
            )
            return project(start, end, "TOP_MERCHANT", parsed_top.category, entity)

        # Use FINEX Intelligence controlled Spanish interpreter for strict period/category/intent resolution
        parsed = interpret_spanish_query(question, clock_date=ref.isoformat())
        if parsed.status in (
            AgentStatus.CLARIFICATION_REQUIRED,
            AgentStatus.OUT_OF_SCOPE,
        ):
            return {
                "status": parsed.status.value,
                "intent": None,
                "natural_reply": parsed.note,
            }

        p_start, p_end = parsed.period_start, parsed.period_end
        if period_override:
            p_start, inclusive_end = period_override
            p_end = (_dt.date.fromisoformat(inclusive_end) + _dt.timedelta(days=1)).isoformat()
        entity = (
            "deuna"
            if "deuna" in n
            else ("banco_pichincha" if "pichincha" in n else None)
        )

        if parsed.intent in (AllowedIntent.TOTAL_INCOME, AllowedIntent.TOTAL_EXPENSES):
            return project(p_start, p_end, parsed.intent.value, parsed.category, entity)
        return dict(
            status="CLARIFICATION_REQUIRED",
            intent=None,
            natural_reply="¿Qué período te interesa?",
        )
