"""Independent verification with exact-key schema, strict metadata types & independent justifications (P1).

ZERO imports from `finance.*`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from contracts.types import (
    AgentStatus,
    AllowedIntent,
    BudgetRecord,
    DEMO_CLOCK_DATE,
    DEMO_CLOCK_TZ,
    SUPPORTED_CURRENCY,
    TransactionRecord,
    TrustedSession,
    canonical_json_bytes,
    sha256_hex,
)
from reference.independent_finance_ref import compute_dataset_hash, independent_evaluate_finance
from reference.independent_ref import independent_horn_justifications, independent_support_states
from storage.sqlite_store import KnowledgeSnapshot, SQLiteKnowledgeStore

EXPECTED_CLOCK_REF = f"{DEMO_CLOCK_DATE} {DEMO_CLOCK_TZ} (demo)"

_EXACT_FINANCE_KEYS = frozenset({
    "status",
    "intent",
    "owner_id",
    "state_epoch",
    "auth_epoch",
    "rule_version",
    "snapshot_hash",
    "dataset_hash",
    "period_start",
    "period_end",
    "category",
    "tx_pair",
    "clock_ref",
    "interpretation_source",
    "currency",
    "exact_amount_cents",
    "possible_amounts_cents",
    "duplicate_states",
    "budget_limit_cents",
    "budget_exceeded_states",
    "note",
    "certificate_hash",
})

_EXACT_KNOWLEDGE_KEYS = frozenset({
    "status",
    "intent",
    "owner_id",
    "state_epoch",
    "auth_epoch",
    "rule_version",
    "snapshot_hash",
    "dataset_hash",
    "period_start",
    "period_end",
    "category",
    "tx_pair",
    "clock_ref",
    "interpretation_source",
    "support_states",
    "justifications",
    "note",
    "certificate_hash",
})


@dataclass(frozen=True, slots=True)
class VerificationReport:
    verified: bool
    reason: str
    is_stale: bool = False
    recomputed_certificate_hash: str | None = None


def build_certificate_hash(response_payload: Mapping[str, Any]) -> str:
    body = {k: v for k, v in response_payload.items() if k != "certificate_hash"}
    return sha256_hex(canonical_json_bytes(body))


def _strict_int_or_none(v: Any) -> bool:
    return v is None or type(v) is int


def _strict_int_list(v: Any) -> bool:
    return type(v) is list and all(type(x) is int for x in v)


def _strict_bool_list(v: Any) -> bool:
    return type(v) is list and all(type(x) is bool for x in v)


def verify_before_publish(
    response: Mapping[str, Any],
    snapshot: KnowledgeSnapshot,
    session: TrustedSession,
    store: SQLiteKnowledgeStore,
    transactions: Sequence[TransactionRecord],
    budgets: Sequence[BudgetRecord],
    expected_intent: AllowedIntent,
    period_start: str,
    period_end: str,
    category: str | None = None,
    tx_pair: tuple[str, str] | None = None,
    expected_clock_ref: str = EXPECTED_CLOCK_REF,
) -> VerificationReport:
    # 1. Exact key set check (rejects BOTH extra AND missing keys!)
    is_knowledge = expected_intent in (AllowedIntent.KNOWLEDGE_STATUS, AllowedIntent.EXPLAIN)
    expected_keys = _EXACT_KNOWLEDGE_KEYS if is_knowledge else _EXACT_FINANCE_KEYS
    actual_keys = set(response.keys())
    if actual_keys != expected_keys:
        missing = sorted(expected_keys - actual_keys)
        extra = sorted(actual_keys - expected_keys)
        return VerificationReport(False, f"SCHEMA_KEY_MISMATCH: missing={missing} extra={extra}")

    # 2. Strict metadata type checks (rejects auth_epoch=True, state_epoch=1.0, invented clock_ref)
    if type(response["state_epoch"]) is not int:
        return VerificationReport(False, "STATE_EPOCH_TYPE_INVALID")
    if type(response["auth_epoch"]) is not int:
        return VerificationReport(False, "AUTH_EPOCH_TYPE_INVALID")
    if response["clock_ref"] != expected_clock_ref:
        return VerificationReport(False, "CLOCK_REF_MISMATCH")
    if response["interpretation_source"] not in ("LLM", "DETERMINISTIC"):
        return VerificationReport(False, "INTERPRETATION_SOURCE_INVALID")

    # 3. Pre-publish freshness & authorization barrier
    if response["owner_id"] != session.owner_id or snapshot.owner_id != session.owner_id:
        return VerificationReport(False, "OWNER_MISMATCH")

    live_state_epoch, live_auth_epoch = store.get_live_epochs(session.owner_id)
    if session.auth_epoch != live_auth_epoch or response["auth_epoch"] != live_auth_epoch:
        return VerificationReport(False, "AUTH_EPOCH_REVOKED_BEFORE_PUBLISH")
    if live_state_epoch != snapshot.state_epoch or response["state_epoch"] != live_state_epoch:
        return VerificationReport(False, "STATE_EPOCH_STALE", is_stale=True)
    if response["rule_version"] != snapshot.rule_version:
        return VerificationReport(False, "RULE_VERSION_MISMATCH")
    if response["snapshot_hash"] != snapshot.snapshot_hash:
        return VerificationReport(False, "SNAPSHOT_HASH_MISMATCH")

    expected_ds_hash = compute_dataset_hash(transactions, budgets, session.owner_id)
    if response["dataset_hash"] != expected_ds_hash:
        return VerificationReport(False, "DATASET_HASH_MISMATCH")

    # 4. Contract binding (intent, period, category, tx_pair)
    if response["intent"] != expected_intent.value:
        return VerificationReport(False, "INTENT_MISMATCH")
    if response["period_start"] != period_start or response["period_end"] != period_end:
        return VerificationReport(False, "PERIOD_MISMATCH")
    if response["category"] != category:
        return VerificationReport(False, "CATEGORY_MISMATCH")
    expected_pair = list(tx_pair) if tx_pair is not None else None
    if response["tx_pair"] != expected_pair:
        return VerificationReport(False, "TX_PAIR_MISMATCH")

    # 5. Certificate hash integrity check
    expected_hash = build_certificate_hash(response)
    if response["certificate_hash"] != expected_hash:
        return VerificationReport(False, "CERTIFICATE_HASH_TAMPERED", False, expected_hash)

    # 6. Independent Horn closure & independent justifications
    ref_states = independent_support_states(snapshot.base_atoms, snapshot.rules)

    if is_knowledge:
        if response["status"] != AgentStatus.VERIFIED.value:
            return VerificationReport(False, "INVALID_STATUS_FOR_KNOWLEDGE_INTENT", False, expected_hash)
        expected_states = {k: v.value for k, v in ref_states.items()}
        if response["support_states"] != expected_states:
            return VerificationReport(False, "SUPPORT_STATES_MISMATCH", False, expected_hash)
        ref_just = independent_horn_justifications(snapshot.base_atoms, snapshot.rules)
        if response["justifications"] != ref_just:
            return VerificationReport(False, "JUSTIFICATIONS_MISMATCH", False, expected_hash)
        expected_note = "Estado y justificaciones derivadas mediante clausura positiva de Horn (A0)."
        if response["note"] != expected_note:
            return VerificationReport(False, "NOTE_MISMATCH", False, expected_hash)
        return VerificationReport(True, "VERIFIED_INDEPENDENTLY", False, expected_hash)

    # 7. Strict financial value type checks
    if response["currency"] != SUPPORTED_CURRENCY:
        return VerificationReport(False, "CURRENCY_MISMATCH", False, expected_hash)
    if not _strict_int_or_none(response["exact_amount_cents"]):
        return VerificationReport(False, "EXACT_AMOUNT_TYPE_INVALID", False, expected_hash)
    if not _strict_int_list(response["possible_amounts_cents"]):
        return VerificationReport(False, "POSSIBLE_AMOUNTS_TYPE_INVALID", False, expected_hash)
    if not _strict_int_or_none(response["budget_limit_cents"]):
        return VerificationReport(False, "BUDGET_LIMIT_TYPE_INVALID", False, expected_hash)
    if not _strict_bool_list(response["budget_exceeded_states"]):
        return VerificationReport(False, "BUDGET_EXCEEDED_TYPE_INVALID", False, expected_hash)

    # 8. Independent financial oracle re-derivation
    ref_fin = independent_evaluate_finance(
        intent=expected_intent,
        owner_id=session.owner_id,
        transactions=transactions,
        budgets=budgets,
        support_states=ref_states,
        period_start=period_start,
        period_end=period_end,
        category=category,
        tx_pair=tx_pair,
    )

    if response["status"] != ref_fin.status.value:
        return VerificationReport(False, "STATUS_MISMATCH", False, expected_hash)
    if response["exact_amount_cents"] != ref_fin.exact_amount_cents:
        return VerificationReport(False, "EXACT_AMOUNT_MISMATCH", False, expected_hash)
    if tuple(response["possible_amounts_cents"]) != ref_fin.possible_amounts_cents:
        return VerificationReport(False, "POSSIBLE_AMOUNTS_MISMATCH", False, expected_hash)
    if response["duplicate_states"] != dict(ref_fin.duplicate_states):
        return VerificationReport(False, "DUPLICATE_STATES_MISMATCH", False, expected_hash)
    if response["budget_limit_cents"] != ref_fin.budget_limit_cents:
        return VerificationReport(False, "BUDGET_LIMIT_MISMATCH", False, expected_hash)
    if tuple(response["budget_exceeded_states"]) != ref_fin.budget_exceeded_states:
        return VerificationReport(False, "BUDGET_EXCEEDED_MISMATCH", False, expected_hash)
    if response["note"] != ref_fin.expected_note:
        return VerificationReport(False, "NOTE_MISMATCH", False, expected_hash)
    if response["status"] == AgentStatus.MODEL_INCONSISTENT.value:
        if response["exact_amount_cents"] is not None or response["possible_amounts_cents"]:
            return VerificationReport(False, "INCONSISTENT_MUST_NOT_EMIT_AMOUNT", False, expected_hash)

    return VerificationReport(True, "VERIFIED_INDEPENDENTLY", False, expected_hash)
