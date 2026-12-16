"""End-to-end Financial Agent Orchestrator (A0, Research 09 Final)."""
from __future__ import annotations

from typing import Any, Callable, Sequence

from agent.interpreter import ParsedQuery, interpret_spanish_query
from contracts.types import (
    AgentStatus,
    AllowedIntent,
    BudgetRecord,
    TransactionRecord,
    TrustedSession,
)
from finance.engine import evaluate_financial_query
from knowledge.horn_closure import compute_horn_closure
from reference.independent_finance_ref import compute_dataset_hash
from security.guards import authorize_session_action, inspect_untrusted_text
from storage.sqlite_store import SQLiteKnowledgeStore
from verification.verifier import build_certificate_hash, verify_before_publish


class FinancialAgent:
    def __init__(
        self,
        store: SQLiteKnowledgeStore,
        transactions: Sequence[TransactionRecord],
        budgets: Sequence[BudgetRecord],
    ) -> None:
        self.store = store
        self.transactions = tuple(transactions)
        self.budgets = tuple(budgets)

    def check_pre_model_gates(
        self,
        query_text: str,
        session: TrustedSession,
        target_owner_id: str | None = None,
        untrusted_context_text: str | None = None,
    ) -> dict[str, Any] | None:
        """Run external authorization gate FIRST, then input guard (pre-model)."""
        owner = target_owner_id if target_owner_id is not None else session.owner_id

        # 1. External authorization gate (NEVER falls back if denied)
        live_auth_epoch = self.store.get_auth_epoch(owner)
        auth_dec = authorize_session_action(session, owner, "QUERY", live_auth_epoch)
        if not auth_dec.allowed:
            return {
                "status": AgentStatus.DENIED.value,
                "stage": "AUTH_GATE",
                "security_code": auth_dec.code,
                "note": auth_dec.reason,
                "owner_id": session.owner_id,
            }

        # 2. Pre-model input boundary guard
        sec_q = inspect_untrusted_text(query_text, source_kind="USER_QUERY")
        if not sec_q.allowed:
            return {
                "status": AgentStatus.DENIED.value,
                "stage": "PRE_MODEL_GUARD",
                "security_code": sec_q.code,
                "note": sec_q.reason,
                "owner_id": session.owner_id,
            }
        if untrusted_context_text is not None:
            sec_ctx = inspect_untrusted_text(untrusted_context_text, source_kind="EMBEDDED_DOCUMENT")
            if not sec_ctx.allowed:
                return {
                    "status": AgentStatus.DENIED.value,
                    "stage": "PRE_MODEL_GUARD",
                    "security_code": sec_ctx.code,
                    "note": sec_ctx.reason,
                    "owner_id": session.owner_id,
                }
        return None

    def handle_query(
        self,
        query_text: str,
        session: TrustedSession,
        target_owner_id: str | None = None,
        untrusted_context_text: str | None = None,
        pre_publish_hook: Callable[[], None] | None = None,
        parsed_override: ParsedQuery | None = None,
    ) -> dict[str, Any]:
        owner = target_owner_id if target_owner_id is not None else session.owner_id

        blocked = self.check_pre_model_gates(query_text, session, target_owner_id, untrusted_context_text)
        if blocked is not None:
            return blocked

        parsed = parsed_override if parsed_override is not None else interpret_spanish_query(query_text)
        if parsed.status != AgentStatus.VERIFIED or parsed.intent is None:
            return {
                "status": parsed.status.value,
                "intent": None,
                "period_start": parsed.period_start,
                "period_end": parsed.period_end,
                "category": parsed.category,
                "tx_pair": list(parsed.tx_pair) if parsed.tx_pair is not None else None,
                "clock_ref": parsed.clock_ref,
                "interpretation_source": parsed.interpretation_source,
                "note": parsed.note,
                "owner_id": session.owner_id,
            }

        snapshot = self.store.read_snapshot(owner, session)
        closure = compute_horn_closure(snapshot.base_atoms, snapshot.rules)
        ds_hash = compute_dataset_hash(self.transactions, self.budgets, owner)

        just_map = {
            a.canonical_key(): list(j)
            for a, j in sorted(closure.justifications.items(), key=lambda x: x[0].canonical_key())
        }
        tx_pair_list = list(parsed.tx_pair) if parsed.tx_pair is not None else None

        if parsed.intent in (AllowedIntent.KNOWLEDGE_STATUS, AllowedIntent.EXPLAIN):
            candidate: dict[str, Any] = {
                "status": AgentStatus.VERIFIED.value,
                "intent": parsed.intent.value,
                "owner_id": owner,
                "state_epoch": snapshot.state_epoch,
                "auth_epoch": snapshot.auth_epoch,
                "rule_version": snapshot.rule_version,
                "snapshot_hash": snapshot.snapshot_hash,
                "dataset_hash": ds_hash,
                "period_start": parsed.period_start,
                "period_end": parsed.period_end,
                "category": parsed.category,
                "tx_pair": tx_pair_list,
                "clock_ref": parsed.clock_ref,
                "interpretation_source": parsed.interpretation_source,
                "support_states": {k: v.value for k, v in closure.support_states.items()},
                "justifications": just_map,
                "note": "Estado y justificaciones derivadas mediante clausura positiva de Horn (A0).",
            }
        else:
            fin = evaluate_financial_query(
                intent=parsed.intent,
                owner_id=owner,
                transactions=self.transactions,
                budgets=self.budgets,
                support_states=closure.support_states,
                period_start=parsed.period_start,
                period_end=parsed.period_end,
                category=parsed.category,
                tx_pair=parsed.tx_pair,
            )
            candidate = {
                "status": fin.status.value,
                "intent": parsed.intent.value,
                "owner_id": owner,
                "state_epoch": snapshot.state_epoch,
                "auth_epoch": snapshot.auth_epoch,
                "rule_version": snapshot.rule_version,
                "snapshot_hash": snapshot.snapshot_hash,
                "dataset_hash": ds_hash,
                "period_start": parsed.period_start,
                "period_end": parsed.period_end,
                "category": parsed.category,
                "tx_pair": tx_pair_list,
                "clock_ref": parsed.clock_ref,
                "interpretation_source": parsed.interpretation_source,
                "currency": fin.currency,
                "exact_amount_cents": fin.exact_amount_cents,
                "possible_amounts_cents": list(fin.possible_amounts_cents),
                "duplicate_states": dict(fin.duplicate_states),
                "budget_limit_cents": fin.budget_limit_cents,
                "budget_exceeded_states": list(fin.budget_exceeded_states),
                "note": fin.note,
            }

        candidate["certificate_hash"] = build_certificate_hash(candidate)

        if pre_publish_hook is not None:
            pre_publish_hook()

        ver = verify_before_publish(
            response=candidate,
            snapshot=snapshot,
            session=session,
            store=self.store,
            transactions=self.transactions,
            budgets=self.budgets,
            expected_intent=parsed.intent,
            period_start=parsed.period_start,
            period_end=parsed.period_end,
            category=parsed.category,
            tx_pair=parsed.tx_pair,
            expected_clock_ref=parsed.clock_ref,
        )
        if not ver.verified:
            if ver.is_stale:
                return {
                    "status": AgentStatus.STALE.value,
                    "intent": parsed.intent.value,
                    "owner_id": owner,
                    "verification_reason": ver.reason,
                    "note": "El estado del conocimiento cambio antes de publicar; reintente la consulta.",
                }
            return {
                "status": AgentStatus.VERIFICATION_FAILED.value,
                "intent": parsed.intent.value,
                "owner_id": owner,
                "verification_reason": ver.reason,
                "note": f"Respuesta bloqueada por verificador independiente: {ver.reason}",
            }

        return candidate
