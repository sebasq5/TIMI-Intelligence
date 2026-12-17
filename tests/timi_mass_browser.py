"""Synthetic Playwright checks; provider calls are forbidden."""
import json,tempfile,threading
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from web.app import create_server
from gmail_integration.extractor import extract_from_email
from finance.classifications import apply_rows

class NeverExternal:
 name='local';model='none'
 def chat_decision(self,**kwargs):raise AssertionError('No provider calls permitted')

def run():
 with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
  server,state=create_server(Path(tmp)/'demo.sqlite3',port=0);owner='synthetic@example.com'
  for i,amount in enumerate(('2.50','3.00','1.05','1.50','0.75')):
   tx=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el 2026-11-0{i+1} por USD {amount} en Comercio: Tienda.')
   state.sync_store.ingest_extracted([tx]);state.sync_store.review_transaction(owner,i+1,'CONFIRMED')
  snap=state.personal_agent.engine.snapshot(owner,'2026-11-01','2026-11-30');db=state.sync_store._connect();db.execute('BEGIN IMMEDIATE')
  db.executemany('INSERT INTO timi_amount_rules VALUES(?,?,?,?,?)',[(owner,250,250,'Alimentación','Almuerzos'),(owner,300,300,'Alimentación','Almuerzos'),(owner,105,105,'Transporte','Transporte'),(owner,150,150,'Transporte','Transporte'),(owner,1,99,'Alimentación','Snacks')])
  apply_rows(db,owner,snap['records']);db.execute('COMMIT');db.close()
  from timi_semantic_browser import Offline as SyntheticSemanticPlanner
  state.ui.save(owner,'profile',{'done':True});state.personal_agent.provider=SyntheticSemanticPlanner();state.personal_agent.fallback=state.personal_agent.provider
  threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}';browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
  try:
   ctx=browser.new_context(viewport={'width':1100,'height':850});ctx.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url}]);page=ctx.new_page();page.set_default_timeout(12000)
   def inject(route):
    data=route.request.post_data_json;data['ref_date_iso']='2026-12-16';route.continue_(post_data=json.dumps(data))
   page.route('**/api/personal/chat',inject);page.goto(url+'/#assistant');page.wait_for_selector('#chatInput:enabled')
   def ask(q,expected):
    n=page.locator('.reply').count();page.fill('#chatInput',q);page.click('#chatSendBtn');expect(page.locator('.reply')).to_have_count(n+1);page.wait_for_selector('#chatSendBtn:has-text("Enviar")');text=page.locator('.reply').last.inner_text()
    assert all(x in text for x in expected),(q,text);print(q, 'OK',flush=True)
   ask('¿Cuánto gasté en alimentación en noviembre de 2026?', ['$6,25'])
   ask('¿Cuánto gasté en almuerzos en noviembre de 2026?', ['$5,50','2 movimientos'])
   ask('¿Cuánto gasté en transporte en noviembre de 2026?', ['$2,55'])
   ask('Muéstrame mis gastos hormiga en noviembre de 2026', ['$8,80','5 gastos'])
   ask('Dame recomendaciones de ahorro en noviembre de 2026', ['$8,80','por ocasión'])
   ask('¿Cuánto gasto semanalmente en noviembre de 2026?', ['$2,05','30 días'])
   page.click('[data-view=settings]');page.get_by_text('Revisar clasificaciones automáticas',exact=True).click()
   assert page.get_by_role('button',name='Revertir clasificación',exact=True).count()==5
   page.on('dialog',lambda dialog:dialog.accept())
   with page.expect_response(lambda r: '/api/personal/status' in r.url):
    page.get_by_role('button',name='Revertir clasificación',exact=True).first.click()
   page.wait_for_timeout(100)
   page.get_by_text('Revisar clasificaciones automáticas',exact=True).click()
   expect(page.get_by_role('button',name='Revertir clasificación',exact=True)).to_have_count(4)
   assert state.personal_agent.engine.snapshot(owner,'2026-11-01','2026-11-30')['facts']['total_expense_cents']==880
   print('PASS · alimentación, almuerzos, transporte, hormiga, ahorro y media semanal')
  finally:browser.close();server.shutdown();server.server_close()
if __name__=='__main__':run()
