"""Unit tests for v1.1.0 privacy egress guard, atomic cost guard, and persistent memory store."""
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from resources.cost_guard import BudgetExceededError, CostGuard, estimate_cost_usd
from security.egress_guard import inspect_and_sanitize_egress
from storage.personal_memory import PersonalMemoryStore


class TestV110GuardsAndMemory(unittest.TestCase):
    def test_egress_guard_blocks_secrets_and_minimizes_private_data(self):
        # Blocks API keys, OAuth tokens, and raw PDFs
        for bad in (
            {"q": "sk-1234567890abcdef123456"},
            {"q": "Bearer ya29.a0AfH6SMC_fake_token_value"},
            {"q": "%PDF-1.4 binary"},
        ):
            dec = inspect_and_sanitize_egress(bad, external_financial_data_allowed=False)
            self.assertFalse(dec.allowed)

        # Minimizes emails, account numbers, and strips private tool result figures
        payload = {
            "solicitud": "Revisa cuenta 2211009988 de ana@example.com",
            "observaciones": [{"ref": 1, "resultado": {"total_expense_cents": 99900, "merchant": "Secret Store"}}],
        }
        dec = inspect_and_sanitize_egress(payload, external_financial_data_allowed=False)
        self.assertTrue(dec.allowed)
        san = dec.sanitized_payload
        self.assertNotIn("2211009988", san["solicitud"])
        self.assertNotIn("ana@example.com", san["solicitud"])
        self.assertNotIn("99900", str(san["observaciones"]))
        self.assertEqual(san["observaciones"][0]["resultado"]["estado"], "observacion_verificada_local")

    def test_cost_guard_enforces_daily_budget_and_emergency_stop(self):
        self.assertEqual(estimate_cost_usd("deepseek-flash", 1_000_000, 0, 0), Decimal("0.300000"))
        with tempfile.TemporaryDirectory() as tmp:
            cg = CostGuard(Path(tmp) / "cost.sqlite3", daily_budget_usd=Decimal("0.01"), monthly_budget_usd=Decimal("1.00"))
            cg.check_and_reserve(Decimal("0.005"))
            cg.record_usage("ana", "c1", "deepseek", "deepseek-flash", 20_000, 0, 5_000)
            with self.assertRaises(BudgetExceededError):
                cg.check_and_reserve(Decimal("0.005"))
            cg2 = CostGuard(Path(tmp) / "cost2.sqlite3", daily_budget_usd=Decimal("5.00"))
            cg2.set_emergency_stop(True)
            with self.assertRaises(BudgetExceededError):
                cg2.check_and_reserve()

    def test_personal_memory_store_isolates_owners_and_clears(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = PersonalMemoryStore(Path(tmp) / "mem.sqlite3")
            mem.record_turn("ana", "s1", {"solicitud": "gastos octubre"})
            mem.set_long_term("ana", "preference", "currency", "USD", "user_explicit")
            self.assertEqual(len(mem.recent_turns("ana", "s1")), 1)
            self.assertEqual(mem.recent_turns("luis", "s1"), [])
            self.assertEqual(len(mem.list_long_term("ana")), 1)
            self.assertEqual(mem.clear_owner_memory("ana"), 2)
            self.assertEqual(mem.recent_turns("ana", "s1"), [])


if __name__ == "__main__":
    unittest.main()
