import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from gmail_integration.extractor import ExtractedTransaction
from gmail_integration.sync_store import PersonalSyncStore


class GmailSyntheticFilters(unittest.TestCase):
    def test_duplicate_candidates_do_not_cross_currency_or_distinct_same_source_refs(self):
        with tempfile.TemporaryDirectory() as path:
            store = PersonalSyncStore(Path(path)/"fixture.sqlite3")
            first = self.fixture()
            counter = store.ingest_extracted([first,replace(first,gmail_msg_id="two",currency="EUR"),
                replace(first,gmail_msg_id="three",reference="synthetic-B"),
                replace(first,gmail_msg_id="four")])
            self.assertEqual(counter["duplicates_flagged"],1)
            self.assertEqual(store.ingest_extracted([first])["skipped_idempotent"],1)

    def test_top_merchant_respects_month_and_category(self):
        with tempfile.TemporaryDirectory() as path:
            store = PersonalSyncStore(Path(path)/"fixture.sqlite3")
            first = self.fixture()
            store.ingest_extracted([first,replace(first,gmail_msg_id="old",tx_date="2026-11-10",amount_cents=9900,merchant="Anterior"),
                replace(first,gmail_msg_id="different",category="transporte",amount_cents=5000,merchant="Transporte")])
            for row in store.list_transactions(first.owner_id):
                store.review_transaction(first.owner_id,row["id"],"CONFIRMED")
            result = store.answer_personal_query(first.owner_id,"¿En qué comercio gasté más en alimentación este mes?","2026-12-13")
            self.assertEqual((result["merchant"],result["exact_amount_cents"],result["category"]),("Sintético",1234,"alimentacion"))

    @staticmethod
    def fixture():
        return ExtractedTransaction("one","synthetic-owner","2026-12-10",1234,"USD","Sintético","deuna","EXPENSE",
            "APPROVED",True,"synthetic-A","alimentacion","0"*64,False,"PENDING_REVIEW")
