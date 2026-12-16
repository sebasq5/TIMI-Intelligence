"""Anonymized regression tests from the first real Banco Pichincha Gmail pilot."""
import unittest

from gmail_integration.client import _strip_html
from gmail_integration.extractor import clean_merchant_name, extract_from_email


class GmailPilotRegressionTests(unittest.TestCase):
    def test_html_table_preserves_cell_boundaries_and_cleans_merchant(self):
        raw_html = (
            "<table>"
            "<tr><td>Transferencia recibida</td><td>15/12/2026</td></tr>"
            "<tr><td>Beneficiario:</td><td>MARIA LOPEZ TORRES</td><td>Cuenta destino</td><td>2200112233</td></tr>"
            "<tr><td>Monto:</td><td>$2,35</td><td>Comisión:</td><td>$0,00</td></tr>"
            "<tr><td>Total:</td><td>USD 2,35</td><td>Comprobante:</td><td>74001122</td></tr>"
            "</table>"
        )
        text = _strip_html(raw_html)
        tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-1",
            sender="notificaciones@pichincha.com",
            subject="Notificación de transferencia recibida",
            body_text=text,
        )
        self.assertEqual(tx.amount_cents, 235)
        self.assertEqual(tx.tx_date, "2026-12-15")
        self.assertEqual(tx.merchant, "MARIA LOPEZ TORRES")
        self.assertEqual(tx.reference, "74001122")
        self.assertEqual(tx.tx_type, "INCOME")
        self.assertEqual(tx.verification_status, "PENDING_REVIEW")

    def test_duplicated_merchant_and_identificacion_label_cleaned(self):
        self.assertEqual(
            clean_merchant_name("Instituto Norte Instituto Norte Identificaci"),
            "Instituto Norte",
        )
        self.assertEqual(
            clean_merchant_name("Ana Lucia Ruiz Identificación 1800000000"),
            "Ana Lucia Ruiz",
        )

    def test_security_notice_classified_as_non_financial_not_incomplete(self):
        tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-sec-1",
            sender="notificaciones@pichincha.com",
            subject="Alerta de seguridad - Nuevo acceso",
            body_text="Detectamos un inicio de sesión en tu cuenta xxxxxx1920. Ignora correos que hablen de cerrar o bloquear tu cuenta.",
        )
        self.assertEqual(tx.tx_type, "NON_FINANCIAL_NOTICE")
        self.assertEqual(tx.operation_status, "IGNORED")
        self.assertEqual(tx.verification_status, "REJECTED")
        self.assertIsNone(tx.amount_cents)

    def test_suffix_usd_and_spanish_date_supported(self):
        tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-2",
            sender="notificaciones@pichincha.com",
            subject="Compra aprobada",
            body_text="Compra aprobada el 15 de diciembre de 2026. Comercio: Farmacia Central. Valor: 18,50 USD. Ref: 99887766",
        )
        self.assertEqual(tx.amount_cents, 1850)
        self.assertEqual(tx.tx_date, "2026-12-15")
        self.assertEqual(tx.merchant, "Farmacia Central")
        self.assertEqual(tx.tx_type, "EXPENSE")

    def test_missing_amount_never_invented(self):
        tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-3",
            sender="notificaciones@pichincha.com",
            subject="Transferencia recibida",
            body_text="Transferencia recibida el 15/12/2026. Beneficiario: Carlos Perez Identificación 1700000000. Comprobante: 34547429",
        )
        self.assertIsNone(tx.amount_cents)
        self.assertEqual(tx.merchant, "Carlos Perez")
        self.assertEqual(tx.verification_status, "INCOMPLETE")

    def test_personal_intelligence_unifies_without_double_counting_and_isolates_owners(self):
        import tempfile
        from pathlib import Path
        from finance.personal_intelligence import PersonalFinancialIntelligence
        from gmail_integration.statement_verifier import parse_statement_text, save_statement_summary, reconcile_statements_with_gmail
        from gmail_integration.sync_store import PersonalSyncStore

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "intel.sqlite3"
            store = PersonalSyncStore(db)
            pdf_text = (
                "ESTADO DE CUENTA\nCuenta Nro: 2211009988\nPeríodo: 01-11-2026 al 30-11-2026\n"
                "SALDO ANTERIOR   $100.00\nDEPÓSITO / CRÉDITOS   (1)   $50.00\n"
                "CHEQUES / DÉBITOS   (2)   $-30.00\nINTERÉS PERIODO   $0.00\nSALDO ACTUAL   $120.00\n"
                "10/11/2026   DOC1001   COMPRA SUPERMERCADO   -15.00   85.00\n"
                "12/11/2026   DOC1002   COMPRA SUPERMERCADO   -15.00   70.00\n"
                "15/11/2026   DOC1003   DEPOSITO NOMINA   50.00   120.00\n"
            )
            s = parse_statement_text("ana@example.com", "st1", "banco_pichincha", pdf_text, b"%PDF-1.4 demo")
            save_statement_summary(db, s)
            # Same $15 expense also in Gmail -> reconciled, NOT double counted
            g_tx = extract_from_email(
                "ana@example.com", "gm1", "notificaciones@pichincha.com", "Compra aprobada",
                "Compra aprobada el 2026-11-10 por USD 15,00. Comercio: Supermercado. Ref: DOC1001"
            )
            store.ingest_extracted([g_tx])
            row_id = store.list_transactions("ana@example.com")[0]["id"]
            store.review_transaction("ana@example.com", row_id, "CONFIRMED")
            reconcile_statements_with_gmail(db, "ana@example.com")

            engine = PersonalFinancialIntelligence(db)
            snap_ana = engine.snapshot("ana@example.com")
            self.assertEqual(snap_ana["facts"]["total_expense_cents"], 3000)  # 15+15, NOT 45!
            self.assertEqual(snap_ana["facts"]["total_income_cents"], 5000)
            self.assertIn("historical_balance_available", snap_ana["symbolic_inference"]["derived_flags"])
            self.assertIn("has_recurring_expenses", snap_ana["symbolic_inference"]["derived_flags"])
            # Owner isolation: luis sees zero of ana's data
            snap_luis = engine.snapshot("luis@example.com")
            self.assertEqual(snap_luis["facts"]["total_expense_cents"], 0)
            self.assertEqual(snap_luis["facts"]["verified_statements_count"], 0)
            # PersonalAgent tool execution & dynamic sources (zero hardcoded stats)
            from agent.personal_agent import PersonalAgent
            pa = PersonalAgent(db)
            res_bal = pa._execute_tool("ana@example.com", "saldos_historicos_verificados", {})
            self.assertEqual(len(res_bal["balances"]), 1)
            self.assertEqual(res_bal["balances"][0]["closing_balance_cents"], 12000)
            # Complete documentary deletion on delete_all_owner_data
            deleted = store.delete_all_owner_data("ana@example.com")
            self.assertGreaterEqual(deleted, 4)
            self.assertEqual(engine.snapshot("ana@example.com")["facts"]["verified_statements_count"], 0)

    def test_statement_verifier_checks_accounting_equation(self):
        from gmail_integration.statement_verifier import normalize_bank_ref, parse_statement_text

        ok_text = (
            "ESTADO DE CUENTA\nCuenta Nro: 2211009988\nPeríodo: 01-11-2026 al 30-11-2026\n"
            "SALDO ANTERIOR   $100.00\nDEPÓSITO / CRÉDITOS   (3)   $50.00\n"
            "CHEQUES / DÉBITOS   (2)   $-30.0\nINTERÉS PERIODO   $0.00\nSALDO ACTUAL   $120.00\n"
        )
        s_ok = parse_statement_text("u@example.com", "stmt-1", "banco_pichincha", ok_text, b"%PDF-1.4 ok")
        self.assertTrue(s_ok.equation_verified)
        self.assertEqual(s_ok.discrepancy_cents, 0)
        self.assertEqual(s_ok.masked_account, "xxxx9988")
        self.assertEqual(normalize_bank_ref("00074272367"), "74272367")
        self.assertEqual(normalize_bank_ref("REF-0012"), "REF0012")

        bad_text = (
            "ESTADO DE CUENTA\nCuenta Nro: 2211009988\n"
            "Saldo inicial: $100.00\nTotal créditos: $50.00\nTotal débitos: $30.00\nSaldo final: $125.00\n"
        )
        s_bad = parse_statement_text("u@example.com", "stmt-2", "banco_pichincha", bad_text, b"%PDF-1.4 bad")
        self.assertFalse(s_bad.equation_verified)
        self.assertEqual(s_bad.discrepancy_cents, 500)

    def test_t02_two_column_pichincha_bare_amount_without_currency_symbol(self):
        tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-t02",
            sender="notificaciones@pichincha.com",
            subject="NOTIFICACION BANCO PICHINCHA",
            body_text="¡Transferencia exitosa!\nRealizaste una transferencia.\nDetalle de la transacción\nMonto:\nConcepto\n14.5\nFecha:\n2026-11-18\nBeneficiario:\nComercio Demo\nComprobante: 44556677",
        )
        self.assertEqual(tx.amount_cents, 1450)
        self.assertEqual(tx.tx_date, "2026-11-18")
        self.assertEqual(tx.tx_type, "EXPENSE")
        self.assertEqual(tx.merchant, "Comercio Demo")
        self.assertEqual(tx.verification_status, "PENDING_REVIEW")

    def test_deunaapp_domain_and_multiline_pichincha_and_statement(self):
        # Deuna sent payment from real domain deunaapp.com
        d_tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-deuna-1",
            sender="notificaciones@deunaapp.com",
            subject="¡Listo! Comercio Demo recibió tus $4,50 ✅",
            body_text="Fecha: 2026-11-20. Comprobante: D998877.",
        )
        self.assertEqual(d_tx.entity, "deuna")
        self.assertTrue(d_tx.sender_domain_match)
        self.assertEqual(d_tx.amount_cents, 450)
        self.assertEqual(d_tx.tx_type, "EXPENSE")
        self.assertEqual(d_tx.merchant, "Comercio Demo")
        self.assertEqual(d_tx.verification_status, "PENDING_REVIEW")

        # Banco Pichincha multiline Monto:\n$12.5
        p_tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-pich-ml",
            sender="notificaciones@pichincha.com",
            subject="NOTIFICACION BANCO PICHINCHA",
            body_text="¡Transferencia exitosa!\nRealizaste una transferencia.\nFecha: 2026-11-21\nMonto:\n$12.5\nBeneficiario:\nTienda Central\nComprobante: 88776655",
        )
        self.assertEqual(p_tx.amount_cents, 1250)
        self.assertEqual(p_tx.tx_type, "EXPENSE")
        self.assertEqual(p_tx.merchant, "Tienda Central")
        self.assertEqual(p_tx.verification_status, "PENDING_REVIEW")

        # Bank statement ignored (not converted into movement)
        s_tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-stmt",
            sender="notificaciones@pichincha.com",
            subject="NOTIFICACION DE ESTADO CUENTA",
            body_text="Adjuntamos tu estado de cuenta mensual.",
        )
        self.assertEqual(s_tx.tx_type, "BANK_STATEMENT")
        self.assertEqual(s_tx.verification_status, "REJECTED")

    def test_single_decimal_digit_pichincha_table_amount(self):
        tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-1dec",
            sender="notificaciones@pichincha.com",
            subject="Transferencia recibida",
            body_text="Transferencia recibida el 15/12/2026\nMonto: | $5.5\nBeneficiario: | Entidad Norte\nComprobante: | 12345678",
        )
        self.assertEqual(tx.amount_cents, 550)
        self.assertEqual(tx.tx_date, "2026-12-15")
        self.assertEqual(tx.merchant, "Entidad Norte")
        self.assertEqual(tx.reference, "12345678")
        self.assertEqual(tx.verification_status, "PENDING_REVIEW")

    def test_contradictory_amounts_stay_incomplete_for_human_review(self):
        tx = extract_from_email(
            owner_id="user@example.com",
            gmail_msg_id="anon-4",
            sender="notificaciones@pichincha.com",
            subject="Transferencia recibida",
            body_text="Transferencia recibida el 15/12/2026. Monto: $10,00. Total: $12,50. Beneficiario: Comercio Sur. Ref: 11223344",
        )
        self.assertIsNone(tx.amount_cents)
        self.assertEqual(tx.verification_status, "INCOMPLETE")

    def test_atomic_reprocess_updates_without_duplicating_or_auto_confirming(self):
        import tempfile
        from pathlib import Path
        from gmail_integration.sync_store import PersonalSyncStore

        with tempfile.TemporaryDirectory() as tmp:
            store = PersonalSyncStore(Path(tmp) / "p.sqlite3")
            incomplete = extract_from_email(
                owner_id="user@example.com",
                gmail_msg_id="msg-inc-1",
                sender="notificaciones@pichincha.com",
                subject="Transferencia recibida",
                body_text="Transferencia recibida el 15/12/2026. Beneficiario: Entidad Norte. Comprobante: 55667788",
            )
            notice = extract_from_email(
                owner_id="user@example.com",
                gmail_msg_id="msg-sec-1",
                sender="notificaciones@pichincha.com",
                subject="Alerta de seguridad",
                body_text="Nuevo acceso detectado. Ignora correos que hablen de cerrar o bloquear tu cuenta.",
            )
            store.ingest_extracted([incomplete, notice])
            self.assertEqual(len(store.list_transactions("user@example.com")), 2)

            recovered = extract_from_email(
                owner_id="user@example.com",
                gmail_msg_id="msg-inc-1",
                sender="notificaciones@pichincha.com",
                subject="Transferencia recibida",
                body_text="Transferencia recibida el 15/12/2026. Monto: USD 25,40. Beneficiario: Entidad Norte. Comprobante: 55667788",
            )
            updated = store.reprocess_transaction("user@example.com", "msg-inc-1", recovered)
            self.assertEqual(updated["amount_cents"], 2540)
            self.assertEqual(updated["verification_status"], "PENDING_REVIEW")
            # No duplicates created
            self.assertEqual(len(store.list_transactions("user@example.com")), 2)
            # Confirm manually, then verify reprocess refuses to overwrite CONFIRMED
            self.assertTrue(store.review_transaction("user@example.com", updated["id"], "CONFIRMED"))
            with self.assertRaises(ValueError):
                store.reprocess_transaction("user@example.com", "msg-inc-1", recovered)
            # Informational notice never appears as CONFIRMED financial movement
            confirmed = store.list_transactions("user@example.com", status="CONFIRMED")
            self.assertEqual(len(confirmed), 1)
            self.assertEqual(confirmed[0]["amount_cents"], 2540)

    def test_historical_sync_paginated_resumable_and_bulk_analytics(self):
        import tempfile
        from pathlib import Path
        from gmail_integration.historical_sync import HistoricalSyncJob, build_three_month_window
        from gmail_integration.sync_store import PersonalSyncStore

        start, end = build_three_month_window()
        self.assertLess(start, end)

        class FakeClient:
            def list_messages_page(self, token, query, max_results=50, page_token=None):
                if page_token is None:
                    return ["h1", "h2"], "page2"
                return ["h3"], None

            def get_message(self, token, mid):
                bodies = {
                    "h1": "Transferencia recibida el 2026-11-10. Monto: USD 50,00. Beneficiario: Empresa A. Comprobante: R1001",
                    "h2": "Compra aprobada el 2026-11-12 por USD 15,00. Comercio: Supermercado B. Ref: R1002",
                    "h3": "Nuevo acceso a tu cuenta xxxxxx1920. Ignora correos que hablen de cerrar o bloquear tu cuenta.",
                }
                return {"id": mid, "from": "notificaciones@pichincha.com", "subject": "Notificación", "body_text": bodies[mid]}

        with tempfile.TemporaryDirectory() as tmp:
            store = PersonalSyncStore(Path(tmp) / "hist.sqlite3")
            job = HistoricalSyncJob("user@example.com", store, lambda: "tok", FakeClient(), batch_size=2)
            st = job.run()
            self.assertEqual(st["status"], "completed")
            self.assertEqual(st["found"], 3)
            self.assertEqual(st["processed"], 3)
            self.assertEqual(st["extracted_financial"], 2)
            self.assertEqual(st["notices_discarded"], 1)
            # Re-running skips all 3 already-imported messages (resumable, zero duplicates)
            job2 = HistoricalSyncJob("user@example.com", store, lambda: "tok", FakeClient(), batch_size=2)
            st2 = job2.run()
            self.assertEqual(st2["skipped_existing"], 3)
            self.assertEqual(st2["processed"], 0)
            # Explicit bulk confirmation of pending movements
            pending_ids = [r["id"] for r in store.list_transactions("user@example.com", status="PENDING_REVIEW")]
            bulk = store.bulk_review_transactions("user@example.com", pending_ids, "CONFIRMED")
            self.assertEqual(bulk["updated"], 2)
            analytics = store.dashboard_analytics("user@example.com")
            self.assertEqual(analytics["total_income_cents"], 5000)
            self.assertEqual(analytics["total_expense_cents"], 1500)
            self.assertEqual(analytics["net_flow_cents"], 3500)
            self.assertFalse(analytics["net_flow_is_bank_balance"])


if __name__ == "__main__":
    unittest.main()
