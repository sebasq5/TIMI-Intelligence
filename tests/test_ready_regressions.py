"""Audit closure regressions for FINEX-Personal-Ready (§1–§5)."""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from contracts.types import ContractError
from gmail_integration.extractor import extract_from_email
from gmail_integration.oauth import PilotPolicyError
from gmail_integration.sync_store import PersonalSyncStore, build_gmail_search_query


class TestReadyAuditRegressions(unittest.TestCase):
    def test_ecuadorian_format_and_pending_operation_and_quarantine_review_block(self) -> None:
        # 1. USD 1.234,56 -> 123456 cents
        e_ec = extract_from_email(
            "u@example.com", "ec1", "notificaciones@pichincha.com",
            "Compra aprobada Banco Pichincha",
            "Compra aprobada el 2026-12-10 por USD 1.234,56 en Comercio: Almacen Ecuador.",
        )
        self.assertEqual(e_ec.amount_cents, 123456)

        # 2. Compra pendiente $20 -> PENDING_OPERATION, NOT EXPENSE
        e_pend = extract_from_email(
            "u@example.com", "p1", "notificaciones@pichincha.com",
            "Compra pendiente Banco Pichincha",
            "Compra pendiente el 2026-12-10 por USD 20.00 en Comercio: Tienda.",
        )
        self.assertEqual(e_pend.tx_type, "PENDING_OPERATION")
        self.assertEqual(e_pend.operation_status, "PENDING")

        # 3. QUARANTINE and PENDING_OPERATION cannot be directly CONFIRMED
        e_quar = extract_from_email(
            "u@example.com", "q1", "spoof@other.test",
            "Compra aprobada Banco Pichincha",
            "Compra aprobada el 2026-12-10 por USD 15.00 en Comercio: Tienda.",
        )
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "perm.sqlite3"
            st = PersonalSyncStore(db)
            # Verify 0600 file permissions on personal SQLite DB!
            mode = stat.S_IMODE(os.stat(db).st_mode)
            self.assertEqual(mode, 0o600)

            st.ingest_extracted([e_pend, e_quar])
            for row in st.list_transactions("u@example.com"):
                # Cannot jump directly to CONFIRMED or launder via PENDING_REVIEW
                for bad_dec in ("CONFIRMED", "PENDING_REVIEW"):
                    with self.assertRaises(ValueError):
                        st.review_transaction("u@example.com", row["id"], bad_dec)
                # Even after REJECTED, cannot launder back to PENDING_REVIEW
                st.review_transaction("u@example.com", row["id"], "REJECTED")
                with self.assertRaises(ValueError):
                    st.review_transaction("u@example.com", row["id"], "PENDING_REVIEW")

    def test_strict_consent_source_query_and_personal_periods(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = PersonalSyncStore(Path(tmp) / "p.sqlite3")
            # Invalid source rejected
            with self.assertRaises(PilotPolicyError):
                st.set_pilot_consent("u@example.com", ["otro_banco"], "2026-12-01", "2026-12-31", 5)
            # Invalid date rejected
            with self.assertRaises(ContractError):
                st.set_pilot_consent("u@example.com", ["banco_pichincha"], "2026-12-99", "2026-12-31", 5)

            # Gmail search query strictly includes approved sender domains
            q = build_gmail_search_query(["banco_pichincha"], "2026-12-01", "2026-12-31")
            self.assertIn("from:(pichincha.com OR bancopichincha.com)", q)
            self.assertNotIn("deuna", q)

            # Distinct periods (hoy vs noviembre 2026) return distinct totals, and empty -> NO_DATA
            e_nov = extract_from_email(
                "u@example.com", "m_nov", "notificaciones@pichincha.com",
                "Compra aprobada",
                "Compra aprobada el 2026-11-15 por USD 50.00 en Comercio: Supermaxi.",
            )
            e_dec = extract_from_email(
                "u@example.com", "m_dec", "notificaciones@pichincha.com",
                "Compra aprobada",
                "Compra aprobada el 2026-12-13 por USD 43.21 en Comercio: Libreria.",
            )
            st.ingest_extracted([e_nov, e_dec])
            for row in st.list_transactions("u@example.com"):
                st.review_transaction("u@example.com", row["id"], "CONFIRMED")

            q_hoy = st.answer_personal_query("u@example.com", "¿Cuánto gasté hoy?", "2026-12-13")
            q_nov = st.answer_personal_query("u@example.com", "¿Cuánto gasté en noviembre de 2026?", "2026-12-13")
            q_ayer = st.answer_personal_query("u@example.com", "¿Cuánto gasté ayer?", "2026-12-13")
            self.assertEqual(q_hoy["exact_amount_cents"], 4321)
            self.assertEqual(q_nov["exact_amount_cents"], 5000)
            self.assertEqual(q_ayer["status"], "NO_DATA")

            # Unsupported queries return OUT_OF_SCOPE / CLARIFICATION_REQUIRED (never VERIFIED!)
            q_bank = st.answer_personal_query("u@example.com", "¿Cuál es mi saldo bancario?", "2026-12-13")
            self.assertEqual(q_bank["status"], "OUT_OF_SCOPE")
            q_alq = st.answer_personal_query("u@example.com", "¿Cuánto gasté en alquiler este mes?", "2026-12-13")
            self.assertEqual(q_alq["status"], "CLARIFICATION_REQUIRED")
            q_nov_no_yr = st.answer_personal_query("u@example.com", "¿Cuánto gasté en noviembre?", "2026-12-13")
            self.assertEqual(q_nov_no_yr["status"], "CLARIFICATION_REQUIRED")

            # Deleting transactions does NOT reset cumulative quota
            st.set_pilot_consent("u@example.com", ["banco_pichincha"], "2026-12-01", "2026-12-31", 5)
            st.reserve_quota("u@example.com", 3)
            st.delete_all_owner_data("u@example.com")
            self.assertEqual(st.get_quota_and_consent("u@example.com")["used_messages"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
