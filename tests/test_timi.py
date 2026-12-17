import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from gmail_integration.extractor import extract_from_email
from web.app import create_server
from web.personal_ui import PersonalUI, statement_accounts


class PersonalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        server, self.state = create_server(self.root / "demo.sqlite3", port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.owner = "test@example.com"
        self.cookie = self.state.issue_personal_cookie_session(self.owner)

    def request(self, path, body=None, cookie=None):
        req = urllib.request.Request(
            self.url + "/api/personal/" + path,
            None if body is None else json.dumps(body).encode(),
            {"Content-Type": "application/json", "Cookie": "finex_personal_sid=" + (cookie or self.cookie)},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status,json.load(response)
        except urllib.error.HTTPError as err:
            return err.code,json.load(err)

    def test_demo_and_other_accounts_cannot_read_or_write_profile(self):
        payload = {"key":"profile","value":{"name":"Valeria"}}
        self.assertEqual(self.request("ui",payload,"web_sess_ana")[0],403)
        self.assertEqual(self.request("ui",payload)[0],200)
        self.assertEqual(self.request("status")[1]["ui"]["profile"],payload["value"])
        other = self.state.issue_personal_cookie_session("other@example.com")
        self.assertEqual(self.request("status",cookie=other)[1]["ui"],{})
        self.assertEqual(self.request("ui",{"key":"history","value":{"threads":"bad"}})[0],400)

    def test_category_requires_confirmation_and_ownership(self):
        st=self.state.sync_store
        st.ingest_extracted([extract_from_email(self.owner,"message","notificaciones@pichincha.com",
            "Compra aprobada","Compra aprobada el 2026-12-13 por USD 43.21 en Comercio: Libreria.")])
        before=st.list_transactions(self.owner)[0]
        payload={"tx_id":before["id"],"category":"Educación"}
        self.assertEqual(self.request("category",payload)[0],400)
        payload["confirmed"]=True
        other=self.state.issue_personal_cookie_session("other@example.com")
        self.assertEqual(self.request("category",payload,other)[0],404)
        self.assertEqual(before,st.list_transactions(self.owner)[0])
        self.assertEqual(self.request("category",payload)[0],200)
        self.assertEqual(dict(before,category="Educación"),st.list_transactions(self.owner)[0])

    def test_upgrade_creates_private_backup(self):
        path=self.root/"preferences.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE legacy(id INTEGER)")
        ui=PersonalUI(path)
        ui.save(self.owner,"history",{})
        self.assertEqual(PersonalUI(path).read(self.owner),{"history":{}})
        backup=path.with_suffix(".v0.bak")
        self.assertEqual(backup.stat().st_mode & 0o777,0o600)
        with sqlite3.connect(backup) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM legacy").fetchone()[0],0)

    def test_statement_account_is_owner_scoped(self):
        path=self.root/"statements.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE statement_movements(id,masked_account,owner_id)")
            db.execute("INSERT INTO statement_movements VALUES(1,'***0001',?)",(self.owner,))
        rows=[{"id":"pdf:1"},{"id":"gmail:1"}]
        enriched=statement_accounts(path,self.owner,rows)
        self.assertEqual(enriched[0]["account"],"***0001")
        self.assertIsNone(enriched[1]["account"])
        self.assertIsNone(statement_accounts(path,"someone",rows)[0]["account"])
