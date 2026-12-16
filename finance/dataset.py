"""Reproducible 2-owner synthetic USD dataset for FINEX Research 08.3.1."""
from __future__ import annotations

from contracts.types import BudgetRecord, HornRule, Polarity, SignedAtom, TransactionRecord


def build_synthetic_dataset() -> tuple[tuple[TransactionRecord, ...], tuple[BudgetRecord, ...]]:
    transactions = (
        # Owner Ana: includes two $100.00 potentially duplicate expenses in alimentacion
        TransactionRecord(
            tx_id="tx_ana_dup_1",
            owner_id="owner_ana",
            tx_date="2026-12-03",
            tx_type="EXPENSE",
            amount_cents=10000,
            category="alimentacion",
            merchant="Supermercado Central",
            dup_group="dg_ana_1",
        ),
        TransactionRecord(
            tx_id="tx_ana_dup_2",
            owner_id="owner_ana",
            tx_date="2026-12-03",
            tx_type="EXPENSE",
            amount_cents=10000,
            category="alimentacion",
            merchant="Supermercado Central",
            dup_group="dg_ana_1",
        ),
        TransactionRecord(
            tx_id="tx_ana_exp_3",
            owner_id="owner_ana",
            tx_date="2026-12-05",
            tx_type="EXPENSE",
            amount_cents=5000,
            category="transporte",
            merchant="Metro Quito",
            dup_group=None,
        ),
        TransactionRecord(
            tx_id="tx_ana_inc_1",
            owner_id="owner_ana",
            tx_date="2026-12-01",
            tx_type="INCOME",
            amount_cents=150000,
            category="salario",
            merchant="Universidad Sintetica",
            dup_group=None,
        ),
        TransactionRecord(
            tx_id="tx_ana_trf_1",
            owner_id="owner_ana",
            tx_date="2026-12-02",
            tx_type="TRANSFER_INTERNAL",
            amount_cents=20000,
            category="ahorro",
            merchant="Cuenta Ahorros Interna",
            dup_group=None,
        ),
        # Owner Luis: completely isolated owner
        TransactionRecord(
            tx_id="tx_luis_exp_1",
            owner_id="owner_luis",
            tx_date="2026-12-04",
            tx_type="EXPENSE",
            amount_cents=7500,
            category="alimentacion",
            merchant="Mercado Norte",
            dup_group=None,
        ),
        TransactionRecord(
            tx_id="tx_luis_inc_1",
            owner_id="owner_luis",
            tx_date="2026-12-01",
            tx_type="INCOME",
            amount_cents=90000,
            category="salario",
            merchant="Taller Sintetico",
            dup_group=None,
        ),
    )

    budgets = (
        BudgetRecord(
            budget_id="b_ana_alim_202612",
            owner_id="owner_ana",
            category="alimentacion",
            period_start="2026-12-01",
            period_end="2027-01-01",
            limit_cents=18000,
        ),
        BudgetRecord(
            budget_id="b_luis_alim_202612",
            owner_id="owner_luis",
            category="alimentacion",
            period_start="2026-12-01",
            period_end="2027-01-01",
            limit_cents=12000,
        ),
    )
    return transactions, budgets


def default_horn_rules(rule_version: str = "v1") -> tuple[HornRule, ...]:
    """Positive Horn rules deriving duplicate_of from verified evidence."""
    return (
        HornRule(
            rule_id="r_dup_receipt_match",
            premises=(
                SignedAtom("same_receipt_hash", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS),
            ),
            head=SignedAtom("duplicate_of", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS),
            rule_version=rule_version,
        ),
        HornRule(
            rule_id="r_dup_user_confirmed",
            premises=(
                SignedAtom("user_confirmed_duplicate", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS),
            ),
            head=SignedAtom("duplicate_of", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS),
            rule_version=rule_version,
        ),
        HornRule(
            rule_id="r_not_dup_distinct_auth",
            premises=(
                SignedAtom("distinct_auth_code", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.POS),
            ),
            head=SignedAtom("duplicate_of", ("tx_ana_dup_2", "tx_ana_dup_1"), Polarity.NEG),
            rule_version=rule_version,
        ),
    )
