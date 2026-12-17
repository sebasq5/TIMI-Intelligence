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


def _parse_amount_cents(amt_str: str) -> int | None:
    """Parse amount string to cents, handling optional - prefix."""
    if not amt_str:
        return None
    negative = amt_str.startswith("-")
    if negative:
        amt_str = amt_str[1:]
    cents = _parse_cents_token(amt_str)
    if cents is None:
        return None
    return -cents if negative else cents


def _extract_movements(text: str, entity: str, default_year: int = 2026, opening_balance: int | None = None) -> list[StatementMovement]:
    """Extract movements from PDF text.
    
    Supports two formats:
    1. Synthetic/standard format (4 cols): DATE  DOC_REF  DESCRIPTION  SIGNED_AMOUNT  RUNNING_BALANCE
       - Amount is separate column with - for debits (e.g., "-25.00   175.00")
    2. Banco Pichincha real format (3 cols): DATE  DOC_REF  DESCRIPTION_WITH_EMBEDDED_AMOUNT  RUNNING_BALANCE
       - Amount embedded at end of description (e.g., "CONSUMO TD INT ... 8.76   405")
       - Last column is always running balance
       - Use running balance delta to determine debit/credit (most reliable)
    """
    movements: list[StatementMovement] = []
    date_prefix = re.compile(r"^(?:(\d{2})/(\d{2})/(20\d{2})|(\d{2})-([a-z]{3})\.?)\b", re.I)
    money_tok = re.compile(rf"^[+-]?\s*(?:USD\$?|US\$|\$)?\s*[+-]?\s*{_AMOUNT_TOKEN}$", re.I)
    # Pattern to extract amount at end of description (Ecuadorian or standard format)
    desc_amount_re = re.compile(rf"\s+({_AMOUNT_TOKEN})\s*$")
    idx = 0
    prev_balance: int | None = opening_balance
    separate_columns = bool(re.search(r"D[eé]bito\s+Cr[eé]dito\s+Saldo", text, re.I))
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
        if len(cols) < 2:
            continue
        
        # Reports with explicit debit and credit columns must not be parsed
        # as a single amount plus balance.
        if separate_columns and len(cols) >= 5:
            debit, credit, balance = (_parse_amount_cents(v) for v in cols[-3:])
            if debit is not None and credit is not None and balance is not None:
                ref = cols[0]
                description = " ".join(cols[1:-3])
                if re.fullmatch(r"[A-Za-z0-9-]{4,20}", ref) and ((debit < 0 and credit == 0) or (debit == 0 and credit > 0)):
                    signed = debit if debit < 0 else credit
                    idx += 1
                    movements.append(StatementMovement(idx, tx_date, ref, description[:120], abs(signed), signed, balance,
                        any(k in description.lower() for k in ("entre cuentas", "recarga de saldo", "cuenta propia", "transferencia entre cuentas"))))
                    prev_balance = balance
                    continue

        # Check if last column is running balance
        bal = None
        last_col = cols[-1]
        mm_bal = money_tok.match(last_col)
        if mm_bal:
            bal = _parse_cents_token(mm_bal.group(1))
            cols.pop()  # Remove balance from cols
        
        # Now determine format based on remaining columns
        doc_ref = ""
        desc = ""
        amt_cents = 0
        amt_str = ""
        is_debit = False
        
        # Format 1: [doc_ref, description, signed_amount] - synthetic/standard format
        # Check if the last remaining column is a signed amount (e.g., "-25.00")
        if len(cols) >= 3:
            possible_amt_col = cols[-1]
            mm_amt = money_tok.match(possible_amt_col)
            if mm_amt:
                # Extract signed amount using helper that handles negative prefix
                amt_cents = _parse_amount_cents(possible_amt_col)
                if amt_cents is not None:
                    amt_str = possible_amt_col
                    is_debit = amt_cents < 0  # Negative means debit
                    cols.pop()  # Remove amount column
                    # Remaining: [doc_ref, description]
                    for c in cols:
                        if not doc_ref and re.fullmatch(r"[A-Za-z0-9-]{4,20}", c):
                            doc_ref = c
                        else:
                            desc = c
        
        if amt_cents == 0:
            # Format 2: [doc_ref, description_with_embedded_amount] - Banco Pichincha real
            full_desc = " ".join(cols)
            # First, find doc_ref (alphanumeric code 4-20 chars)
            for c in cols:
                if not doc_ref and re.fullmatch(r"[A-Za-z0-9-]{4,20}", c):
                    doc_ref = c
            
            # Extract amount from end of full description
            m = desc_amount_re.search(full_desc)
            if m:
                amt_cents_raw = _parse_cents_token(m.group(1))
                if amt_cents_raw is not None:
                    amt_cents = amt_cents_raw
                    amt_str = m.group(1)
                    # Remove amount from description
                    desc_text = full_desc[:m.start()].strip()
                    if doc_ref and desc_text.startswith(doc_ref):
                        desc_text = desc_text[len(doc_ref):].strip()
                    desc = desc_text
            
            # Determine debit/credit using running balance (most reliable)
            if bal is not None and prev_balance is not None:
                # Use balance change: if balance decreased, it's a debit
                is_debit = bal < prev_balance
            elif amt_cents is not None and amt_cents < 0:
                is_debit = True
            else:
                # Fall back to keyword matching
                desc_low = desc.lower()
                is_debit = any(
                    k in desc_low
                    for k in (
                        "debito", "débito", "retiro", "pago", "compra", "comision", "comisión",
                        "consumo", "impuesto", "retencion", "retención", "isd", "ivasd",
                        "transferencia interbancaria enviada", "transferencia enviada"
                    )
                )
        
        if not doc_ref or amt_cents == 0:
            continue
        
        desc = desc or "Movimiento bancario"
        signed = -abs(amt_cents) if is_debit else abs(amt_cents)
        is_internal = any(k in desc.lower() for k in ("entre cuentas", "recarga de saldo", "cuenta propia", "transferencia entre cuentas"))
        idx += 1
        movements.append(
            StatementMovement(
                row_index=idx,
                tx_date=tx_date,
                doc_ref=doc_ref,
                description=desc[:120],
                amount_cents=abs(amt_cents),  # Store as positive cents
                signed_cents=signed,  # Already signed (+/-)
                running_balance_cents=bal,
                is_internal_transfer=is_internal,
            )
        )
        # Update prev_balance for next iteration if we have a balance
        if bal is not None:
            prev_balance = bal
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

    movements = _extract_movements(text, entity, default_year=year, opening_balance=opening)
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
        is_new = conn.execute("SELECT 1 FROM bank_statements WHERE owner_id=? AND gmail_msg_id=?", (s.owner_id,s.gmail_msg_id)).fetchone() is None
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
        new_annotations = []
        for mv in s.movements:
            cursor = conn.execute(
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
            if is_new and s.equation_verified and not mv.is_internal_transfer and mv.signed_cents:
                new_annotations.append({'id':'pdf:'+str(cursor.lastrowid), 'tx_type':'INCOME' if mv.signed_cents>0 else 'EXPENSE',
                                        'amount_cents':mv.amount_cents, 'merchant':mv.description, 'category':'Sin clasificar'})
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if is_new and {'timi_classification_preferences','timi_classifications'} <= tables and conn.execute("SELECT 1 FROM timi_classification_preferences WHERE owner_id=? AND personal_rules_enabled=1", (s.owner_id,)).fetchone():
            from finance.classifications import apply_rows
            apply_rows(conn,s.owner_id,new_annotations)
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
