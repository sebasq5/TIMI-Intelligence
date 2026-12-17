"""Browser demonstration using only synthetic data and a simulated planner."""
import datetime as dt
import json
import sqlite3
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright, expect
from gmail_integration.extractor import extract_from_email
from web.app import create_server

class Planner:
    name='simulado'
    model='simulado'
    def chat_decision(self, **kwargs):
        assert set(kwargs['user_payload']) == {'solicitud','contexto'}
        assert '2.50' not in json.dumps(kwargs['user_payload'])
        return SimpleNamespace(content=json.dumps({'action':'execute','calls':[{'name':'patrones_habitos','arguments':{}}]}),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)

def run():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        server,state=create_server(Path(tmp)/'demo.sqlite3',port=0)
        owner='synthetic@example.com'; today=dt.datetime.now(ZoneInfo('America/Guayaquil')).date()
        for i in range(8):
            day=today-dt.timedelta(days=i+1); name='Puesto' if i<3 else 'Mercado'; amount='2.50' if i<3 else '20.00'
            item=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el {day} por USD {amount} en Comercio: {name}.')
            state.sync_store.ingest_extracted([item]); state.sync_store.review_transaction(owner,i+1,'CONFIRMED')
        state.ui.save(owner,'profile',{'done':True});state.personal_agent.provider=Planner()
        db=sqlite3.connect(state.sync_store.db_path);before=db.execute('select * from imported_transactions order by id').fetchall();db.close()
        threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}'
        browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
        try:
            context=browser.new_context(viewport={'width':375,'height':850},reduced_motion='reduce')
            context.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url}]);page=context.new_page();page.set_default_timeout(8000)
            page.goto(url);page.wait_for_selector('#kpiExpenses');page.click('#menu');page.click('[data-view=analysis]')
            expect(page.get_by_text('Aún no tengo horas de operación identificadas con fecha y zona horaria.',exact=False)).to_be_visible()
            target=page.locator('.panel').filter(has=page.get_by_role('heading',name='PUESTO',exact=True));expect(target).to_have_count(1)
            dialogs=iter(['Alimentación','Almuerzos','yes'])
            def accept(dialog):
                reply=next(dialogs)
                if dialog.type=='prompt':dialog.accept(reply)
                else:dialog.accept()
            page.on('dialog',accept);target.get_by_role('button',name='Confirmar etiqueta').click();expect(page.get_by_text('Etiquetas que me enseñaste',exact=True)).to_be_visible()
            page.reload();page.wait_for_selector('#kpiExpenses');expect(page.get_by_text('Etiquetas que me enseñaste',exact=True)).to_be_visible()
            target=page.locator('.panel').filter(has=page.get_by_role('heading',name='PUESTO',exact=True))
            dialogs=iter(['Transporte','','yes']);target.get_by_role('button',name='Corregir etiqueta').click();expect(page.get_by_text('Tu etiqueta · Transporte',exact=False)).to_be_visible()
            dialogs=iter(['yes']);target=page.locator('.panel').filter(has=page.get_by_role('heading',name='PUESTO',exact=True));target.get_by_role('button',name='Descartar pista').click();expect(page.get_by_text('Descartado',exact=False).first).to_be_visible()
            page.click('#menu');page.click('[data-view=settings]')
            page.get_by_label('Inicio del descanso').fill('18:00');page.get_by_label('Fin del descanso').fill('19:00');page.get_by_label('Lunes',exact=True).check();page.get_by_role('button',name='Guardar horario').click()
            page.reload();expect(page.get_by_label('Inicio del descanso')).to_have_value('18:00');assert page.get_by_label('Lunes',exact=True).is_checked()
            page.click('#menu');page.click('[data-view=analysis]');expect(page.get_by_text('Necesito horas de operación con fecha y zona horaria',exact=False)).to_be_visible()
            page.click('#theme');page.screenshot(path='/tmp/timi-academico-dark-mobile.png',full_page=True)
            page.click('#menu');page.click('[data-view=assistant]');page.fill('#chatInput','¿Tengo gastos nocturnos?');page.click('#chatSendBtn');expect(page.locator('.reply')).to_contain_text('Me falta la hora real')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            db=sqlite3.connect(state.sync_store.db_path);assert db.execute('select * from imported_transactions order by id').fetchall()==before;db.close()
            print('PASS · datos sintéticos · confirmar, corregir, rechazar, persistir, asistente y móvil')
        finally:
            browser.close();server.shutdown();server.server_close()

if __name__=='__main__':run()
