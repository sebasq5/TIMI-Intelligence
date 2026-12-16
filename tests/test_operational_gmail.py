"""P5 Operational Acceptance Tests: Real GoogleGmailClient adapter + AES-GCM Vault + HTTP Cookie Sessions."""
from __future__ import annotations

import base64
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from gmail_integration.client import GoogleGmailClient, HttpResponse, READONLY_SCOPE
from gmail_integration.extractor import extract_from_email
from gmail_integration.oauth import PilotPolicyError
from gmail_integration.sync_store import PersonalSyncStore
from web.app import create_server


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


class TestP0ExtractorCounterexamples(unittest.TestCase):
    def test_all_five_audit_counterexamples_fixed(self) -> None:
        # 1. USD 1,234.56 -> 123456 cents (NOT 100!)
        e1 = extract_from_email(
            "u@example.com", "m1", "notificaciones@pichincha.com",
            "Compra Banco Pichincha",
            "Compra aprobada el 2026-12-10 por USD 1,234.56 en Comercio: Almacen Grande.",
        )
        self.assertEqual(e1.amount_cents, 123456)
        self.assertEqual(e1.verification_status, "PENDING_REVIEW")

        # 2. Invalid date 2026-12-99 -> rejected (tx_date=None, INCOMPLETE)
        e2 = extract_from_email(
            "u@example.com", "m2", "notificaciones@pichincha.com",
            "Compra Banco Pichincha",
            "Compra aprobada el 2026-12-99 por USD 10.00 en Comercio: Tienda.",
        )
        self.assertIsNone(e2.tx_date)
        self.assertEqual(e2.verification_status, "INCOMPLETE")

        # 3. Compra rechazada USD 20.00 -> REJECTED_OPERATION (NOT EXPENSE!)
        e3 = extract_from_email(
            "u@example.com", "m3", "notificaciones@pichincha.com",
            "Compra rechazada Banco Pichincha",
            "Compra rechazada el 2026-12-10 por USD 20.00 en Comercio: Tienda.",
        )
        self.assertEqual(e3.tx_type, "REJECTED_OPERATION")
        self.assertEqual(e3.operation_status, "REJECTED")

        # 4. Saldo USD 500.00. Importe USD 10.00 -> 1000 cents (NOT 50000!)
        e4 = extract_from_email(
            "u@example.com", "m4", "notificaciones@pichincha.com",
            "Compra Banco Pichincha",
            "Saldo USD 500.00. Importe USD 10.00 el 2026-12-10 en Comercio: Cafe.",
        )
        self.assertEqual(e4.amount_cents, 1000)

        # 5. Unverified sender mentioning Pichincha -> QUARANTINE
        e5 = extract_from_email(
            "u@example.com", "m5", "spoof@evil.test",
            "Compra Banco Pichincha",
            "Compra aprobada el 2026-12-10 por USD 15.00 en Comercio: Tienda.",
        )
        self.assertFalse(e5.sender_domain_match)
        self.assertEqual(e5.verification_status, "QUARANTINE")

    def test_greeting_on_empty_personal_table_is_info_not_verified_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = PersonalSyncStore(Path(tmp) / "p.sqlite3")
            ans = st.answer_personal_query("u@example.com", "hola")
            self.assertEqual(ans["status"], "INFO")
            self.assertNotIn("exact_amount_cents", ans)

    def test_atomic_25_message_quota_enforced_across_restarts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "q.sqlite3"
            st1 = PersonalSyncStore(db)
            st1.set_pilot_consent("u@example.com", ["banco_pichincha"], "2026-12-01", "2026-12-31", 25)
            self.assertEqual(st1.reserve_quota("u@example.com", 25), 25)
            # Fresh reopen after restart -> message #26 MUST be rejected!
            st2 = PersonalSyncStore(db)
            with self.assertRaises(PilotPolicyError):
                st2.reserve_quota("u@example.com", 1)


class TestEndToEndOperationalHttpFlow(unittest.TestCase):
    def test_full_oauth_sync_4321_cents_review_delete_and_disconnect(self) -> None:
        revoked_tokens: list[str] = []

        def mock_google_transport(method: str, url: str, headers: dict, data: bytes | None, timeout_s: float) -> HttpResponse:
            if url == "https://oauth2.googleapis.com/token":
                return HttpResponse(200, json.dumps({
                    "access_token": "mock_access_tok_secret_xyz",
                    "refresh_token": "mock_refresh_tok_secret_abc",
                    "expires_in": 3600,
                    "scope": READONLY_SCOPE,
                }).encode("utf-8"))
            if url == "https://oauth2.googleapis.com/revoke":
                revoked_tokens.append((data or b"").decode("utf-8"))
                return HttpResponse(200, b"{}")
            if url == "https://gmail.googleapis.com/gmail/v1/users/me/profile":
                return HttpResponse(200, json.dumps({"emailAddress": "sebas.test@example.com"}).encode("utf-8"))
            if url.startswith("https://gmail.googleapis.com/gmail/v1/users/me/messages?"):
                return HttpResponse(200, json.dumps({"messages": [{"id": "gmsg_4321"}]}).encode("utf-8"))
            if "gmsg_4321" in url:
                body = "Compra aprobada el 2026-12-13 por USD 43.21 en Comercio: Libreria Quito. Ref: REF4321."
                return HttpResponse(200, json.dumps({
                    "id": "gmsg_4321",
                    "payload": {
                        "mimeType": "text/plain",
                        "headers": [
                            {"name": "From", "value": "notificaciones@pichincha.com"},
                            {"name": "Subject", "value": "Notificación de compra Banco Pichincha"},
                        ],
                        "body": {"data": _b64url(body)},
                    },
                }).encode("utf-8"))
            return HttpResponse(404, b"{}")

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "oauth_client.json"
            cfg.write_text(json.dumps({"installed": {"client_id": "cid-517519", "client_secret": "csec"}}), encoding="utf-8")
            client = GoogleGmailClient(transport=mock_google_transport)
            httpd, _ = create_server(Path(tmp) / "op.sqlite3", port=0, oauth_config_path=cfg, gmail_client=client)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"

            class _NoRedir(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None

            opener = urllib.request.build_opener(_NoRedir())

            def req(method: str, path: str, body: dict | None = None, cookie: str | None = None) -> tuple[int, dict, dict]:
                hdrs = {}
                raw = None
                if body is not None:
                    hdrs["Content-Type"] = "application/json"
                    raw = json.dumps(body).encode("utf-8")
                if cookie:
                    hdrs["Cookie"] = cookie
                r = urllib.request.Request(f"{base}{path}", data=raw, headers=hdrs, method=method)
                try:
                    with opener.open(r, timeout=5.0) as resp:
                        b = resp.read()
                        return resp.status, dict(resp.headers), json.loads(b.decode("utf-8")) if b else {}
                except urllib.error.HTTPError as exc:
                    b = exc.read()
                    return exc.code, dict(exc.headers), json.loads(b.decode("utf-8")) if b else {}

            try:
                # 1. Demo session CANNOT access personal route & receives Cache-Control: no-store
                code, hdrs0, _ = req("GET", "/api/personal/status")
                self.assertEqual(code, 403)
                self.assertEqual(hdrs0.get("Cache-Control"), "no-store")

                # 1b. Invalid external redirect_uri rejected
                code, _, _ = req("POST", "/api/personal/oauth/start", {"redirect_uri": "https://evil.example/cb"})
                self.assertEqual(code, 400)

                # 2. Start OAuth -> PKCE URL + state + browser-bound state cookie
                code, st_hdrs, st_d = req("POST", "/api/personal/oauth/start", {})
                self.assertEqual(code, 200)
                self.assertIn("gmail.readonly", st_d["auth_url"])
                st_cookie = st_hdrs.get("Set-Cookie", "").split(";", 1)[0]

                # 2b. Callback WITHOUT browser state cookie MUST fail (400)!
                code, _, _ = req("GET", f"/oauth/callback?state={urllib.parse.quote(st_d['state'])}&code=auth_code_1")
                self.assertEqual(code, 400)

                # 3. OAuth callback -> 303 redirect to /?mode=personal&view=sources + HttpOnly cookie
                code, hdrs, _ = req("GET", f"/oauth/callback?state={urllib.parse.quote(st_d['state'])}&code=auth_code_1", cookie=st_cookie)
                self.assertEqual(code, 303)
                self.assertEqual(hdrs.get("Location"), "/?mode=personal&view=sources")
                set_cookie = hdrs.get("Set-Cookie", "")
                self.assertIn("HttpOnly", set_cookie)
                self.assertIn("SameSite=Lax", set_cookie)
                cookie = set_cookie.split(";", 1)[0]

                # Verify encrypted token file on disk does NOT contain plaintext access_token
                enc_files = list((Path(tmp) / "oauth_tokens").glob("oauth_*.enc.json"))
                self.assertEqual(len(enc_files), 1)
                self.assertNotIn("mock_access_tok_secret_xyz", enc_files[0].read_text(encoding="utf-8"))

                # 4. Explicit pilot consent + sync -> imports 4321 cents ($43.21)
                code, _, _ = req("POST", "/api/personal/consent", {
                    "sources": ["banco_pichincha", "deuna"],
                    "period_start": "2026-12-01",
                    "period_end": "2026-12-31",
                    "batch_limit": 5,
                    "confirmed": True,
                }, cookie=cookie)
                self.assertEqual(code, 200)

                code, _, sync_d = req("POST", "/api/personal/sync", {"batch_limit": 5}, cookie=cookie)
                self.assertEqual(code, 200)
                self.assertEqual(sync_d["inserted"], 1)

                # 5. Before confirming: personal chat reports NO_DATA (never VERIFIED $0!)
                code, _, c1 = req("POST", "/api/personal/chat", {"message": "¿Cuánto gasté este mes?", "ref_date_iso": "2026-12-13"}, cookie=cookie)
                self.assertEqual(c1["status"], "NO_DATA")
                self.assertEqual(c1["pending_count"], 1)

                # 6. Confirm transaction -> personal chat reports EXACTLY 4321 cents!
                code, _, ps = req("GET", "/api/personal/status", cookie=cookie)
                tx_id = ps["transactions"][0]["id"]
                code, _, rev = req("POST", "/api/personal/review", {"tx_id": tx_id, "decision": "CONFIRMED"}, cookie=cookie)
                self.assertTrue(rev["updated"])

                code, _, c2 = req("POST", "/api/personal/chat", {"message": "¿Cuánto gasté este mes?", "ref_date_iso": "2026-12-13"}, cookie=cookie)
                self.assertEqual(c2["exact_amount_cents"], 4321)

                # 7. Delete imported data -> back to 0
                code, _, dl = req("POST", "/api/personal/delete_data", {"confirmed": True}, cookie=cookie)
                self.assertEqual(dl["deleted"], 1)

                # 8. Disconnect -> remote revocation called & cookie invalidated
                code, _, disc = req("POST", "/api/personal/disconnect", {}, cookie=cookie)
                self.assertTrue(disc["remote_revoked"])
                self.assertEqual(len(revoked_tokens), 1)
                code, _, _ = req("GET", "/api/personal/status", cookie=cookie)
                self.assertEqual(code, 403)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
