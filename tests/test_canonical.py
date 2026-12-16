from unittest import TestCase
from copy import deepcopy
from tempfile import TemporaryDirectory
from pathlib import Path
from finance.canonical import audit, read_ledger
from finance.personal_intelligence import PersonalFinancialIntelligence
from benchmarks.v110_acceptance import _seed_synthetic_db
import sqlite3


class CanonicalTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "fixture.sqlite3"
        _seed_synthetic_db(self.db)
        self.engine = PersonalFinancialIntelligence(self.db)
        self.owner = "owner_demo"

    def test_detect_corruption(self):
        view = read_ledger(self.db, self.owner, "2026-09-16", "2026-12-16")
        snap = self.engine.snapshot(self.owner)
        f = snap["facts"]
        u = snap["provisional_and_uncertainty"]
        self.assertFalse(audit(view, f, u))
        for field in ("net_flow_cents", "total_expense_cents", "total_income_cents"):
            corrupted = dict(f)
            corrupted[field] += 1
            self.assertTrue(audit(view, corrupted, u))
        for field in (
            "income_interval_cents",
            "expense_interval_cents",
            "net_interval_cents",
        ):
            self.assertTrue(audit(view, f, {**u, field: [10, 0]}))
        bad = deepcopy(f)
        bad["by_month"]["2026-11"]["expense_cents"] += 1
        self.assertTrue(audit(view, bad, u))
        bad = deepcopy(f)
        bad["top_expense_categories"][0]["amount_cents"] -= 1
        self.assertTrue(audit(view, bad, u))
        view["records"].append(view["records"][0])
        self.assertIn("duplicate", [e[0] for e in audit(view, f, u)])

    def test_date_isolation(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE imported_transactions SET tx_date=NULL")
        snap = self.engine.snapshot(self.owner, "2026-11-01", "2026-11-30")
        self.assertEqual(snap["provisional_and_uncertainty"]["uncertain_dates"], 1)
        self.assertEqual(set(snap["facts"]["by_month"]), {"2026-11"})
        self.assertEqual(snap["facts"]["total_expense_cents"], 7000)
        self.assertFalse(self.engine.snapshot("another")["records"])
