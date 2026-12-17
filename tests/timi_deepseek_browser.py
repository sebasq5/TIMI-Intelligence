"""Opt-in browser verification with synthetic data and the real DeepSeek provider.

Requires existing provider configuration and consumes the existing API budget.
The ledger and user identity are temporary; financial-data egress must be disabled.
"""
import datetime as dt
import json
import tempfile
import threading
from pathlib import Path
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright, expect
from web.app import create_server
from agent.providers import ProviderFactory
from resources.cost_guard import CostGuard
from gmail_integration.extractor import extract_from_email

def run():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        server,state=create_server(Path(tmp)/'demo.sqlite3',port=0);owner='synthetic@example.com';now=dt.datetime.now(ZoneInfo('America/Guayaquil')).date()
        item=extract_from_email(owner,'1','notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el {now} por USD 7.00 en Comercio: Tienda.')
        state.sync_store.ingest_extracted([item]);state.sync_store.review_transaction(owner,1,'CONFIRMED');state.sync_store.set_category(owner,1,'alimentacion')
        state.ui.save(owner,'profile',{'done':True});guard=CostGuard('data/api_cost_guard.sqlite3');state.personal_agent.provider,state.personal_agent.fallback=ProviderFactory.build(guard);assert state.personal_agent.provider.name=='deepseek' and not state.personal_agent.provider.external_financial_data_allowed;print('BEFORE',guard.usage_summary(),flush=True);threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}'
        browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
        try:
            ctx=browser.new_context(viewport={'width':375,'height':850});ctx.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url}]);page=ctx.new_page();page.set_default_timeout(90000);page.goto(url+'/#assistant');page.wait_for_selector('#chatInput:enabled')
            def send(q):
                n=page.locator('.reply').count();page.fill('#chatInput',q);page.click('#chatSendBtn');expect(page.locator('.reply')).to_have_count(n+1);page.wait_for_selector('#chatSendBtn:has-text("Enviar")')
            send('¿En qué gasto más?');expect(page.locator('.reply').last).to_contain_text('período');expect(page.locator('.reply').last.get_by_role('button',name='Este mes')).to_be_visible()
            page.reload();page.wait_for_selector('#chatInput:enabled');page.locator('.reply').last.get_by_role('button',name='Este mes').click();expect(page.locator('.reply').last).to_contain_text('Alimentación');page.wait_for_selector('#chatSendBtn:has-text("Enviar")')
            send('¿Cuánto gasto en comida?');expect(page.locator('.reply').last.get_by_role('button',name='Esta semana')).to_be_visible();page.locator('.reply').last.get_by_role('button',name='Esta semana').click();expect(page.locator('.reply').last).to_contain_text('7,00');page.wait_for_selector('#chatSendBtn:has-text("Enviar")')
            send('¿Cómo puedo ahorrar?');expect(page.locator('.reply').last.get_by_role('button',name='Ambos')).to_be_visible();page.locator('.reply').last.get_by_role('button',name='Ambos').click();page.wait_for_selector('#chatSendBtn:has-text("Enviar")');assert not page.locator('.reply').last.get_by_role('button',name='Ambos').count()
            send('¿Cuánto gasté en comida este mes?');expect(page.locator('.reply').last).to_contain_text('7,00');assert not page.locator('.reply').last.get_by_role('button',name='Este mes').count()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            print('PASS · opciones, recarga, respuestas cortas, continuidad y móvil');print('AFTER',guard.usage_summary(),flush=True)
        finally:browser.close();server.shutdown();server.server_close()

if __name__=='__main__':run()
