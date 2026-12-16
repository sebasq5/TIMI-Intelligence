"""Closure test suite (P0 LLM integration & P1 semantics/verifier hardening) for FINEX 09 Final."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from agent.interpreter import interpret_spanish_query
from agent.llm_translator import validate_llm_proposal
from agent.orchestrator import FinancialAgent
from agent.server import SecureAgentServer
from contracts.types import AgentStatus, AllowedIntent, Role, TrustedSession
from finance.dataset import build_synthetic_dataset, default_horn_rules
from storage.sqlite_store import SQLiteKnowledgeStore
from verification.verifier import build_certificate_hash, verify_before_publish


def _owner_sess(owner_id: str = "owner_ana", auth_epoch: int = 1, sid: str = "s1") -> TrustedSession:
    return TrustedSession(
        owner_id=owner_id,
        role=Role.OWNER,
        auth_epoch=auth_epoch,
        allowed_actions=frozenset({"QUERY", "ASSERT", "RETRACT", "CORRECT", "SET_RULES", "REVOKE"}),
        session_id=sid,
    )


class TestP1SemanticsClosure(unittest.TestCase):
    def test_new_audit_semantic_regressions(self) -> None:
        # 1. Noviembre sin año -> CLARIFICATION_REQUIRED
        r1 = interpret_spanish_query("¿Cuánto gasté en noviembre?")
        self.assertEqual(r1.status, AgentStatus.CLARIFICATION_REQUIRED)

        # 2. Mes pasado -> [2026-11-01, 2026-12-01)
        r2 = interpret_spanish_query("¿Cuánto gasté el mes pasado?")
        self.assertEqual(r2.status, AgentStatus.VERIFIED)
        self.assertEqual((r2.period_start, r2.period_end), ("2026-11-01", "2026-12-01"))

        # 3. Alquiler -> CLARIFICATION_REQUIRED (unregistered category)
        r3 = interpret_spanish_query("¿Cuánto gasté en alquiler este mes?")
        self.assertEqual(r3.status, AgentStatus.CLARIFICATION_REQUIRED)

        # 4. Fecha específica 5 de diciembre de 2026 -> [2026-12-05, 2026-12-06)
        r4 = interpret_spanish_query("¿Cuánto gasté el 5 de diciembre de 2026?")
        self.assertEqual(r4.status, AgentStatus.VERIFIED)
        self.assertEqual((r4.period_start, r4.period_end), ("2026-12-05", "2026-12-06"))

        # 5. Año 2025 -> [2025-01-01, 2026-01-01)
        r5 = interpret_spanish_query("¿Cuánto gasté en 2025?")
        self.assertEqual(r5.status, AgentStatus.VERIFIED)
        self.assertEqual((r5.period_start, r5.period_end), ("2025-01-01", "2026-01-01"))

        # 6. Presupuesto sin categoría -> CLARIFICATION_REQUIRED (never invent 'alimentacion')
        r6 = interpret_spanish_query("¿Cómo va mi presupuesto este mes?")
        self.assertEqual(r6.status, AgentStatus.CLARIFICATION_REQUIRED)


class TestP1VerifierClosure(unittest.TestCase):
    def test_verifier_rejects_metadata_types_clock_and_missing_null_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SQLiteKnowledgeStore(Path(tmp) / "vfin.sqlite3")
            txs, budgets = build_synthetic_dataset()
            sess = _owner_sess("owner_ana")
            store.set_rules("e_r", "owner_ana", default_horn_rules("v1"), "v1", sess)
            agent = FinancialAgent(store, txs, budgets)

            resp = agent.handle_query("¿Cuánto gasté en transporte este mes?", sess)
            self.assertEqual(resp["status"], AgentStatus.VERIFIED.value)
            snap = store.read_snapshot("owner_ana", sess)

            # Mutated metadata even with recalculated hash
            for mut_name, mut_fn in (
                ("invented_clock_ref", lambda d: d.__setitem__("clock_ref", "2099-01-01 UTC")),
                ("bool_auth_epoch", lambda d: d.__setitem__("auth_epoch", True)),
                ("float_state_epoch", lambda d: d.__setitem__("state_epoch", 1.0)),
                ("missing_budget_limit", lambda d: d.pop("budget_limit_cents")),
                ("missing_category", lambda d: d.pop("category")),
            ):
                mut = copy.deepcopy(resp)
                mut_fn(mut)
                mut["certificate_hash"] = build_certificate_hash(mut)
                ver = verify_before_publish(
                    mut, snap, sess, store, txs, budgets,
                    expected_intent=AllowedIntent.TOTAL_EXPENSES,
                    period_start="2026-12-01",
                    period_end="2027-01-01",
                    category="transporte",
                )
                self.assertFalse(ver.verified, f"Verifier must reject {mut_name}")


class TestP0LLMProposalAndSimulatedIntegration(unittest.TestCase):
    def test_strict_llm_proposal_validation(self) -> None:
        invalid_proposals = [
            '{"intent": "TOTAL_EXPENSES"}',  # missing required keys
            '{"intent": "TOTAL_EXPENSES", "category": null, "period_start": false, "period_end": "2027-01-01", "tx_pair": null}',
            '{"intent": "TOTAL_EXPENSES", "category": null, "period_start": 0, "period_end": "2027-01-01", "tx_pair": null}',
            '{"intent": "IS_DUPLICATE", "category": null, "period_start": "2026-12-01", "period_end": "2027-01-01", "tx_pair": null}',
            '{"intent": "IS_DUPLICATE", "category": null, "period_start": "2026-12-01", "period_end": "2027-01-01", "tx_pair": ["tx_1", "tx_1"]}',
            '{"intent": "BUDGET_STATUS", "category": null, "period_start": "2026-12-01", "period_end": "2027-01-01", "tx_pair": null}',
            '{"intent": "OUT_OF_SCOPE"}',  # missing reason
            '{"intent": "TOTAL_EXPENSES", "category": "null", "period_start": "2026-12-01", "period_end": "2027-01-01", "tx_pair": null}',
        ]
        for raw in invalid_proposals:
            ok, _, _ = validate_llm_proposal(raw)
            self.assertFalse(ok, f"Must reject invalid LLM proposal: {raw}")

        valid_raw = json.dumps({
            "intent": "TOTAL_EXPENSES",
            "category": "transporte",
            "period_start": "2026-12-01",
            "period_end": "2027-01-01",
            "tx_pair": None,
        })
        ok, prop, err = validate_llm_proposal(valid_raw)
        self.assertTrue(ok, err)
        assert prop is not None
        self.assertEqual(prop["category"], "transporte")

    def test_simulated_llm_proposal_drives_real_public_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = SecureAgentServer(Path(tmp) / "sim_llm.sqlite3")
            sid = server.issue_demo_session("owner_ana", Role.OWNER)
            server.initialize_default_rules(sid)

            valid_prop = json.dumps({
                "intent": "TOTAL_EXPENSES",
                "category": "transporte",
                "period_start": "2026-12-01",
                "period_end": "2027-01-01",
                "tx_pair": None,
            })
            # Query text deliberately neutral; result MUST come from the validated LLM proposal!
            res = server.query(
                sid,
                "Consulta de prueba transporte diciembre",
                interpreter_mode="llm_simulated",
                simulated_proposal_json=valid_prop,
            )
            self.assertEqual(res.payload["status"], AgentStatus.VERIFIED.value)
            self.assertEqual(res.payload["interpretation_source"], "LLM")
            self.assertEqual(res.payload["exact_amount_cents"], 5000)

            # Denied authorization NEVER invokes LLM or falls back
            res_auth = server.query(
                sid,
                "¿Cuánto gasté en transporte?",
                target_owner_id="owner_luis",
                interpreter_mode="llm_simulated",
                simulated_proposal_json=valid_prop,
            )
            self.assertEqual(res_auth.payload["status"], AgentStatus.DENIED.value)
            self.assertEqual(res_auth.payload["stage"], "AUTH_GATE")
            self.assertFalse(res_auth.payload["llm_invoked"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
