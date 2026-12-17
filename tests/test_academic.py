import datetime as dt
import io
import json
import socket
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from agent.academic import (
    AcademicLedger,
    LocalAgent,
    affirmative_write,
    arguments,
    cents,
    decision,
    normalized_arguments,
    render_observations,
    structured_calls,
    write_evidence,
)
from finance.dataset import build_synthetic_dataset
from gmail_integration.extractor import ExtractedTransaction
from gmail_integration.sync_store import PersonalSyncStore


class AcademicTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "academic.sqlite3"
        self.fixture = build_synthetic_dataset()
        self.ledger = AcademicLedger(self.path, *self.fixture)
        self.expense = {"fecha": "2026-12-13", "tipo": "EXPENSE", "centavos": 1234, "categoria": "transporte"}

    def test_sql_rejected_as_data(self):
        for args in (
            {**self.expense, "categoria": "'; DELETE FROM academic_movements; --"},
            {**self.expense, "owner": "owner_luis"},
            {**self.expense, "centavos": True},
            {**self.expense, "fecha": "2026-02-30"},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                arguments("registrar_movimiento", args)
        with self.assertRaises(ValueError):
            arguments("transferencia", {})

    def test_decimal_usd_conversion_and_relative_dates(self):
        self.assertEqual(cents("70"), 7000)
        self.assertEqual(cents("12.34"), 1234)
        self.assertEqual(cents("2,10"), 210)
        for bad in ("70.123", "-5", "abc", "0", 7000):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cents(bad)
        today = dt.date(2026, 12, 15)
        norm = normalized_arguments("consultar_saldo", {"fecha": "hoy"}, today, "Dame mi saldo hoy")
        self.assertEqual(norm["fecha"], "2026-12-15")
        with self.assertRaises(ValueError):
            normalized_arguments("consultar_saldo", {"fecha": "hoy"}, today, "Dame mi saldo")

    def test_approval_idempotence_and_two_legitimate_turns(self):
        with self.assertRaises(PermissionError):
            self.ledger.execute("owner_ana", "registrar_movimiento", self.expense, "t1")
        before = self.ledger.execute("owner_ana", "consultar_saldo", {"fecha": "2026-12-13"}, "read")
        self.assertEqual(before["saldo_contable_centavos"], 125000)
        first = self.ledger.execute("owner_ana", "registrar_movimiento", self.expense, "t1", approved=True)
        reopened = AcademicLedger(self.path, *self.fixture)
        # Same request key is idempotent (accidental retry does not duplicate)
        self.assertEqual(first, reopened.execute("owner_ana", "registrar_movimiento", self.expense, "t1", approved=True))
        with self.assertRaises(ValueError):
            reopened.execute("owner_ana", "registrar_movimiento", {**self.expense, "centavos": 100}, "t1", approved=True)
        self.assertEqual(
            reopened.execute("owner_ana", "consultar_saldo", {"fecha": "2026-12-13"}, "read")["saldo_contable_centavos"],
            123766,
        )
        # Second legitimate identical expense in a distinct request counts both
        reopened.execute("owner_ana", "registrar_movimiento", self.expense, "t2", approved=True)
        self.assertEqual(
            reopened.execute("owner_ana", "consultar_saldo", {"fecha": "2026-12-13"}, "read")["saldo_contable_centavos"],
            122532,
        )
        # Cross-owner isolation
        self.assertEqual(
            reopened.execute("owner_luis", "consultar_saldo", {"fecha": "2026-12-13"}, "read")["saldo_contable_centavos"],
            82500,
        )

    def test_negative_write_authorization_rejected(self):
        self.assertFalse(affirmative_write("No registres USD 42 en salud el 2026-12-02."))
        self.assertFalse(affirmative_write("Nunca guardes USD 10 en transporte el 2026-12-02."))
        self.assertFalse(affirmative_write("Simula un gasto de USD 10 en transporte el 2026-12-02."))
        self.assertTrue(affirmative_write("Registra un gasto de USD 12,34 en transporte el 2026-12-13."))
        self.assertTrue(affirmative_write("Define presupuesto de transporte en 70 USD para 2026-12."))
        self.assertTrue(affirmative_write("Registra ambos gastos y dime si voy bien con mi presupuesto del mes."))

    def test_memory_scope_and_structured_results(self):
        self.ledger.remember(
            "owner_ana",
            "session",
            [{"tool": "consultar_saldo", "arguments": {"fecha": "2026-12-13"}, "result": {"saldo_contable_centavos": 125000}}],
        )
        reopened = AcademicLedger(self.path, *self.fixture)
        self.assertEqual(reopened.memory("owner_luis", "session"), [])
        self.assertEqual(reopened.memory("owner_ana", "different"), [])
        mem = reopened.memory("owner_ana", "session")
        self.assertEqual(mem[0][0]["result"]["saldo_contable_centavos"], 125000)

    def test_entering_cancelled_run_does_not_call_ollama(self):
        answer = LocalAgent(self.ledger).run("owner_ana", "session", "Consulta saldo", cancelled=lambda: True)
        self.assertEqual(answer["status"], "CANCELLED")
        self.assertEqual(answer["trace"], [])
        with self.assertRaises(ValueError):
            LocalAgent(self.ledger, iterations=9)

    def test_structured_calls_accept_only_complete_envelopes(self):
        wrapped = '```json\n{"name":"consultar_saldo","arguments":{"fecha":"2026-12-13"}}\n{"name":"resumen_por_categoria","arguments":{}}'
        self.assertEqual([row["function"]["name"] for row in structured_calls(wrapped)], ["consultar_saldo", "resumen_por_categoria"])
        self.assertEqual(structured_calls("Explicación con JSON incrustado {}"), [])
        with self.assertRaises(ValueError):
            structured_calls('{"name":"x","arguments":{},"owner":"other"}')

    def test_writes_require_current_literal_evidence(self):
        self.assertTrue(write_evidence("Registra USD 12,34 en transporte el 2026-12-13", self.expense))
        self.assertFalse(write_evidence("Registra un gasto pequeño en transporte", self.expense))
        self.assertFalse(write_evidence("Registra USD 1.234 en transporte el 2026-12-13", self.expense))
        self.assertFalse(write_evidence("Registra USD 12,34 en salud el 2026-12-13", self.expense))

    def test_decision_protocol_and_deterministic_rendering(self):
        d_reject = decision(json.dumps({"action": "reject", "calls": [], "refs": [], "missing": ["fecha"]}), [])
        self.assertEqual(d_reject["action"], "reject")
        with self.assertRaises(ValueError):
            decision(json.dumps({"action": "execute", "calls": [], "refs": [], "missing": []}), [])
        trace = [
            {
                "tool": "consultar_presupuesto",
                "arguments": {"mes": "2026-12", "categoria": "alimentacion"},
                "result": {"limite_centavos": 18000, "gastado_centavos": 20000, "mes": "2026-12", "categoria": "alimentacion"},
            }
        ]
        rendered = render_observations(trace, [1])
        self.assertIn("$180.00 USD", rendered)
        self.assertIn("$200.00 USD", rendered)

    def test_confirm_resumes_compound_request_and_updates_balance(self):
        payloads = [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "action": "confirm",
                            "calls": [
                                {
                                    "name": "registrar_movimiento",
                                    "arguments": {
                                        "fecha": "2026-12-13",
                                        "tipo": "EXPENSE",
                                        "importe_usd": "12.34",
                                        "categoria": "transporte",
                                    },
                                }
                            ],
                            "refs": [],
                            "missing": [],
                        }
                    )
                },
                "done_reason": "stop",
            },
            {
                "message": {
                    "content": json.dumps(
                        {
                            "action": "continue",
                            "calls": [{"name": "consultar_saldo", "arguments": {"fecha": "2026-12-13"}}],
                            "refs": [],
                            "missing": [],
                        }
                    )
                },
                "done_reason": "stop",
            },
            {
                "message": {
                    "content": json.dumps({"action": "finish", "calls": [], "refs": [1, 2], "missing": []})
                },
                "done_reason": "stop",
            },
        ]

        def exchange(**kwargs):
            return SimpleNamespace(content=payloads.pop(0)['message']['content'], input_miss_tokens=0, input_hit_tokens=0, output_tokens=0)

        agent = LocalAgent(self.ledger)
        fake = SimpleNamespace(chat_decision=exchange)
        with patch("agent.providers.ProviderFactory.build", return_value=(fake, fake)):
            paused = agent.run(
                "owner_ana",
                "compound",
                "Registra gasto de 12,34 USD en transporte el 2026-12-13 y luego consulta saldo al 2026-12-13.",
            )
            self.assertEqual(paused["status"], "PENDING_CONFIRMATION")
            self.assertEqual(len(paused["proposals"]), 1)
            resumed = agent.confirm("owner_ana", "compound", paused["proposals"][0]["id"])
        self.assertEqual(resumed["status"], "COMPLETED")
        self.assertEqual([r["tool"] for r in resumed["trace"]], ["registrar_movimiento", "consultar_saldo"])
        self.assertEqual(resumed["trace"][1]["result"]["saldo_contable_centavos"], 123766)
        self.assertIn("$1237.66 USD", resumed["answer"])

    def test_gmail_duplicate_cannot_be_laundered_into_confirmed(self):
        store = PersonalSyncStore(Path(self.folder.name) / "gmail.sqlite3")
        tx1 = ExtractedTransaction(
            owner_id="owner_ana",
            gmail_msg_id="msg-1",
            tx_date="2026-12-10",
            amount_cents=1234,
            currency="USD",
            merchant="Cafeteria",
            entity="deuna",
            tx_type="EXPENSE",
            operation_status="CONFIRMED",
            sender_domain_match=True,
            reference="REF-1",
            category="alimentacion",
            raw_sha256="a" * 64,
            injection_detected=False,
            verification_status="PENDING_REVIEW",
        )
        tx2 = ExtractedTransaction(
            owner_id="owner_ana",
            gmail_msg_id="msg-2",
            tx_date="2026-12-10",
            amount_cents=1234,
            currency="USD",
            merchant="Cafeteria",
            entity="deuna",
            tx_type="EXPENSE",
            operation_status="CONFIRMED",
            sender_domain_match=True,
            reference="REF-1",
            category="alimentacion",
            raw_sha256="b" * 64,
            injection_detected=False,
            verification_status="PENDING_REVIEW",
        )
        store.ingest_extracted([tx1, tx2])
        rows = store.list_transactions("owner_ana")
        dup = [r for r in rows if r["verification_status"] == "DUPLICATE_CANDIDATE"][0]
        # Attempt laundering: DUPLICATE_CANDIDATE -> REJECTED -> PENDING_REVIEW -> CONFIRMED
        self.assertTrue(store.review_transaction("owner_ana", dup["id"], "REJECTED"))
        with self.assertRaises(ValueError):
            store.review_transaction("owner_ana", dup["id"], "PENDING_REVIEW")
        with self.assertRaises(ValueError):
            store.review_transaction("owner_ana", dup["id"], "CONFIRMED")

    def test_socket_deadline_is_classified_as_timeout(self):
        fake = SimpleNamespace(chat_decision=lambda **kwargs: (_ for _ in ()).throw(socket.timeout()))
        with patch("agent.providers.ProviderFactory.build", return_value=(fake, fake)):
            result = LocalAgent(self.ledger).run("owner_ana", "session", "Consulta saldo")
        self.assertEqual(result["status"], "TIMEOUT")
        self.assertEqual(result["trace"], [])


if __name__ == "__main__":
    unittest.main()

def test_duplicate_tool_proposal_gets_bounded_replan_without_reexecution(tmp_path):
    import json
    from types import SimpleNamespace
    fixture=build_synthetic_dataset();ledger=AcademicLedger(tmp_path/'academic.sqlite3',*fixture)
    calls=[{'action':'execute','calls':[{'name':'consultar_saldo','arguments':{'fecha':'2026-12-13'}}],'refs':[],'missing':[]},
           {'action':'execute','calls':[{'name':'consultar_saldo','arguments':{'fecha':'2026-12-13'}}],'refs':[],'missing':[]},
           {'action':'finish','calls':[],'refs':[1],'missing':[]}]
    seen=[]
    def decide(**kwargs):
        seen.append(kwargs['system_prompt'])
        return SimpleNamespace(content=json.dumps(calls.pop(0)),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)
    agent=LocalAgent(ledger,provider=SimpleNamespace(chat_decision=decide),iterations=4)
    result=agent.run('owner_ana','c','Consulta mi saldo al 2026-12-13.',prompt='P02',today=dt.date(2026,12,13))
    assert result['status']=='COMPLETED' and len(result['trace'])==1
    assert result['duplicates_suppressed']==1 and result['iterations']==3
    assert 'última propuesta repitió' in seen[-1]
