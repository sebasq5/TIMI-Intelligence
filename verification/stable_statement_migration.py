"""Prepare an isolated, fail-closed reconciliation candidate.

Inputs are two snapshots of the same owner's ledger. This module does not
open the live ledger for writing. Uncertain transfers stay provisional.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from collections import Counter
from contextlib import closing
from pathlib import Path

COLUMNS = ("row_index", "entity", "masked_account", "tx_date", "doc_ref",
           "description", "amount_cents", "signed_cents", "running_balance_cents")
KEY = ("owner_id", "statement_msg_id", "tx_date", "doc_ref", "running_balance_cents")


def _key(row):
    values = tuple(row[k] for k in KEY)
    if any(v is None or v == "" for v in values[:-1]):
        raise ValueError("La identidad de una fila está incompleta")
    return values


def apply_to_copy(copy: Path, candidate: Path) -> dict:
    """Apply the candidate only to a specifically designated audit copy."""
    copy, candidate = copy.resolve(), candidate.resolve()
    safe = (Path(__file__).resolve().parents[1] / "data" / "timi_audit_20261216").resolve()
    if copy.parent != safe or copy.name != "stable_candidate.sqlite3" or candidate.parent != safe or candidate.name != "candidate.sqlite3":
        raise ValueError("Solo se permite modificar la copia de auditoría designada")
    if not copy.is_file() or not candidate.is_file():
        raise ValueError("Falta una copia de auditoría")
    with closing(sqlite3.connect(f"file:{candidate}?mode=ro", uri=True)) as src, closing(sqlite3.connect(copy)) as dst:
        src.row_factory = dst.row_factory = sqlite3.Row
        src.execute("BEGIN")
        dst.execute("BEGIN IMMEDIATE")
        old = [dict(r) for r in dst.execute("SELECT * FROM statement_movements")]
        new = [dict(r) for r in src.execute("SELECT * FROM statement_movements")]
        old_counts, new_counts = Counter(map(_key, old)), Counter(map(_key, new))
        if any(n != 1 for n in old_counts.values()) or any(n != 1 for n in new_counts.values()) or not old_counts.keys() <= new_counts.keys():
            raise ValueError("No se puede establecer una correspondencia única")
        old_by_key = {_key(r): r for r in old}
        new_by_key = {_key(r): r for r in new}
        for key, row in old_by_key.items():
            if key[-1] is None and any(row[c] != new_by_key[key][c] for c in COLUMNS):
                raise ValueError("Una fila sin saldo no puede identificarse con seguridad")
        old_statements = {(r["owner_id"], r["gmail_msg_id"]): dict(r) for r in dst.execute("SELECT * FROM bank_statements")}
        new_statements = {(r["owner_id"], r["gmail_msg_id"]): dict(r) for r in src.execute("SELECT * FROM bank_statements")}
        if old_statements != new_statements:
            raise ValueError("Los documentos fuente o sus cabeceras no coinciden")
        for table in ("imported_transactions", "pilot_consents", "pilot_quota"):
            present = [c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None for c in (src, dst)]
            if present[0] != present[1]:
                raise ValueError("El esquema de los avisos no coincide")
            if present[0]:
                original = [tuple(r) for r in dst.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                proposed = [tuple(r) for r in src.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                if original != proposed:
                    raise ValueError("Los avisos o permisos cambiaron desde la copia candidata")
        # A negative temporary position avoids UNIQUE collisions during shifts.
        dst.execute("UPDATE statement_movements SET row_index=-id")
        dst.execute("""CREATE TABLE IF NOT EXISTS statement_transfer_review(
            owner_id TEXT NOT NULL, statement_movement_id INTEGER NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('PENDING','OWN','OTHER')),
            PRIMARY KEY(owner_id, statement_movement_id))""")
        for key, row in new_by_key.items():
            if key in old_by_key:
                oldrow = old_by_key[key]
                assignments = ",".join(f"{name}=?" for name in COLUMNS)
                dst.execute(f"UPDATE statement_movements SET {assignments} WHERE id=? AND owner_id=?",
                            [row[n] for n in COLUMNS] + [oldrow["id"], row["owner_id"]])
                target_id = oldrow["id"]
            else:
                names = ("owner_id", "statement_msg_id") + COLUMNS + ("is_internal_transfer",)
                cur = dst.execute(f"INSERT INTO statement_movements ({','.join(names)}) VALUES ({','.join('?' for _ in names)})",
                                  [row[n] for n in names[:-1]] + [0])
                target_id = cur.lastrowid
            if row["is_internal_transfer"] or (key in old_by_key and old_by_key[key]["is_internal_transfer"]):
                dst.execute("INSERT OR IGNORE INTO statement_transfer_review VALUES (?,?, 'PENDING')", (row["owner_id"], target_id))
        # Keep every previously saved link and map new candidate links to stable IDs.
        target_by_key = {_key(dict(r)): r["id"] for r in dst.execute("SELECT * FROM statement_movements")}
        candidate_by_id = {(r["owner_id"], r["id"]): r for r in new}
        added = 0
        for link in src.execute("SELECT * FROM reconciliation_links"):
            row = candidate_by_id.get((link["owner_id"], link["statement_movement_id"]))
            if not row:
                raise ValueError("Enlace de origen huérfano")
            target = target_by_key[_key(row)]
            saved = dst.execute("SELECT match_level FROM reconciliation_links WHERE owner_id=? AND statement_movement_id=? AND gmail_tx_id=?", (link["owner_id"], target, link["gmail_tx_id"])).fetchone()
            if saved and saved[0] != link["match_level"]:
                raise ValueError("El enlace contradice una decisión anterior")
            if not saved:
                if link["match_level"] != "PROBABLE_DATE_AMOUNT_ENTITY":
                    raise ValueError("Nuevo enlace no revisado")
                mail = dst.execute("SELECT * FROM imported_transactions WHERE owner_id=? AND id=?", (link["owner_id"], link["gmail_tx_id"])).fetchone()
                if (not mail or mail["entity"] != row["entity"] or mail["amount_cents"] != row["amount_cents"]
                    or mail["tx_type"] not in ("INCOME", "EXPENSE")
                    or (row["signed_cents"] > 0) != (mail["tx_type"] == "INCOME")
                    or abs((date.fromisoformat(mail["tx_date"]) - date.fromisoformat(row["tx_date"])).days) > 1):
                    raise ValueError("La coincidencia propuesta no supera la verificación")
                if dst.execute("SELECT 1 FROM reconciliation_links WHERE owner_id=? AND (statement_movement_id=? OR gmail_tx_id=?)", (link["owner_id"], target, link["gmail_tx_id"])).fetchone():
                    raise ValueError("La coincidencia propuesta ya tiene otra asociación")
                dst.execute("INSERT INTO reconciliation_links VALUES (?,?,?,?)", (link["owner_id"], target, link["gmail_tx_id"], link["match_level"]))
                added += 1
        orphan = dst.execute("""SELECT count(*) FROM reconciliation_links l
            LEFT JOIN statement_movements m ON m.owner_id=l.owner_id AND m.id=l.statement_movement_id
            LEFT JOIN imported_transactions g ON g.owner_id=l.owner_id AND g.id=l.gmail_tx_id
            WHERE m.id IS NULL OR g.id IS NULL""").fetchone()[0]
        review_orphan = dst.execute("""SELECT count(*) FROM statement_transfer_review r
            LEFT JOIN statement_movements m ON m.owner_id=r.owner_id AND m.id=r.statement_movement_id
            WHERE m.id IS NULL""").fetchone()[0]
        if orphan or review_orphan or dst.execute("PRAGMA foreign_key_check").fetchone() or dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("La copia no supera la verificación de integridad")
        dst.commit()
        return {"preserved": len(old), "inserted": len(new)-len(old), "new_links": added,
                "pending_transfers": dst.execute("SELECT count(*) FROM statement_transfer_review WHERE status='PENDING'").fetchone()[0]}
