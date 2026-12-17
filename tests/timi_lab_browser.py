"""Exercise the academic agent and tool trace with only inference stubbed."""
import json
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from web.app import create_server


def run():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        server, state = create_server(Path(tmp) / "test.sqlite3", port=0)
        seen = []

        def infer(prompt, text, today, history, trace, remaining):
            seen.append(prompt)
            call = {"name": "consultar_saldo", "arguments": {"fecha": "2026-12-13"}}
            decision = dict(action="finish" if trace else "execute", missing=[],
                            calls=[] if trace else [call], refs=[1] if trace else [])
            return {"message": {"content": json.dumps(decision)}, "done_reason": "stop"}

        state.academic_agent._infer = infer
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = pw.chromium.launch(executable_path="/bin/google-chrome", args=["--no-sandbox"])
            page = browser.new_page()
            page.set_default_timeout(7000)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.get_by_text("Omitir",exact=True).click()
            page.click('[data-view="settings"]')
            page.click("summary")
            page.click('a[href="/lab"]')
            page.click("#welcomeExploreBtn")
            for prompt in ("P00", "P01"):
                page.click('[data-view="demo-config"]')
                page.select_option("#modeSelect","academic")
                page.select_option("#promptChoice",prompt)
                page.click('[data-view="assistant"]')
                page.fill("#chatInput","Consulta mi saldo al 2026-12-13.")
                with page.expect_response("**/api/academic/run") as response:
                    page.click("#chatSendBtn")
                assert response.value.ok
                expect(page.locator("#agentState")).to_contain_text("iteraciones")
                expect(page.locator("#agentTrace")).to_contain_text("saldo_contable_centavos")
                assert seen[-1] == prompt
            page.click('[data-view="review"]')
            page.click('[data-evidence="add_conflict"]')
            page.click('[data-view="security-lab"]')
            page.click('[data-sec="prompt_injection"]')
            expect(page.locator("#secResultBox")).not_to_be_empty()
            page.click('a[href="/"]')
            expect(page.locator("#kpiExpenses")).to_have_text("—")
            browser.close()
            print("Timi Lab OK", seen)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    run()
