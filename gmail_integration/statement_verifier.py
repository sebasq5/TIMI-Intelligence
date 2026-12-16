"""In-memory deterministic PDF bank statement parser, accounting verifier, continuity checker, and Gmail reconciler."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gmail_integration.extractor import _AMOUNT_TOKEN, _parse_cents_token

MAX_PDF_BYTES = 5 * 1024 * 1024

_MONTHS_ES = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12,
}


@dataclass(frozen=True, slots=True)
class StatementMovement:
    row_index: int
    tx_date: str
    doc_ref: str
    description: str
    amount_cents: int
    signed_cents: int
    running_balance_cents: int | None
    is_internal_transfer: bool


@dataclass(frozen=True, slots=True)
class StatementSummary:
    gmail_msg_id: str
    owner_id: str
    entity: str
    masked_account: str
    period_label: str | None
    opening_balance_cents: int | None
    total_credits_cents: int | None
    total_debits_cents: int | None
    interest_cents: int
    closing_balance_cents: int | None
    equation_verified: bool
    discrepancy_cents: int | None
    movements_count: int
    running_balance_verified: bool
    pdf_sha256: str
    movements: tuple[StatementMovement, ...] = ()


def normalize_bank_ref(ref: str | None) -> str:
    """Normalize bank reference by stripping whitespace/hyphens and leading zeros without dropping significant digits."""
    if not ref:
        return ""
    alnum = re.sub(r"[^A-Za-z0-9]", "", ref).upper()
    stripped = alnum.lstrip("0")
    return stripped or ("0" if alnum else "")


def extract_pdf_text_in_memory(pdf_bytes: bytes, timeout_s: float = 10.0) -> str:
    """Extract text from unencrypted PDF bytes in memory via pdftotext (no disk writes)."""
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise ValueError("PDF excede límite de 5 MiB")
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Archivo no es un PDF válido")
    if b"/Encrypt" in pdf_bytes:
        raise PermissionError("PDF cifrado: requiere contraseña del usuario")
    proc = subprocess.run(
        ["pdftotext", "-layout", "-", "-"],
        input=pdf_bytes,
        capture_output=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError("No se pudo extraer texto del PDF")
    return proc.stdout.decode("utf-8", errors="replace")


def _extract_summary_cents(text: str, label_re: str) -> int | None:
    """Match right-aligned summary line, skipping optional count '(N)' and handling '$-' or '-' signs."""
    m = re.search(
        rf"(?:{label_re})\s*[:\-]?\s*(?:\(\s*\d+\s*\)\s*)?(?:USD\$?|US\$|\$)?\s*[+-]?\s*(?:USD\$?|US\$|\$)?\s*{_AMOUNT_TOKEN}(?!\d|[.,]\d)",
        text,
        re.I,
    )
    return _parse_cents_token(m.group(1)) if m else None


def _extract_movements(text: str, entity: str, default_year: int = 2026) -> list[StatementMovement]:
    movements: list[StatementMovement] = []
    date_prefix = re.compile(r"^(?:(\d{2})/(\d{2})/(20\d{2})|(\d{2})-([a-z]{3})\.?)\b", re.I)
    money_tok = re.compile(rf"^[+-]?\s*(?:USD\$?|US\$|\$)?\s*[+-]?\s*{_AMOUNT_TOKEN}$", re.I)
    idx = 0
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        dm = date_prefix.match(line)
        if not dm:
            continue
        if dm.group(1):
            tx_date = f"{dm.group(3)}-{dm.group(2)}-{dm.group(1)}"
        else:
            mon = _MONTHS_ES.get((dm.group(5) or "").lower())
            if not mon:
                continue
            tx_date = f"{default_year:04d}-{mon:02d}-{int(dm.group(4)):02d}"
        cols = [c.strip() for c in re.split(r"\s{2,}", line[dm.end():].strip()) if c.strip()]
        if len(cols) < 3:
            continue
        money_vals: list[tuple[str, int]] = []
        while cols and len(money_vals) < 2:
            mm = money_tok.match(cols[-1])
            if not mm:
                break
            parsed = _parse_cents_token(mm.group(1))
            if parsed is None:
                break
            money_vals.insert(0, (cols.pop(), parsed))
        if not money_vals or not cols:
            continue
        amt_str, amt = money_vals[0]
        bal = money_vals[1][1] if len(money_vals) == 2 else None
        doc_ref = ""
        desc_parts: list[str] = []
        for c in cols:
            if not doc_ref and re.fullmatch(r"[A-Za-z0-9-]{4,20}", c):
                doc_ref = c
            elif not re.fullmatch(r"\d{1,3}", c):
                desc_parts.append(c)
        if not doc_ref:
            continue
        desc = " ".join(desc_parts) or "Movimiento bancario"
        desc_low = desc.lower()
        is_debit = "-" in amt_str or any(
            k in desc_low for k in ("debito", "débito", "retiro", "pago", "compra", "comision", "comisión")
        )
        signed = -amt if is_debit else amt
        is_internal = any(k in desc_low for k in ("entre cuentas", "recarga de saldo", "cuenta propia"))
        idx += 1
        movements.append(
            StatementMovement(
                row_index=idx,
                tx_date=tx_date,
                doc_ref=doc_ref,
                description=desc[:120],
                amount_cents=amt,
                signed_cents=signed,
                running_balance_cents=bal,
                is_internal_transfer=is_internal,
            )
        )
    return movements


def parse_statement_text(owner_id: str, gmail_msg_id: str, entity: str, text: str, pdf_bytes: bytes) -> StatementSummary:
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()

    opening = _extract_summary_cents(text, r"saldo\s+(?:inicial|anterior)")
    credits = _extract_summary_cents(text, r"(?:dep[oó]sito\s*/\s*cr[eé]ditos|(?:total\s+)?(?:cr[eé]ditos|dep[oó]sitos|abonos))")
    debits = _extract_summary_cents(text, r"(?:cheques\s*/\s*d[eé]bitos|(?:total\s+)?(?:d[eé]bitos|retiros|cargos))")
    interest = _extract_summary_cents(text, r"inter[eé]s\s+periodo") or 0
    closing = _extract_summary_cents(text, r"saldo\s+(?:final|actual|al\s+corte|contable)")

    acc_m = re.search(r"(?:cuenta|cta\.?)\s*(?:nro\.?|n[uú]mero)?\s*[:#-]?\s*([X*\d-]{4,20})", text, re.I)
    raw_acc = acc_m.group(1) if acc_m else ""
    masked_acc = ("xxxx" + raw_acc[-4:]) if len(raw_acc) >= 4 else "xxxx"

    per_m = re.search(
        r"(?:fecha\s+este\s+corte|per[ií]odo|desde|corte)\s*(?:\([^)]*\))?\s*[:\-]?\s*([0-9]{2}[/-][0-9]{2}[/-]20\d{2})",
        text,
        re.I,
    )
    period_label = per_m.group(1).strip() if per_m else None
    year = int(period_label[-4:]) if period_label and period_label[-4:].isdigit() else 2026

    verified = False
    discrepancy: int | None = None
    if all(v is not None for v in (opening, credits, debits, closing)):
        expected = int(opening) + int(credits) + int(interest) - int(debits)  # type: ignore[arg-type]
        discrepancy = int(closing) - expected  # type: ignore[arg-type]
        verified = discrepancy == 0

    movements = _extract_movements(text, entity, default_year=year)
    rb_verified = False
    if movements and opening is not None and all(m.running_balance_cents is not None for m in movements):
        prev = int(opening)
        rb_ok = True
        for mv in movements:
            if mv.running_balance_cents not in (prev + mv.amount_cents, prev - mv.amount_cents):
                rb_ok = False
                break
            prev = int(mv.running_balance_cents)  # type: ignore[arg-type]
        rb_verified = rb_ok

    return StatementSummary(
        gmail_msg_id=gmail_msg_id,
        owner_id=owner_id,
        entity=entity,
        masked_account=masked_acc,
        period_label=period_label,
        opening_balance_cents=opening,
        total_credits_cents=credits,
        total_debits_cents=debits,
        interest_cents=interest,
        closing_balance_cents=closing,
        equation_verified=verified,
        discrepancy_cents=discrepancy,
        movements_count=len(movements),
        running_balance_verified=rb_verified,
        pdf_sha256=pdf_sha,
        movements=tuple(movements),
    )


def save_statement_summary(db_path: Path, s: StatementSummary) -> None:
    conn = sqlite3.connect(db_path, timeout=5)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bank_statements(
                owner_id TEXT, gmail_msg_id TEXT, entity TEXT, masked_account TEXT,
                period_label TEXT, opening_balance_cents INTEGER, total_credits_cents INTEGER,
                total_debits_cents INTEGER, closing_balance_cents INTEGER,
                equation_verified INTEGER, discrepancy_cents INTEGER, pdf_sha256 TEXT,
                PRIMARY KEY(owner_id, gmail_msg_id)
            )
            """
        )
        conn.execute("DROP TABLE IF EXISTS statement_movements_old")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(statement_movements)").fetchall()}
        if cols and "row_index" not in cols:
            conn.execute("DROP TABLE statement_movements")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS statement_movements(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id TEXT, statement_msg_id TEXT, row_index INTEGER, entity TEXT, masked_account TEXT,
                tx_date TEXT, doc_ref TEXT, description TEXT, amount_cents INTEGER,
                signed_cents INTEGER, running_balance_cents INTEGER, is_internal_transfer INTEGER,
                UNIQUE(owner_id, statement_msg_id, row_index)
            )
            """
        )
        conn.execute(
            "INSERT OR REPLACE INTO bank_statements VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                s.owner_id, s.gmail_msg_id, s.entity, s.masked_account, s.period_label,
                s.opening_balance_cents, s.total_credits_cents, s.total_debits_cents,
                s.closing_balance_cents, 1 if s.equation_verified else 0,
                s.discrepancy_cents, s.pdf_sha256,
            ),
        )
        conn.execute("DELETE FROM statement_movements WHERE owner_id=? AND statement_msg_id=?", (s.owner_id, s.gmail_msg_id))
        for mv in s.movements:
            conn.execute(
                """
                INSERT INTO statement_movements(
                    owner_id, statement_msg_id, row_index, entity, masked_account, tx_date, doc_ref,
                    description, amount_cents, signed_cents, running_balance_cents, is_internal_transfer
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    s.owner_id, s.gmail_msg_id, mv.row_index, s.entity, s.masked_account, mv.tx_date, mv.doc_ref,
                    mv.description, mv.amount_cents, mv.signed_cents, mv.running_balance_cents,
                    1 if mv.is_internal_transfer else 0,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def verify_account_continuity(db_path: Path, owner_id: str) -> list[dict[str, Any]]:
    """Verify closing_balance[t] == opening_balance[t+1] across consecutive statements of the same account."""
    conn = sqlite3.connect(db_path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM bank_statements WHERE owner_id=? AND period_label IS NOT NULL", (owner_id,)
        ).fetchall()
    finally:
        conn.close()

    def _pdate(lbl: str) -> str:
        m = re.match(r"(\d{2})[/-](\d{2})[/-](20\d{2})", lbl)
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else lbl

    by_acc: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_acc.setdefault(r["masked_account"], []).append(dict(r))

    checks = []
    for acc, stmts in sorted(by_acc.items()):
        stmts.sort(key=lambda x: _pdate(x["period_label"]))
        for a, b in zip(stmts, stmts[1:]):
            ok = (
                a["closing_balance_cents"] is not None
                and b["opening_balance_cents"] is not None
                and a["closing_balance_cents"] == b["opening_balance_cents"]
            )
            checks.append({
                "account": acc,
                "from_period": a["period_label"],
                "to_period": b["period_label"],
                "continuous": ok,
            })
    return checks


def reconcile_statements_with_gmail(db_path: Path, owner_id: str) -> dict[str, int]:
    """Reconcile statement movements with Gmail notifications without double counting."""
    conn = sqlite3.connect(db_path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reconciliation_links(
                owner_id TEXT, statement_movement_id INTEGER, gmail_tx_id INTEGER,
                match_level TEXT, PRIMARY KEY(owner_id, statement_movement_id, gmail_tx_id)
            )
            """
        )
        conn.execute("DELETE FROM reconciliation_links WHERE owner_id=?", (owner_id,))
        stmt_mvs = conn.execute("SELECT * FROM statement_movements WHERE owner_id=?", (owner_id,)).fetchall()
        gmail_rows = conn.execute(
            "SELECT * FROM imported_transactions WHERE owner_id=? AND tx_type NOT IN ('NON_FINANCIAL_NOTICE','BANK_STATEMENT')",
            (owner_id,),
        ).fetchall()

        by_ref: dict[str, list[sqlite3.Row]] = {}
        for g in gmail_rows:
            nr = normalize_bank_ref(g["reference"])
            if nr:
                by_ref.setdefault(nr, []).append(g)

        verified_matches = 0
        probable_matches = 0
        ambiguous_matches = 0
        internal_transfers = 0
        matched_gmail_ids: set[int] = set()

        for mv in stmt_mvs:
            if mv["is_internal_transfer"]:
                internal_transfers += 1
            nr = normalize_bank_ref(mv["doc_ref"])
            ref_cands = [g for g in by_ref.get(nr, []) if g["id"] not in matched_gmail_ids and g["amount_cents"] == mv["amount_cents"]]
            if len(ref_cands) == 1:
                g = ref_cands[0]
                matched_gmail_ids.add(g["id"])
                conn.execute("INSERT OR IGNORE INTO reconciliation_links VALUES(?,?,?,'VERIFIED_REF_AMOUNT')", (owner_id, mv["id"], g["id"]))
                verified_matches += 1
                continue
            # Probable match: same entity + exact amount + date within +/- 1 day
            try:
                mv_d = dt.date.fromisoformat(mv["tx_date"])
            except ValueError:
                continue
            prob_cands = []
            for g in gmail_rows:
                if g["id"] in matched_gmail_ids or g["entity"] != mv["entity"] or g["amount_cents"] != mv["amount_cents"] or not g["tx_date"]:
                    continue
                try:
                    gd = dt.date.fromisoformat(g["tx_date"])
                except ValueError:
                    continue
                if abs((gd - mv_d).days) <= 1:
                    prob_cands.append(g)
            if len(prob_cands) == 1:
                g = prob_cands[0]
                matched_gmail_ids.add(g["id"])
                conn.execute("INSERT OR IGNORE INTO reconciliation_links VALUES(?,?,?,'PROBABLE_DATE_AMOUNT_ENTITY')", (owner_id, mv["id"], g["id"]))
                probable_matches += 1
            elif len(prob_cands) > 1:
                ambiguous_matches += 1

        conn.commit()
        return {
            "statement_movements_stored": len(stmt_mvs),
            "verified_ref_amount_matches": verified_matches,
            "probable_date_amount_entity_matches": probable_matches,
            "ambiguous_candidates_kept_pending": ambiguous_matches,
            "internal_transfers_detected": internal_transfers,
        }
    finally:
        conn.close()
