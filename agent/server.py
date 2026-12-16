"""Trusted public API server wrapping the external process supervisor (P0, P1).

Supports explicit `interpreter_mode`:
- "deterministic" (default, 2.0 s deadline)
- "llm" (real local Ollama qwen2.5-coder:3b inside the same supervised public route, 15.0 s deadline)
- "llm_simulated" (unit-test adapter only, never presented as real inference)
"""
from __future__ import annotations

from pathlib import Path

from contracts.types import (
    AgentStatus,
    ContractError,
    ROLE_ALLOWED_ACTIONS,
    Role,
    SignedAtom,
    TrustedSession,
)
from finance.dataset import default_horn_rules
from resources.supervisor import DEFAULT_DEADLINE_S, SupervisorResult, run_in_supervised_worker
from storage.sqlite_store import SQLiteKnowledgeStore

DEFAULT_LLM_DEADLINE_S = 15.0


class SecureAgentServer:
    """Single public entry point for CLI, tests, and evaluation."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.store = SQLiteKnowledgeStore(self.db_path)
        self._sessions: dict[str, TrustedSession] = {}

    def issue_demo_session(self, owner_id: str, role: Role = Role.OWNER, session_id: str | None = None) -> str:
        """Issue a server-side demo session token (simulation only, not real login)."""
        auth_epoch = self.store.get_auth_epoch(owner_id)
        sid = session_id or f"demo_sess_{owner_id}_{role.value.lower()}_{auth_epoch}"
        self._sessions[sid] = TrustedSession(
            owner_id=owner_id,
            role=role,
            auth_epoch=auth_epoch,
            allowed_actions=ROLE_ALLOWED_ACTIONS[role],
            session_id=sid,
        )
        return sid

    def get_session(self, session_id: str) -> TrustedSession:
        if session_id not in self._sessions:
            raise PermissionError(f"Unknown server session: {session_id}")
        return self._sessions[session_id]

    def initialize_default_rules(self, session_id: str, event_id: str = "evt_rules_v1") -> int:
        sess = self.get_session(session_id)
        return self.store.set_rules(event_id, sess.owner_id, default_horn_rules("v1"), "v1", sess)

    def query(
        self,
        session_id: str,
        query_text: str,
        target_owner_id: str | None = None,
        untrusted_context_text: str | None = None,
        interpreter_mode: str = "deterministic",
        simulated_proposal_json: str | None = None,
        deadline_s: float | None = None,
        slow_query_ms: float = 0.0,
    ) -> SupervisorResult:
        """Public query route: ALWAYS executes inside the external process supervisor."""
        if interpreter_mode not in ("deterministic", "llm", "llm_simulated"):
            raise ContractError(f"Unsupported interpreter_mode: {interpreter_mode!r}")
        if session_id not in self._sessions:
            return SupervisorResult(
                status=AgentStatus.DENIED.value,
                payload={"status": AgentStatus.DENIED.value, "stage": "AUTH_GATE", "security_code": "INVALID_SESSION", "note": "Unknown session"},
                wall_ms=0.0,
                timed_out=False,
                output_exceeded=False,
                exit_code=None,
            )

        effective_deadline = deadline_s if deadline_s is not None else (
            DEFAULT_LLM_DEADLINE_S if interpreter_mode == "llm" else DEFAULT_DEADLINE_S
        )
        sess = self._sessions[session_id]
        envelope = {
            "mode": "query",
            "interpreter_mode": interpreter_mode,
            "db_path": str(self.db_path),
            "query_text": query_text,
            "target_owner_id": target_owner_id,
            "untrusted_context_text": untrusted_context_text,
            "simulated_proposal_json": simulated_proposal_json,
            "llm_timeout_s": max(0.5, effective_deadline - 1.0),
            "slow_query_ms": slow_query_ms,
            "session": {
                "owner_id": sess.owner_id,
                "role": sess.role.value,
                "auth_epoch": sess.auth_epoch,
                "allowed_actions": sorted(sess.allowed_actions),
                "session_id": sess.session_id,
            },
        }
        return run_in_supervised_worker(envelope, deadline_s=effective_deadline)

    def operator_assert_evidence(
        self,
        session_id: str,
        event_id: str,
        atom: SignedAtom,
        source: str,
        confirmed: bool,
    ) -> int:
        if confirmed is not True:
            raise ContractError("Operator evidence mutation requires explicit confirmed=True")
        sess = self.get_session(session_id)
        return self.store.assert_atom(event_id, sess.owner_id, atom, source, sess)

    def operator_retract_token(
        self,
        session_id: str,
        event_id: str,
        token_id: str,
        reason: str,
        confirmed: bool,
    ) -> int:
        if confirmed is not True:
            raise ContractError("Operator token retraction requires explicit confirmed=True")
        sess = self.get_session(session_id)
        return self.store.retract_token(event_id, sess.owner_id, token_id, reason, sess)

    def operator_revoke_session(
        self,
        session_id: str,
        event_id: str,
        target_session_id: str,
        reason: str,
        confirmed: bool,
    ) -> int:
        if confirmed is not True:
            raise ContractError("Session revocation requires explicit confirmed=True")
        sess = self.get_session(session_id)
        return self.store.revoke_session(event_id, sess.owner_id, target_session_id, reason, sess)
