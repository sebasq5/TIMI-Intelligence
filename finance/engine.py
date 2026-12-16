"""Exact integer-cent financial calculation with strict disjoint-pair duplicate semantics (P0.1)."""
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
    validate_date_range,
)


@dataclass(frozen=True, slots=True)
class FinanceResult:
    intent: AllowedIntent
    status: AgentStatus
    exact_amount_cents: int | None
    possible_amounts_cents: tuple[int, ...]
    currency: str
    note: str
    duplicate_states: Mapping[str, str]
    budget_limit_cents: int | None = None
    budget_exceeded_states: tuple[bool, ...] = ()


def _in_period(tx_date: str, start: str, end: str) -> bool:
    return start <= tx_date < end


def _validate_records(
    transactions: Sequence[TransactionRecord],
    budgets: Sequence[BudgetRecord],
) -> None:
    seen_tx: set[str] = set()
    for t in transactions:
        if t.tx_id in seen_tx:
            raise ContractError(f"Duplicate tx_id: {t.tx_id}")
        seen_tx.add(t.tx_id)
    seen_b: set[str] = set()
    seen_b_scope: set[tuple[str, str, str, str]] = set()
    for b in budgets:
        if b.budget_id in seen_b:
            raise ContractError(f"Duplicate budget_id: {b.budget_id}")
        seen_b.add(b.budget_id)
        sc = (b.owner_id, b.category, b.period_start, b.period_end)
        if sc in seen_b_scope:
            raise ContractError(f"Duplicate budget for {sc}")
        seen_b_scope.add(sc)


def _canonical_pair_key(a: TransactionRecord, b: TransactionRecord) -> str:
    lo, hi = (a, b) if a.tx_id < b.tx_id else (b, a)
    return f"duplicate_of({hi.tx_id},{lo.tx_id})"


def _resolve_duplicate_candidates(
    txs: Sequence[TransactionRecord],
    support_states: Mapping[str, SupportState],
) -> tuple[list[TransactionRecord], list[tuple[TransactionRecord, str]], bool, dict[str, str]]:
    """Restrict duplicate groups strictly to compatible disjoint pairs (size == 2)."""
    by_group: dict[str, list[TransactionRecord]] = {}
    definite: list[TransactionRecord] = []
    ambiguous: list[tuple[TransactionRecord, str]] = []
    dup_states_out: dict[str, str] = {}

    for tx in sorted(txs, key=lambda t: t.tx_id):
        if tx.dup_group is None:
            definite.append(tx)
        else:
            by_group.setdefault(tx.dup_group, []).append(tx)

    for grp, members in sorted(by_group.items()):
        if len(members) != 2:
            raise ContractError(f"Duplicate group {grp} has size {len(members)}; only disjoint pairs (size 2) supported")
        anchor, other = members[0], members[1]
        if (
            anchor.owner_id != other.owner_id
            or anchor.tx_date != other.tx_date
            or anchor.tx_type != other.tx_type
            or anchor.category != other.category
            or anchor.currency != other.currency
            or anchor.amount_cents != other.amount_cents
        ):
            raise ContractError(f"Incompatible duplicate pair in group {grp}")

        bk = _canonical_pair_key(anchor, other)
        st = support_states.get(bk, SupportState.NONE)
        dup_states_out[bk] = st.value
        if st == SupportState.BOTH:
            return [], [], True, dup_states_out
        definite.append(anchor)
        if st == SupportState.POSITIVE_ONLY:
            continue
        if st == SupportState.NEGATIVE_ONLY:
            definite.append(other)
        else:
            ambiguous.append((other, bk))

    return definite, ambiguous, False, dup_states_out


def evaluate_financial_query(
    intent: AllowedIntent,
    owner_id: str,
    transactions: Sequence[TransactionRecord],
    budgets: Sequence[BudgetRecord],
    support_states: Mapping[str, SupportState],
    period_start: str = "2026-12-01",
    period_end: str = "2027-01-01",
    category: str | None = None,
    tx_pair: tuple[str, str] | None = None,
) -> FinanceResult:
    _validate_records(transactions, budgets)
    start, end = validate_date_range(period_start, period_end)
    owner_txs = [
        t for t in transactions
        if t.owner_id == owner_id and _in_period(t.tx_date, start, end)
    ]

    if intent == AllowedIntent.IS_DUPLICATE:
        if tx_pair is None:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.CLARIFICATION_REQUIRED,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="Se requiere especificar el par de transacciones.",
                duplicate_states={},
            )
        by_id = {t.tx_id: t for t in transactions if t.owner_id == owner_id}
        if tx_pair[0] not in by_id or tx_pair[1] not in by_id:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.CLARIFICATION_REQUIRED,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="Una o ambas transacciones no existen para este propietario.",
                duplicate_states={},
            )
        t0, t1 = by_id[tx_pair[0]], by_id[tx_pair[1]]
        if (
            t0.tx_date != t1.tx_date
            or t0.tx_type != t1.tx_type
            or t0.category != t1.category
            or t0.currency != t1.currency
            or t0.amount_cents != t1.amount_cents
        ):
            return FinanceResult(
                intent=intent,
                status=AgentStatus.CLARIFICATION_REQUIRED,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="El par indicado no cumple los criterios de compatibilidad de duplicado.",
                duplicate_states={},
            )
        bk = _canonical_pair_key(t0, t1)
        st = support_states.get(bk, SupportState.NONE)
        if st == SupportState.BOTH:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.MODEL_INCONSISTENT,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note=f"Conflicto de soporte para {bk}: soporte positivo y negativo simultaneo.",
                duplicate_states={bk: st.value},
            )
        if st == SupportState.NONE:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.AMBIGUOUS,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note=f"Sin soporte concluyente para {bk} (estado NONE).",
                duplicate_states={bk: st.value},
            )
        return FinanceResult(
            intent=intent,
            status=AgentStatus.VERIFIED,
            exact_amount_cents=None,
            possible_amounts_cents=(),
            currency=SUPPORTED_CURRENCY,
            note=f"Estado verificado para {bk}: {st.value}.",
            duplicate_states={bk: st.value},
        )

    if intent == AllowedIntent.TOTAL_EXPENSES:
        exp_txs = [
            t for t in owner_txs
            if t.tx_type == "EXPENSE" and (category is None or t.category == category)
        ]
        definite, ambiguous, inconsistent, dup_states = _resolve_duplicate_candidates(exp_txs, support_states)
        if inconsistent:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.MODEL_INCONSISTENT,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="Restricciones contradictorias sobre duplicados; no se emite importe.",
                duplicate_states=dup_states,
            )
        base_sum = sum(t.amount_cents for t in definite)
        possible = {
            base_sum + sum(ambiguous[i][0].amount_cents for i, bit in enumerate(mask) if bit == 1)
            for mask in itertools.product((0, 1), repeat=len(ambiguous))
        }
        ordered = tuple(sorted(possible))
        if len(ordered) == 1:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.VERIFIED,
                exact_amount_cents=ordered[0],
                possible_amounts_cents=ordered,
                currency=SUPPORTED_CURRENCY,
                note="Total exacto de gastos en centavos USD.",
                duplicate_states=dup_states,
            )
        return FinanceResult(
            intent=intent,
            status=AgentStatus.AMBIGUOUS,
            exact_amount_cents=None,
            possible_amounts_cents=ordered,
            currency=SUPPORTED_CURRENCY,
            note="Existe ambiguedad por posible duplicado; se reporta el conjunto exacto de importes posibles.",
            duplicate_states=dup_states,
        )

    if intent == AllowedIntent.TOTAL_INCOME:
        inc_txs = [
            t for t in owner_txs
            if t.tx_type == "INCOME" and (category is None or t.category == category)
        ]
        definite, ambiguous, inconsistent, dup_states = _resolve_duplicate_candidates(inc_txs, support_states)
        if inconsistent:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.MODEL_INCONSISTENT,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="Restricciones contradictorias sobre duplicados en ingresos.",
                duplicate_states=dup_states,
            )
        base_sum = sum(t.amount_cents for t in definite)
        possible = {
            base_sum + sum(ambiguous[i][0].amount_cents for i, bit in enumerate(mask) if bit == 1)
            for mask in itertools.product((0, 1), repeat=len(ambiguous))
        }
        ordered = tuple(sorted(possible))
        return FinanceResult(
            intent=intent,
            status=AgentStatus.VERIFIED if len(ordered) == 1 else AgentStatus.AMBIGUOUS,
            exact_amount_cents=ordered[0] if len(ordered) == 1 else None,
            possible_amounts_cents=ordered,
            currency=SUPPORTED_CURRENCY,
            note="Total de ingresos en centavos USD (excluye transferencias internas).",
            duplicate_states=dup_states,
        )

    if intent == AllowedIntent.BALANCE_FLOW:
        inc_res = evaluate_financial_query(
            AllowedIntent.TOTAL_INCOME, owner_id, transactions, budgets, support_states, start, end, category
        )
        exp_res = evaluate_financial_query(
            AllowedIntent.TOTAL_EXPENSES, owner_id, transactions, budgets, support_states, start, end, category
        )
        merged_dups = {**inc_res.duplicate_states, **exp_res.duplicate_states}
        if inc_res.status == AgentStatus.MODEL_INCONSISTENT or exp_res.status == AgentStatus.MODEL_INCONSISTENT:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.MODEL_INCONSISTENT,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="Flujo neto (no saldo bancario) inconsistente por contradiccion de duplicados.",
                duplicate_states=merged_dups,
            )
        ordered = tuple(sorted({i - e for i in inc_res.possible_amounts_cents for e in exp_res.possible_amounts_cents}))
        return FinanceResult(
            intent=intent,
            status=AgentStatus.VERIFIED if len(ordered) == 1 else AgentStatus.AMBIGUOUS,
            exact_amount_cents=ordered[0] if len(ordered) == 1 else None,
            possible_amounts_cents=ordered,
            currency=SUPPORTED_CURRENCY,
            note="Flujo neto del periodo (ingresos - gastos; NO es saldo bancario).",
            duplicate_states=merged_dups,
        )

    if intent == AllowedIntent.BUDGET_STATUS:
        matching_budgets = [
            b for b in budgets
            if b.owner_id == owner_id
            and (category is None or b.category == category)
            and b.period_start == start
            and b.period_end == end
        ]
        if len(matching_budgets) != 1:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.CLARIFICATION_REQUIRED,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="No existe presupuesto unico registrado para esa categoria y periodo.",
                duplicate_states={},
            )
        budget = matching_budgets[0]
        exp_res = evaluate_financial_query(
            AllowedIntent.TOTAL_EXPENSES, owner_id, transactions, budgets, support_states, start, end, budget.category
        )
        if exp_res.status == AgentStatus.MODEL_INCONSISTENT:
            return FinanceResult(
                intent=intent,
                status=AgentStatus.MODEL_INCONSISTENT,
                exact_amount_cents=None,
                possible_amounts_cents=(),
                currency=SUPPORTED_CURRENCY,
                note="Presupuesto no evaluable por contradiccion en duplicados.",
                duplicate_states=exp_res.duplicate_states,
                budget_limit_cents=budget.limit_cents,
            )
        exceeded = tuple(sorted({amt > budget.limit_cents for amt in exp_res.possible_amounts_cents}))
        return FinanceResult(
            intent=intent,
            status=exp_res.status,
            exact_amount_cents=exp_res.exact_amount_cents,
            possible_amounts_cents=exp_res.possible_amounts_cents,
            currency=SUPPORTED_CURRENCY,
            note=f"Estado de presupuesto ({budget.category}): limite={budget.limit_cents} centavos.",
            duplicate_states=exp_res.duplicate_states,
            budget_limit_cents=budget.limit_cents,
            budget_exceeded_states=exceeded,
        )

    raise ValueError(f"Unsupported financial intent: {intent}")
