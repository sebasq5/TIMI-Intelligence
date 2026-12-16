"""FINEX Intelligence v1.0.1 — Unified Personal Financial Intelligence Engine.

- Excludes unverified PDF statements (equation_verified != 1) from confirmed facts.
- Never silently drops legitimate movements due to PROBABLE reconciliation links.
- Computes all counts/sources dynamically from SQLite (zero hardcoded stats).
- Respects requested period_start / period_end on every query.
- Reuses knowledge.horn_closure.compute_horn_closure for symbolic inference.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from contracts.types import HornRule, Polarity, SignedAtom
from knowledge.horn_closure import compute_horn_closure

DEFAULT_PERIOD_START = "2026-09-16"
DEFAULT_PERIOD_END = "2026-12-16"


def _fmt(cents: int | None) -> str:
    if cents is None:
        return "N/D"
    return f"${cents / 100:,.2f} USD"


def _atom(pred: str, arg: str = "owner", pol: Polarity = Polarity.POS) -> SignedAtom:
    return SignedAtom(predicate=pred, args=(arg,), polarity=pol)


class PersonalFinancialIntelligence:
    """Unified, SQLite-backed, Horn-verified personal financial query engine."""

    def __init__(self, db_path: str | Path, period_start: str = DEFAULT_PERIOD_START, period_end: str = DEFAULT_PERIOD_END) -> None:
        self.db_path = Path(db_path)
        self.period_start = period_start
        self.period_end = period_end

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def snapshot(self, owner_id: str, period_start: str | None = None, period_end: str | None = None) -> dict[str, Any]:
        p_start = period_start or self.period_start
        p_end = period_end or self.period_end
        conn = self._connect()
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            stmts = (
                [dict(r) for r in conn.execute("SELECT * FROM bank_statements WHERE owner_id=?", (owner_id,)).fetchall()]
                if "bank_statements" in tables else []
            )
            # ONLY include documentary movements belonging to mathematically VERIFIED statements!
            stmt_mvs = (
                [
                    dict(r) for r in conn.execute(
                        """
                        SELECT sm.* FROM statement_movements sm
                        JOIN bank_statements bs
                          ON bs.owner_id = sm.owner_id AND bs.gmail_msg_id = sm.statement_msg_id
                        WHERE sm.owner_id = ? AND bs.equation_verified = 1
                          AND sm.tx_date BETWEEN ? AND ?
                        """,
                        (owner_id, p_start, p_end),
                    ).fetchall()
                ]
                if {"statement_movements", "bank_statements"}.issubset(tables) else []
            )
            gmail_rows = (
                [dict(r) for r in conn.execute("SELECT * FROM imported_transactions WHERE owner_id=?", (owner_id,)).fetchall()]
                if "imported_transactions" in tables else []
            )
            links = (
                [dict(r) for r in conn.execute("SELECT * FROM reconciliation_links WHERE owner_id=?", (owner_id,)).fetchall()]
                if "reconciliation_links" in tables else []
            )
        finally:
            conn.close()

        verified_links = {int(l["gmail_tx_id"]) for l in links if l.get("match_level") == "VERIFIED_REF_AMOUNT"}
        probable_links = {int(l["gmail_tx_id"]) for l in links if l.get("match_level") != "VERIFIED_REF_AMOUNT"}

        verified_stmts = [s for s in stmts if s.get("equation_verified") == 1]
        unverified_stmts = [s for s in stmts if s.get("equation_verified") != 1]

        doc_debits = [m for m in stmt_mvs if m["signed_cents"] < 0 and not m["is_internal_transfer"]]
        doc_credits = [m for m in stmt_mvs if m["signed_cents"] > 0 and not m["is_internal_transfer"]]
        doc_internal = [m for m in stmt_mvs if m["is_internal_transfer"]]

        # Confirmed Gmail rows in period: exclude ONLY VERIFIED_REF_AMOUNT duplicates; keep probable in interval!
        gmail_confirmed_period = [
            g for g in gmail_rows
            if g["verification_status"] == "CONFIRMED"
            and isinstance(g["amount_cents"], int)
            and (not g["tx_date"] or p_start <= g["tx_date"] <= p_end)
        ]
        gmail_confirmed_non_dup = [g for g in gmail_confirmed_period if g["id"] not in verified_links and g["id"] not in probable_links]
        gmail_confirmed_probable = [g for g in gmail_confirmed_period if g["id"] in probable_links]

        gmail_pending = [g for g in gmail_rows if g["verification_status"] == "PENDING_REVIEW"]
        gmail_incomplete = [g for g in gmail_rows if g["verification_status"] == "INCOMPLETE"]
        gmail_duplicates = [g for g in gmail_rows if g["verification_status"] == "DUPLICATE_CANDIDATE"]

        total_expense_cents = sum(abs(m["signed_cents"]) for m in doc_debits) + sum(
            g["amount_cents"] for g in gmail_confirmed_non_dup if g["tx_type"] == "EXPENSE"
        )
        total_income_cents = sum(m["signed_cents"] for m in doc_credits) + sum(
            g["amount_cents"] for g in gmail_confirmed_non_dup if g["tx_type"] == "INCOME"
        )
        internal_transfer_cents = sum(m["amount_cents"] for m in doc_internal)

        # Provisional upper bound includes unlinked PENDING_REVIEW + probable-linked confirmed Gmail
        pending_period = [
            g for g in gmail_pending
            if g["id"] not in verified_links and isinstance(g["amount_cents"], int)
            and (not g["tx_date"] or p_start <= g["tx_date"] <= p_end)
        ]
        extra_exp = sum(g["amount_cents"] for g in pending_period + gmail_confirmed_probable if g["tx_type"] == "EXPENSE")
        extra_inc = sum(g["amount_cents"] for g in pending_period + gmail_confirmed_probable if g["tx_type"] == "INCOME")

        by_month: dict[str, dict[str, int]] = defaultdict(lambda: {"income_cents": 0, "expense_cents": 0, "count": 0})
        for m in doc_debits:
            ym = m["tx_date"][:7]
            by_month[ym]["expense_cents"] += abs(m["signed_cents"])
            by_month[ym]["count"] += 1
        for m in doc_credits:
            ym = m["tx_date"][:7]
            by_month[ym]["income_cents"] += m["signed_cents"]
            by_month[ym]["count"] += 1

        exp_by_desc: Counter[str] = Counter()
        desc_occurrences: Counter[str] = Counter()
        for m in doc_debits:
            key = m["description"].upper()[:45]
            exp_by_desc[key] += abs(m["signed_cents"])
            desc_occurrences[key] += 1

        recurring = [
            {"description": k, "count": c, "total_cents": exp_by_desc[k]}
            for k, c in desc_occurrences.most_common(10)
            if c >= 2
        ]

        debit_vals = [abs(m["signed_cents"]) for m in doc_debits]
        mean_debit = (sum(debit_vals) / len(debit_vals)) if debit_vals else 0
        unusual = [
            {"date": m["tx_date"], "description": m["description"], "amount_cents": abs(m["signed_cents"])}
            for m in doc_debits
            if mean_debit > 0 and abs(m["signed_cents"]) >= 2.5 * mean_debit
        ][:10]

        sorted_months = sorted(by_month.items())
        expenses_increasing = (
            len(sorted_months) >= 2
            and sorted_months[-1][1]["expense_cents"] > sorted_months[0][1]["expense_cents"]
        )

        def _pdate(lbl: str | None) -> str:
            if not lbl:
                return ""
            m = re.match(r"(\d{2})[/-](\d{2})[/-](20\d{2})", lbl)
            return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else lbl

        latest_balances: dict[str, dict[str, Any]] = {}
        for s in sorted(verified_stmts, key=lambda x: _pdate(x.get("period_label"))):
            latest_balances[s["masked_account"]] = {
                "entity": s["entity"],
                "account": s["masked_account"],
                "cutoff_date": s["period_label"],
                "closing_balance_cents": s["closing_balance_cents"],
                "equation_verified": True,
            }

        # Symbolic Horn closure inference (knowledge.horn_closure.compute_horn_closure)
        base_atoms = []
        if verified_stmts:
            base_atoms.append(_atom("has_verified_statements"))
        if gmail_pending:
            base_atoms.append(_atom("has_pending_review"))
        if gmail_incomplete:
            base_atoms.append(_atom("has_incomplete_records"))
        if expenses_increasing:
            base_atoms.append(_atom("expenses_increasing"))
        if recurring:
            base_atoms.append(_atom("has_recurring_expenses"))
        if internal_transfer_cents > 0:
            base_atoms.append(_atom("has_internal_transfers"))
        if total_income_cents > total_expense_cents:
            base_atoms.append(_atom("positive_net_flow"))

        rules = [
            HornRule("R1", (_atom("has_verified_statements"),), _atom("historical_balance_available")),
            HornRule("R2", (_atom("has_pending_review"),), _atom("provisional_uncertainty_present")),
            HornRule("R3", (_atom("has_incomplete_records"),), _atom("provisional_uncertainty_present")),
            HornRule("R4", (_atom("expenses_increasing"), _atom("has_recurring_expenses")), _atom("recommend_review_recurring")),
            HornRule("R5", (_atom("has_verified_statements"), _atom("positive_net_flow")), _atom("savings_capacity_observed")),
        ]
        closure = compute_horn_closure(base_atoms, rules)
        inferred_flags = sorted(a.predicate for a in closure.derived if a.polarity == Polarity.POS)

        return {
            "period": {"start": p_start, "end": p_end},
            "sources": [
                f"bank_statements ({len(verified_stmts)} verificados, {len(unverified_stmts)} excluidos por no verificados)",
                f"statement_movements ({len(stmt_mvs)} filas verificadas en período)",
                f"imported_transactions ({len(gmail_rows)} registros Gmail)",
                f"reconciliation_links ({len(verified_links)} verificados, {len(probable_links)} probables)",
            ],
            "facts": {
                "verified_statements_count": len(verified_stmts),
                "unverified_statements_excluded": len(unverified_stmts),
                "documentary_movements_in_period": len(stmt_mvs),
                "total_income_cents": total_income_cents,
                "total_expense_cents": total_expense_cents,
                "net_flow_cents": total_income_cents - total_expense_cents,
                "internal_transfer_cents": internal_transfer_cents,
                "latest_verified_historical_balances": list(latest_balances.values()),
                "by_month": dict(sorted_months),
                "top_expense_categories": [{"description": k, "amount_cents": v} for k, v in exp_by_desc.most_common(5)],
                "recurring_expenses": recurring[:5],
                "unusual_expenses_count": len(unusual),
            },
            "provisional_and_uncertainty": {
                "pending_review_count": len(gmail_pending),
                "incomplete_count": len(gmail_incomplete),
                "duplicate_candidates_count": len(gmail_duplicates),
                "verified_reconciliation_links": len(verified_links),
                "probable_reconciliation_links": len(probable_links),
                "expense_interval_cents": [total_expense_cents, total_expense_cents + extra_exp],
                "income_interval_cents": [total_income_cents, total_income_cents + extra_inc],
            },
            "symbolic_inference": {
                "engine": "knowledge.horn_closure.compute_horn_closure",
                "rounds": closure.rounds,
                "derived_flags": inferred_flags,
            },
        }
