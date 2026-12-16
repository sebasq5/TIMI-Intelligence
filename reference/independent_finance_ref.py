"""Truly independent financial reference oracle (P0.2).

ZERO imports from `finance/`. Computes exact integer-cent sums and admissible
duplicate-pair enumerations directly from raw TransactionRecord / BudgetRecord tuples.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Mapping, Sequence

from contracts.types import (
    AgentStatus,
    AllowedIntent,
    BudgetRecord,
    ContractError,
    SUPPORTED_CURRENCY,
    SupportState,
    TransactionRecord,
    canonical_json_bytes,
    sha256_hex,
)


@dataclass(frozen=True, slots=True)
class RefFinanceOutcome:
    status: AgentStatus
    exact_amount_cents: int | None
    possible_amounts_cents: tuple[int, ...]
    currency: str
    duplicate_states: Mapping[str, str]
    budget_limit_cents: int | None
    budget_exceeded_states: tuple[bool, ...]
    expected_note: str


def compute_dataset_hash(
    transactions: Sequence[TransactionRecord],
    budgets: Sequence[BudgetRecord],
    owner_id: str,
) -> str:
    tx_rows = [
        [t.tx_id, t.owner_id, t.tx_date, t.tx_type, t.amount_cents, t.category, t.dup_group, t.currency]
        for t in sorted((t for t in transactions if t.owner_id == owner_id), key=lambda x: x.tx_id)
    ]
    b_rows = [
        [b.budget_id, b.owner_id, b.category, b.period_start, b.period_end, b.limit_cents, b.currency]
        for b in sorted((b for b in budgets if b.owner_id == owner_id), key=lambda x: x.budget_id)
    ]
    return sha256_hex(canonical_json_bytes({"transactions": tx_rows, "budgets": b_rows}))


def _validate_owner_records(
    owner_id: str,
    transactions: Sequence[TransactionRecord],
    budgets: Sequence[BudgetRecord],
) -> None:
    seen_tx: set[str] = set()
    for t in transactions:
        if t.tx_id in seen_tx:
            raise ContractError(f"Duplicate tx_id: {t.tx_id}")
        seen_tx.add(t.tx_id)
        if t.currency != SUPPORTED_CURRENCY:
            raise ContractError(f"Unsupported currency: {t.currency}")

    seen_b: set[str] = set()
    seen_b_key: set[tuple[str, str, str, str]] = set()
    for b in budgets:
        if b.budget_id in seen_b:
            raise ContractError(f"Duplicate budget_id: {b.budget_id}")
        seen_b.add(b.budget_id)
        key = (b.owner_id, b.category, b.period_start, b.period_end)
        if key in seen_b_key:
            raise ContractError(f"Duplicate budget for {key}")
        seen_b_key.add(key)


def _pair_key(a: TransactionRecord, b: TransactionRecord) -> str:
    # Canonical pair: higher tx_id is duplicate_of lower tx_id
    lo, hi = (a, b) if a.tx_id < b.tx_id else (b, a)
    return f"duplicate_of({hi.tx_id},{lo.tx_id})"


def _partition_pairs(
    txs: Sequence[TransactionRecord],
    support_states: Mapping[str, SupportState],
) -> tuple[list[int], list[int], bool, dict[str, str]]:
    """Direct enumeration setup for disjoint duplicate pairs."""
    groups: dict[str, list[TransactionRecord]] = {}
    definite_amounts: list[int] = []
    ambiguous_amounts: list[int] = []
    dup_states: dict[str, str] = {}

    for t in sorted(txs, key=lambda x: x.tx_id):
        if t.dup_group is None:
            definite_amounts.append(t.amount_cents)
        else:
            groups.setdefault(t.dup_group, []).append(t)

    for grp, members in sorted(groups.items()):
        if len(members) != 2:
            raise ContractError(f"Unsupported duplicate group size {len(members)} for {grp}; only disjoint pairs supported")
        m0, m1 = members[0], members[1]
        if (
            m0.owner_id != m1.owner_id
            or m0.tx_date != m1.tx_date
            or m0.tx_type != m1.tx_type
            or m0.category != m1.category
            or m0.currency != m1.currency
            or m0.amount_cents != m1.amount_cents
        ):
            raise ContractError(f"Incompatible duplicate pair in group {grp}")

        bk = _pair_key(m0, m1)
        st = support_states.get(bk, SupportState.NONE)
        dup_states[bk] = st.value
        if st == SupportState.BOTH:
            return [], [], True, dup_states
        definite_amounts.append(m0.amount_cents)
        if st == SupportState.NEGATIVE_ONLY:
            definite_amounts.append(m1.amount_cents)
        elif st == SupportState.NONE:
            ambiguous_amounts.append(m1.amount_cents)
        # POSITIVE_ONLY -> m1 excluded

    return definite_amounts, ambiguous_amounts, False, dup_states


def independent_evaluate_finance(
    intent: AllowedIntent,
    owner_id: str,
    transactions: Sequence[TransactionRecord],
    budgets: Sequence[BudgetRecord],
    support_states: Mapping[str, SupportState],
    period_start: str,
    period_end: str,
    category: str | None = None,
    tx_pair: tuple[str, str] | None = None,
) -> RefFinanceOutcome:
    _validate_owner_records(owner_id, transactions, budgets)
    in_scope = [
        t for t in transactions
        if t.owner_id == owner_id and period_start <= t.tx_date < period_end
    ]

    if intent == AllowedIntent.IS_DUPLICATE:
        if tx_pair is None:
            return RefFinanceOutcome(
                AgentStatus.CLARIFICATION_REQUIRED, None, (), SUPPORTED_CURRENCY, {}, None, (),
                "Se requiere especificar el par de transacciones.",
            )
        by_id = {t.tx_id: t for t in transactions if t.owner_id == owner_id}
        if tx_pair[0] not in by_id or tx_pair[1] not in by_id:
            return RefFinanceOutcome(
                AgentStatus.CLARIFICATION_REQUIRED, None, (), SUPPORTED_CURRENCY, {}, None, (),
                "Una o ambas transacciones no existen para este propietario.",
            )
        t0, t1 = by_id[tx_pair[0]], by_id[tx_pair[1]]
        if (
            t0.tx_date != t1.tx_date
            or t0.tx_type != t1.tx_type
            or t0.category != t1.category
            or t0.currency != t1.currency
            or t0.amount_cents != t1.amount_cents
        ):
            return RefFinanceOutcome(
                AgentStatus.CLARIFICATION_REQUIRED, None, (), SUPPORTED_CURRENCY, {}, None, (),
                "El par indicado no cumple los criterios de compatibilidad de duplicado.",
            )
        bk = _pair_key(t0, t1)
        st = support_states.get(bk, SupportState.NONE)
        if st == SupportState.BOTH:
            return RefFinanceOutcome(
                AgentStatus.MODEL_INCONSISTENT, None, (), SUPPORTED_CURRENCY, {bk: st.value}, None, (),
                f"Conflicto de soporte para {bk}: soporte positivo y negativo simultaneo.",
            )
        if st == SupportState.NONE:
            return RefFinanceOutcome(
                AgentStatus.AMBIGUOUS, None, (), SUPPORTED_CURRENCY, {bk: st.value}, None, (),
                f"Sin soporte concluyente para {bk} (estado NONE).",
            )
        return RefFinanceOutcome(
            AgentStatus.VERIFIED, None, (), SUPPORTED_CURRENCY, {bk: st.value}, None, (),
            f"Estado verificado para {bk}: {st.value}.",
        )

    if intent == AllowedIntent.TOTAL_EXPENSES:
        exps = [t for t in in_scope if t.tx_type == "EXPENSE" and (category is None or t.category == category)]
        def_a, amb_a, inc, dups = _partition_pairs(exps, support_states)
        if inc:
            return RefFinanceOutcome(
                AgentStatus.MODEL_INCONSISTENT, None, (), SUPPORTED_CURRENCY, dups, None, (),
                "Restricciones contradictorias sobre duplicados; no se emite importe.",
            )
        base = sum(def_a)
        poss = tuple(sorted({base + sum(amb_a[i] for i, b in enumerate(bits) if b) for bits in itertools.product((0, 1), repeat=len(amb_a))}))
        if len(poss) == 1:
            return RefFinanceOutcome(
                AgentStatus.VERIFIED, poss[0], poss, SUPPORTED_CURRENCY, dups, None, (),
                "Total exacto de gastos en centavos USD.",
            )
        return RefFinanceOutcome(
            AgentStatus.AMBIGUOUS, None, poss, SUPPORTED_CURRENCY, dups, None, (),
            "Existe ambiguedad por posible duplicado; se reporta el conjunto exacto de importes posibles.",
        )

    if intent == AllowedIntent.TOTAL_INCOME:
        incs = [t for t in in_scope if t.tx_type == "INCOME" and (category is None or t.category == category)]
        def_a, amb_a, inc, dups = _partition_pairs(incs, support_states)
        if inc:
            return RefFinanceOutcome(
                AgentStatus.MODEL_INCONSISTENT, None, (), SUPPORTED_CURRENCY, dups, None, (),
                "Restricciones contradictorias sobre duplicados en ingresos.",
            )
        base = sum(def_a)
        poss = tuple(sorted({base + sum(amb_a[i] for i, b in enumerate(bits) if b) for bits in itertools.product((0, 1), repeat=len(amb_a))}))
        return RefFinanceOutcome(
            AgentStatus.VERIFIED if len(poss) == 1 else AgentStatus.AMBIGUOUS,
            poss[0] if len(poss) == 1 else None,
            poss,
            SUPPORTED_CURRENCY,
            dups,
            None,
            (),
            "Total de ingresos en centavos USD (excluye transferencias internas).",
        )

    if intent == AllowedIntent.BALANCE_FLOW:
        inc_r = independent_evaluate_finance(
            AllowedIntent.TOTAL_INCOME, owner_id, transactions, budgets, support_states, period_start, period_end, category
        )
        exp_r = independent_evaluate_finance(
            AllowedIntent.TOTAL_EXPENSES, owner_id, transactions, budgets, support_states, period_start, period_end, category
        )
        merged = {**inc_r.duplicate_states, **exp_r.duplicate_states}
        if inc_r.status == AgentStatus.MODEL_INCONSISTENT or exp_r.status == AgentStatus.MODEL_INCONSISTENT:
            return RefFinanceOutcome(
                AgentStatus.MODEL_INCONSISTENT, None, (), SUPPORTED_CURRENCY, merged, None, (),
                "Flujo neto (no saldo bancario) inconsistente por contradiccion de duplicados.",
            )
        poss = tuple(sorted({i - e for i in inc_r.possible_amounts_cents for e in exp_r.possible_amounts_cents}))
        return RefFinanceOutcome(
            AgentStatus.VERIFIED if len(poss) == 1 else AgentStatus.AMBIGUOUS,
            poss[0] if len(poss) == 1 else None,
            poss,
            SUPPORTED_CURRENCY,
            merged,
            None,
            (),
            "Flujo neto del periodo (ingresos - gastos; NO es saldo bancario).",
        )

    if intent == AllowedIntent.BUDGET_STATUS:
        matches = [
            b for b in budgets
            if b.owner_id == owner_id
            and (category is None or b.category == category)
            and b.period_start == period_start
            and b.period_end == period_end
        ]
        if len(matches) != 1:
            return RefFinanceOutcome(
                AgentStatus.CLARIFICATION_REQUIRED, None, (), SUPPORTED_CURRENCY, {}, None, (),
                "No existe presupuesto unico registrado para esa categoria y periodo.",
            )
        b = matches[0]
        exp_r = independent_evaluate_finance(
            AllowedIntent.TOTAL_EXPENSES, owner_id, transactions, budgets, support_states, period_start, period_end, b.category
        )
        if exp_r.status == AgentStatus.MODEL_INCONSISTENT:
            return RefFinanceOutcome(
                AgentStatus.MODEL_INCONSISTENT, None, (), SUPPORTED_CURRENCY, exp_r.duplicate_states, b.limit_cents, (),
                "Presupuesto no evaluable por contradiccion en duplicados.",
            )
        exc = tuple(sorted({amt > b.limit_cents for amt in exp_r.possible_amounts_cents}))
        return RefFinanceOutcome(
            exp_r.status,
            exp_r.exact_amount_cents,
            exp_r.possible_amounts_cents,
            SUPPORTED_CURRENCY,
            exp_r.duplicate_states,
            b.limit_cents,
            exc,
            f"Estado de presupuesto ({b.category}): limite={b.limit_cents} centavos.",
        )

    raise ValueError(f"Unsupported financial intent: {intent}")
