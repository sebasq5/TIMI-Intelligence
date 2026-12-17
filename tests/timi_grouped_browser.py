"""Browser acceptance: independent synthetic SQL oracle; --real uses DeepSeek within $0.05."""
import datetime as dt
import json
import sqlite3
import sys
import tempfile
import threading
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from playwright.sync_api import sync_playwright, expect
from web.app import create_server
from gmail_integration.extractor import extract_from_email
from agent.providers import ProviderFactory
from resources.cost_guard import CostGuard

class Planner:
    name='simulado'; model='simulado'
    def chat_decision(self, **kwargs):
        return SimpleNamespace(content=json.dumps({'action':'execute','calls':[{'name':'gastos_por_rubro','arguments':{}}]}),input_miss_tokens=0,input_hit_tokens=0,output_tokens=0)

def run(real=False):
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        server,state=create_server(Path(tmp)/'synthetic.sqlite3',port=0); owner='synthetic@example.com'
        fixture=[('2026-11-01','ALFA','100.00'),('2026-11-02','ALFA','50.00'),('2026-11-03','BETA','25.00'),('2026-11-04','GAMA','20.00'),('2026-11-05','DELTA','15.00'),('2026-11-06','EPSILON','10.00'),('2026-11-07','ZETA','5.00'),('2026-12-02','ALFA','40.00'),('2026-12-03','BETA','20.00'),('2026-12-20','FUTURO','999.00')]
        for i,(day,name,amount) in enumerate(fixture):
            tx=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el {day} por USD {amount} en Comercio: {name}.')
            state.sync_store.ingest_extracted([tx]);state.sync_store.review_transaction(owner,i+1,'CONFIRMED');state.sync_store.set_category(owner,i+1,'alimentacion' if name=='ALFA' else 'transporte')
        with sqlite3.connect(state.sync_store.db_path) as db:
            oracle=db.execute("SELECT merchant,SUM(amount_cents),COUNT(*) FROM imported_transactions WHERE owner_id=? AND verification_status='CONFIRMED' AND tx_date BETWEEN ? AND ? AND tx_type='EXPENSE' GROUP BY merchant ORDER BY SUM(amount_cents) DESC,merchant",(owner,'2026-11-01','2026-11-30')).fetchall()
        assert oracle==[('ALFA',15000,2),('BETA',2500,1),('GAMA',2000,1),('DELTA',1500,1),('EPSILON',1000,1),('ZETA',500,1)],oracle
        state.ui.save(owner,'profile',{'done':True})
        if real:
            existing=CostGuard('data/api_cost_guard.sqlite3'); before=existing.usage_summary()
            guard=CostGuard('data/api_cost_guard.sqlite3',daily_budget_usd=min(Decimal(before['daily_budget_usd']),Decimal(before['daily_spent_usd'])+Decimal('0.05')),monthly_budget_usd=min(Decimal(before['monthly_budget_usd']),Decimal(before['monthly_spent_usd'])+Decimal('0.05')))
            state.personal_agent.provider,state.personal_agent.fallback=ProviderFactory.build(guard)
            assert state.personal_agent.provider.name=='deepseek' and not state.personal_agent.provider.external_financial_data_allowed
            print('BEFORE',json.dumps(before),flush=True)
        else: state.personal_agent.provider=Planner()
        threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}'
        browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
        try:
            context=browser.new_context(viewport={'width':1100,'height':850});context.add_cookies([dict(name='finex_personal_sid',value=state.issue_personal_cookie_session(owner),url=url)])
            page=context.new_page();page.set_default_timeout(45000)
            def inject(route):
                data=route.request.post_data_json;data['ref_date_iso']='2026-12-16';route.continue_(post_data=json.dumps(data))
            page.route('**/api/personal/chat',inject);page.goto(url+'/#assistant');page.wait_for_selector('#chatInput:enabled')
            def send(q):
                n=page.locator('.reply').count();page.fill('#chatInput',q)
                with page.expect_response(lambda r: '/api/personal/chat' in r.url) as event: page.click('#chatSendBtn')
                res=event.value.json();expect(page.locator('.reply')).to_have_count(n+1);page.wait_for_selector('#chatSendBtn:has-text("Enviar")'); text=page.locator('.reply').last.inner_text()
                print(json.dumps({'q':q,'response':text,'tool_trace':res.get('trace'),'model_turns':res.get('model_turns')},ensure_ascii=False),flush=True)
                assert res.get('status') in ('COMPLETED','PARTIAL'),res
                assert any(t['tool']=='gastos_agrupados' for t in res.get('trace',[])),res
                return text,res
            text,res=send('¿A quién le he pagado más dinero este mes?')
            assert 'ALFA' in text and '$40,00' in text and '66,7 %' in text and '2026-12-31' in text and '2026-12-16' in text,text
            text,res=send('Muéstrame todos mis gastos de noviembre de 2026 agrupados por destinatario')
            assert all(name in text and ('$'+f'{cents//100},{cents%100:02}') in text for name,cents,_ in oracle),text
            assert '$225,00' in text and '2 operaciones' in text and '66,7 %' in text,text
            text,res=send('Muéstrame mis gastos por destinatario durante los últimos tres meses')
            assert '2026-09-16' in text and '2026-12-16' in text and '$285,00' in text and 'ZETA' in text and 'FUTURO' not in text,text
            text,res=send('¿Cuáles son mis cinco principales destinatarios durante los últimos tres meses?')
            assert '2026-09-16' in text and '2026-12-16' in text and 'ALFA' in text and '$190,00' in text and 'ZETA' not in text,text
            assert len(res['trace'][0]['result']['groups'])==5,res
            text,res=send('¿Y el mes pasado?')
            assert '2026-11-01' in text and '$150,00' in text and 'ZETA' not in text,text
            text,res=send('solo comida')
            assert 'ALFA' in text and '$150,00' in text and 'BETA' not in text and '$225,00' not in text and '100,0 %' in text,text
            text,res=send('Explícame más fácil')
            assert 'ALFA' in text and '$150,00' in text and 'BETA' not in text,text
            n=page.locator('.reply').count();page.fill('#chatInput','¿Cuánto gasté este mes?')
            with page.expect_response(lambda r: '/api/personal/chat' in r.url) as event: page.click('#chatSendBtn')
            response=event.value.json();expect(page.locator('.reply')).to_have_count(n+1)
            text=page.locator('.reply').last.inner_text()
            assert '$60,00' in text and '$1.059,00' not in text and '2026-12-31' in text and '2026-12-16' in text,(text,response)
            if real:
                after=guard.usage_summary();spent=Decimal(after['daily_spent_usd'])-Decimal(before['daily_spent_usd']);assert spent <= Decimal('0.05');print('SPENT',str(spent), 'CALLS',after['daily_calls']-before['daily_calls'],flush=True)
            print('PASS · SQL independiente, ranking, períodos, filtros y respuesta visible',flush=True)
        finally: browser.close();server.shutdown();server.server_close()

if __name__=='__main__': run('--real' in sys.argv)
