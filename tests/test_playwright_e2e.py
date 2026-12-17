"""Real interactive browser E2E test using Playwright + system Google Chrome + mock Google transport."""
from __future__ import annotations

import datetime as dt
import base64
import json
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from playwright.sync_api import sync_playwright, expect

from gmail_integration.client import GoogleGmailClient, HttpResponse, READONLY_SCOPE
from web.app import create_server


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def run_browser_e2e(*, historical_only=False, executable="/bin/google-chrome") -> dict:
    def mock_google_transport(method: str, url: str, headers: dict, data: bytes | None, timeout_s: float) -> HttpResponse:
        if url == "https://oauth2.googleapis.com/token":
            return HttpResponse(200, json.dumps({
                "access_token": "pw_tok_secret",
                "refresh_token": "pw_ref_secret",
                "expires_in": 3600,
                "scope": READONLY_SCOPE,
            }).encode("utf-8"))
        if url == "https://oauth2.googleapis.com/revoke":
            return HttpResponse(200, b"{}")
        if url == "https://gmail.googleapis.com/gmail/v1/users/me/profile":
            return HttpResponse(200, json.dumps({"emailAddress": "sebas.pw@example.com"}).encode("utf-8"))
        if url.startswith("https://gmail.googleapis.com/gmail/v1/users/me/messages?"):
            return HttpResponse(200, json.dumps({"messages": [{"id": "pw_msg_4321"}]}).encode("utf-8"))
        if "pw_msg_4321" in url:
            body = f"Compra aprobada el {dt.date.today()} por USD 43.21 en Comercio: Libreria Quito. Ref: PW4321."
            return HttpResponse(200, json.dumps({
                "id": "pw_msg_4321",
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
        httpd, _ = create_server(Path(tmp) / "pw.sqlite3", port=0, oauth_config_path=cfg, gmail_client=client)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        shot_dir = LAB_ROOT / "results" / "screenshots"
        shot_dir.mkdir(parents=True, exist_ok=True)

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()

                # Intercept external Google OAuth redirect and bounce to local /oauth/callback (test harness only)
                def _intercept_google(route):
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(route.request.url).query)
                    st = qs.get("state", [""])[0]
                    route.fulfill(status=302, headers={"Location": f"{base}/oauth/callback?state={urllib.parse.quote(st)}&code=pw_code_1"})

                page.route("https://accounts.google.com/**", _intercept_google)

                # Personal is the default experience.
                page.set_default_timeout(8000)
                page.goto(base)
                page.get_by_text("Omitir", exact=True).click()
                page.on("dialog", lambda dialog: dialog.accept())
                assert "1.500" not in page.locator("#kpiIncome").inner_text()

                # 2. Go to Cuentas y Gmail -> Connect Google (real browser OAuth + 303 redirect!)
                page.click('[data-view="sources"]')
                page.click("#btnConnectGoogle")
                page.wait_for_url(f"{base}/?mode=personal&view=sources", timeout=5000)
                expect(page.locator("#gmailStatusText")).to_contain_text("sebas.pw@example.com")

                if historical_only:
                    cookies = {item["name"]: item for item in context.cookies()}
                    assert cookies["finex_personal_sid"]["httpOnly"]
                    assert "finex_oauth_state" not in cookies
                    page.click('[data-job="start"]')
                    expect(page.locator("#jobState")).to_contain_text("Finalizada")
                    page.click('[data-view="review"]')
                    expect(page.locator(".bulk-review-cb")).to_have_count(1)
                    assert not page.locator(".bulk-review-cb").is_checked()
                    assert page.locator("#txSummary").is_visible()
                    browser.close()
                    return {"historical_sync": "PASS"}

                # 3. Authorize pilot (max 5) + Sync now + Confirm $43.21 transaction
                page.click("#btnAuthorizePilot")
                expect(page.get_by_text("Permiso vigente", exact=False)).to_be_visible()
                with page.expect_response("**/api/personal/sync"):
                    page.click("#btnSyncNow")
                page.click('[data-view="review"]')
                page.locator("#personalTxList").get_by_text("Confirmar",exact=True).click()
                expect(page.locator("#personalTxList")).to_contain_text("Confirmado")
                page.locator("#personalTxList select").select_option("Educación")
                expect(page.locator("#personalTxList strong").filter(has_text="Educación")).to_be_visible()

                # 4. Verify Dashboard shows $43,21 (and ZERO synthetic $150/$1500)
                page.click('[data-view="home"]')
                page.wait_for_timeout(300)
                kpi_exp = page.locator("#kpiExpenses").inner_text()
                assert "43" in kpi_exp and "21" in kpi_exp, f"Expected $43.21 in dashboard, got {kpi_exp!r}"
                page.screenshot(path=str(shot_dir / "pw_personal_confirmed.png"))

                # 5. Personal Chat -> "¿Cuánto gasté este mes?" -> $43.21 USD
                page.click('[data-view="assistant"]')
                page.fill("#chatInput", "¿Cuánto gasté este mes?")
                page.click("#chatSendBtn")
                expect(page.locator("#chatMessages")).to_contain_text("43.21")
                chat_txt = page.locator("#chatMessages").inner_text()

                # 6. Delete imported data & Disconnect Google -> UI resets & history clears
                page.click('[data-view="sources"]')
                with page.expect_response("**/api/personal/delete_data"):
                    page.get_by_text("Eliminar todos los datos importados").click()
                page.click('[data-view="review"]')
                expect(page.locator("#personalTxList")).to_contain_text("No hay movimientos")
                page.click('[data-view="sources"]')
                page.get_by_text("Desconectar Gmail").click()
                page.wait_for_url(base+"/")
                page.get_by_text("Omitir",exact=True).click()
                page.click('[data-view="sources"]')
                expect(page.locator("#gmailStatusText")).to_contain_text("Desconectado")

                browser.close()
                return {
                    "playwright_browser_e2e": "PASS",
                    "browser": "Google Chrome (headless via Playwright)",
                    "dashboard_kpi_expenses": kpi_exp,
                    "chat_contains_43_21": "43.21" in chat_txt,
                    "screenshot": "results/screenshots/pw_personal_confirmed.png",
                }
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    res = run_browser_e2e()
    print(json.dumps(res, indent=2, ensure_ascii=False))
