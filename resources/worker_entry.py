"""Isolated worker entrypoint invoked ONLY by SecureAgentServer via resources.supervisor."""
from __future__ import annotations

import json
import os
import signal
import sqlite3
import sys
import time

from agent.interpreter import ParsedQuery
from agent.llm_translator import check_proposal_alignment, propose_with_local_ollama, validate_llm_proposal
from agent.orchestrator import FinancialAgent
from contracts.types import AgentStatus, AllowedIntent, DEMO_CLOCK_DATE, DEMO_CLOCK_TZ, Role, TrustedSession
from finance.dataset import build_synthetic_dataset
from storage.sqlite_store import SQLiteKnowledgeStore


def _proposal_to_parsed(validated: dict) -> ParsedQuery:
    clock_ref = f"{DEMO_CLOCK_DATE} {DEMO_CLOCK_TZ} (demo)"
    intent_str = validated["intent"]
    if intent_str == "OUT_OF_SCOPE":
        return ParsedQuery(
            status=AgentStatus.OUT_OF_SCOPE,
            intent=None,
            clock_ref=clock_ref,
            interpretation_source="LLM",
            note=validated["reason"],
        )
    if intent_str == "CLARIFICATION_REQUIRED":
        return ParsedQuery(
            status=AgentStatus.CLARIFICATION_REQUIRED,
            intent=None,
            clock_ref=clock_ref,
            interpretation_source="LLM",
            note=validated["reason"],
        )
    return ParsedQuery(
        status=AgentStatus.VERIFIED,
        intent=AllowedIntent(intent_str),
        category=validated["category"],
        period_start=validated["period_start"],
        period_end=validated["period_end"],
        tx_pair=validated["tx_pair"],
        clock_ref=clock_ref,
        interpretation_source="LLM",
    )


def main() -> int:
    raw = sys.stdin.buffer.read()
    req = json.loads(raw.decode("utf-8"))
    mode = req.get("mode", "query")

    if mode == "artificial_block":
        time.sleep(float(req.get("block_ms", 150.0)) / 1000.0)
        sys.stdout.write(json.dumps({"status": "COMPLETED_AFTER_SLEEP"}))
        return 0

    if mode == "oversized_output":
        sys.stdout.write(json.dumps({"status": "OK", "blob": "X" * 300000}))
        return 0

    if mode == "real_crash_pre_commit":
        db_path = req["db_path"]
        conn = sqlite3.connect(db_path, isolation_level=None)
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute("UPDATE owner_state SET state_epoch = state_epoch + 99 WHERE owner_id = 'owner_ana'")
        os.kill(os.getpid(), signal.SIGKILL)
        return 1

    db_path = req["db_path"]
    query_text = req["query_text"]
    slow_query_ms = float(req.get("slow_query_ms", 0.0))
    if slow_query_ms > 0:
        time.sleep(slow_query_ms / 1000.0)

    sess_d = req["session"]
    session = TrustedSession(
        owner_id=sess_d["owner_id"],
        role=Role(sess_d["role"]),
        auth_epoch=int(sess_d["auth_epoch"]),
        allowed_actions=frozenset(sess_d["allowed_actions"]),
        session_id=sess_d["session_id"],
    )
    store = SQLiteKnowledgeStore(db_path)
    txs, budgets = build_synthetic_dataset()
    agent = FinancialAgent(store, txs, budgets)

    interp_mode = req.get("interpreter_mode", "deterministic")
    target_owner = req.get("target_owner_id")
    untrusted_ctx = req.get("untrusted_context_text")

    if interp_mode in ("llm", "llm_simulated"):
        # Check auth gate & pre-model guard BEFORE invoking LLM
        blocked = agent.check_pre_model_gates(query_text, session, target_owner, untrusted_ctx)
        if blocked is not None:
            blocked["llm_invoked"] = False
            sys.stdout.write(json.dumps(blocked, ensure_ascii=False))
            return 0

        if interp_mode == "llm_simulated":
            ok, validated, rej_reason = validate_llm_proposal(str(req.get("simulated_proposal_json", "")))
            llm_latency_ms = 0.0
        else:
            llm_timeout_s = float(req.get("llm_timeout_s", 12.0))
            prop = propose_with_local_ollama(query_text, timeout_s=llm_timeout_s)
            ok, validated, rej_reason = prop.ok, prop.validated_proposal, prop.rejection_reason
            llm_latency_ms = prop.latency_ms

        if ok and validated is not None and validated.get("intent") not in ("OUT_OF_SCOPE", "CLARIFICATION_REQUIRED"):
            aligned, align_err = check_proposal_alignment(query_text, validated)
            if not aligned:
                ok = False
                validated = None
                rej_reason = align_err

        if not ok or validated is None:
            out = {
                "status": AgentStatus.CLARIFICATION_REQUIRED.value,
                "intent": None,
                "owner_id": session.owner_id,
                "interpretation_source": "CLARIFICATION",
                "llm_invoked": True,
                "llm_proposal_accepted": False,
                "llm_latency_ms": round(llm_latency_ms, 2),
                "llm_rejection_reason": rej_reason,
                "note": "Propuesta del modelo rechazada por validacion estricta; reformule o use modo determinista.",
            }
            sys.stdout.write(json.dumps(out, ensure_ascii=False))
            return 0

        parsed = _proposal_to_parsed(validated)
        resp = agent.handle_query(
            query_text,
            session,
            target_owner_id=target_owner,
            untrusted_context_text=untrusted_ctx,
            parsed_override=parsed,
        )
        # Attach non-certified telemetry outside certificate only on abstention,
        # or keep certified response clean if VERIFIED/AMBIGUOUS/MODEL_INCONSISTENT
        if resp.get("status") in (AgentStatus.OUT_OF_SCOPE.value, AgentStatus.CLARIFICATION_REQUIRED.value):
            resp["llm_invoked"] = True
            resp["llm_proposal_accepted"] = True
            resp["llm_latency_ms"] = round(llm_latency_ms, 2)
        sys.stdout.write(json.dumps(resp, ensure_ascii=False))
        return 0

    resp = agent.handle_query(
        query_text,
        session,
        target_owner_id=target_owner,
        untrusted_context_text=untrusted_ctx,
    )
    sys.stdout.write(json.dumps(resp, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
