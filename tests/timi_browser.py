"""Run with python -m tests.timi_browser. All financial fixtures are temporary."""
import datetime as dt
import re
import tempfile
import threading
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright, expect
from gmail_integration.extractor import extract_from_email
from web.app import create_server


def run():
    shots = Path(tempfile.mkdtemp(prefix="timi-qa-"))
    print(shots, flush=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        server, state = create_server(Path(tmp)/"demo.sqlite3", port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:%s" % server.server_port
        owner = "qa@example.com"
        today = dt.datetime.now(ZoneInfo("America/Guayaquil")).date()
        for i, (name, value) in enumerate([("Libreria",43), ("Supermercado",65), ("Taxi",8), ("Taxi",8)]):
            day = today - dt.timedelta(days=min(i,2))
            tx = extract_from_email(owner, str(i), "notificaciones@pichincha.com", "Compra aprobada",
                f"Compra aprobada el {day} por USD {value}.21 en Comercio: {name}.")
            state.sync_store.ingest_extracted([tx])
            if i < 2:
                state.sync_store.review_transaction(owner, i+1, "CONFIRMED")
                state.sync_store.set_category(owner, i+1, ["Educación", "Alimentación"][i])
        browser = pw.chromium.launch(executable_path="/bin/google-chrome",args=["--no-sandbox"])
        errors=[]
        for width in (1360,375):
            for theme in ("light","dark"):
                ctx=browser.new_context(viewport={"width":width,"height":850},reduced_motion="reduce")
                ctx.add_cookies([dict(name="finex_personal_sid",value=state.issue_personal_cookie_session(owner),url=url,httpOnly=True)])
                page=ctx.new_page()
                page.set_default_timeout(5000)
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.add_init_script(f"localStorage.timi_theme='{theme}'")
                page.goto(url)
                if not state.ui.read(owner).get("profile"):
                    page.wait_for_selector("dialog[open]")
                    page.screenshot(path=shots/"welcome.png")
                    page.fill("dialog input","Valeria")
                    page.click("text=Continuar")
                    page.get_by_text("Controlar gastos",exact=True).click()
                    page.reload()
                    page.wait_for_selector("dialog input:checked")
                    for _ in range(3):
                        page.click("text=Continuar")
                    page.click("text=Empezar")
                page.wait_for_selector("#net")
                assert "108" in page.inner_text("#kpiExpenses")
                expect(page.locator("#net")).to_have_class(re.compile(r"negative"))
                assert page.locator("#net").evaluate("el => getComputedStyle(el).color") == "rgb(255, 156, 156)"
                expect(page.locator("#kpiExpenses")).to_have_text("$108,42")
                page.get_by_label("Período", exact=True).select_option(today.strftime("%Y-%m"))
                expect(page.get_by_text("Período consultado del " + today.replace(day=1).strftime("%d/%m/%Y") + " al " + today.strftime("%d/%m/%Y"), exact=False)).to_be_visible()
                page.get_by_label("Período", exact=True).select_option("all")
                for lab in (False,True):
                    if lab:
                        page.goto(url+"/lab")
                        page.click("#welcomeExploreBtn")
                        expect(page.locator("#kpiIncome")).not_to_have_text("—")
                    for button in page.locator("nav [data-view]").all():
                        v=button.get_attribute("data-view")
                        if not lab and width<800:
                            page.click("#menu")
                        button.click()
                        page.wait_for_timeout(65)
                        if not lab and v=="review":
                            page.get_by_role("searchbox").fill("Taxi")
                            expect(page.locator(".entry")).to_have_count(2)
                            page.get_by_role("searchbox").fill("")
                            page.get_by_label("Estado",exact=True).select_option("DUPLICATE_CANDIDATE")
                            expect(page.locator(".entry")).to_have_count(1)
                            page.get_by_label("Estado",exact=True).select_option("")
                        if lab:
                            assert page.locator("#view-"+v).is_visible()
                        else:
                            assert not re.search(r'FINEX|oauth|gmail\.readonly|deepseek|ollama|\bLLM\b|\bAPI\b|PENDING_REVIEW|CONFIRMED|_CANDIDATE',page.inner_text("body"),re.I)
                        extra=page.evaluate("document.documentElement.scrollWidth-innerWidth")
                        if extra: errors.append((width,v,extra))
                        page.screenshot(path=shots/f'{width}-{theme}-{int(lab)}-{v}.png',full_page=True)
                    if not lab:
                        if width<800: page.click("#menu")
                        page.click('[data-view="assistant"]')
                        page.fill("#chatInput","¿Cuánto gasté este mes?")
                        page.click("#chatSendBtn")
                        page.wait_for_selector(".reply .subtotal")
                        page.wait_for_selector("#chatSendBtn:has-text('Enviar')")
                        page.reload()
                        page.wait_for_selector(".reply")
                        page.get_by_text("Regenerar",exact=True).last.click()
                        expect(page.locator(".reply")).to_have_count(2)
                        page.wait_for_selector("#chatSendBtn:has-text('Enviar')")
                        assert page.evaluate("""() => {
                            const md = markdown('# Título\\n**seguro**\\n- ejemplo\\n|A|B|\\n|---|---|\\n|1|2|\\n<img src=x>');
                            return !!(md.querySelector('table') && md.querySelector('li') &&
                            md.querySelector('strong') && md.querySelector('h3') && !md.querySelector('img'))
                        }""")
                        page.get_by_text("＋ Nueva conversación").click()
                        page.wait_for_selector(".reply",state="detached")
                        if width>800:
                            page.click("#menu")
                            assert page.locator("#rail").bounding_box()["width"] < 100
                            page.click("#menu")
                        page.route("**/api/personal/chat",lambda route:route.abort())
                        page.fill("#chatInput","¿Cuánto gasté?")
                        page.evaluate("""() => {document.querySelector('#chatSendBtn').click();
                            document.querySelector('#chatSendBtn').click()}""")
                        expect(page.locator("#chatInput")).to_be_enabled()
                        page.unroute("**/api/personal/chat")
                    else:
                        page.click('[data-view="assistant"]')
                        page.fill("#chatInput","Hola")
                        page.click("#chatSendBtn")
                        expect(page.locator("#chatMessages")).to_contain_text("Hola")
                ctx.close()
        browser.close()
        server.shutdown()
        server.server_close()
        assert not errors,errors
        print("OK",len(list(shots.glob("*.png"))))

if __name__=="__main__":
    run()
