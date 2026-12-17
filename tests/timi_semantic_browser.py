"""Synthetic browser and independent SQL checks; block all external requests."""
import json, sqlite3, tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from web.app import create_server
from gmail_integration.extractor import extract_from_email
from finance.classifications import apply_rows

class Offline:
 name='deepseek'; model='synthetic-planner'; external_financial_data_allowed=False
 def chat_decision(self,**kwargs):
  from dataclasses import asdict,replace
  from types import SimpleNamespace
  from finance.semantic_query import parse
  payload=kwargs['user_payload'];q=parse(payload['solicitud']);prior=payload.get('anterior') or {}
  if q and not q.category and not q.subcategory and not q.small and prior:
   q=replace(q,category=prior.get('category'),subcategory=prior.get('subcategory'),small=bool(prior.get('small')))
  assert q is not None
  plan=asdict(q);plan.pop('movement_type');plan.pop('unsupported_filter');plan.update(other_filter=False,continuation=bool(prior))
  return SimpleNamespace(content=json.dumps(plan))

def run():
 with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
  server,state=create_server(Path(tmp)/'test.sqlite3',port=0); owner='test@example.com'
  for i,amount in enumerate(('2.50','3.00','1.05','1.50','0.75','12.00','20.00')):
   tx=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el 2026-11-0{i+1} por USD {amount} en Comercio: Tienda {i}.')
   state.sync_store.ingest_extracted([tx]);state.sync_store.review_transaction(owner,i+1,'CONFIRMED')
  snap=state.personal_agent.engine.snapshot(owner,'2026-11-01','2026-11-30');db=state.sync_store._connect();db.execute('BEGIN IMMEDIATE')
  db.executemany('INSERT INTO timi_amount_rules VALUES(?,?,?,?,?)',[(owner,250,250,'Alimentación','Almuerzos'),(owner,300,300,'Alimentación','Almuerzos'),(owner,105,105,'Transporte','Transporte'),(owner,150,150,'Transporte','Transporte'),(owner,1,99,'Alimentación','Snacks')]);apply_rows(db,owner,snap['records']);db.execute('COMMIT')
  # SQL is independent of the interpreter, engine and render functions.
  oracle=db.execute("SELECT c.category,c.subcategory,count(*),sum(t.amount_cents) FROM imported_transactions t JOIN timi_classifications c ON c.owner_id=t.owner_id AND c.record_id=('gmail:' || t.id) WHERE t.owner_id=? AND c.state='active' GROUP BY c.category,c.subcategory",(owner,)).fetchall();db.close();oracle=[tuple(x) for x in oracle]
  assert oracle==[('Alimentación','Almuerzos',2,550),('Alimentación','Snacks',1,75),('Transporte','Transporte',2,255)], oracle
  print('SQL',oracle,flush=True)
  state.ui.save(owner,'profile',{'done':True});state.personal_agent.provider=Offline();state.personal_agent.fallback=Offline()
  threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}';browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
  try:
   ctx=browser.new_context();ctx.route('**/*',lambda route:route.continue_() if route.request.url.startswith(url) else route.abort())
   ctx.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url}]);page=ctx.new_page();page.set_default_timeout(12000)
   def inject(route):
    data=route.request.post_data_json;data['ref_date_iso']='2026-12-16';route.continue_(post_data=json.dumps(data))
   page.route('**/api/personal/chat',inject);page.goto(url+'/#assistant');page.wait_for_selector('#chatInput:enabled')
   def ask(q, expected, operation=None):
    n=page.locator('.reply').count();page.fill('#chatInput',q)
    with page.expect_response(lambda r:'/api/personal/chat' in r.url) as event: page.click('#chatSendBtn')
    response=event.value.json();expect(page.locator('.reply')).to_have_count(n+1);page.wait_for_selector('#chatSendBtn:has-text("Enviar")');visible=page.locator('.reply').last.inner_text()
    assert all(x in visible for x in expected),(q,visible,response)
    if operation: assert response['semantic_contract']['operation']==operation,(q,response)
    print('PASS',q,visible,flush=True)
   ask('¿Cuál es mi promedio semanal de transporte en noviembre de 2026?', ['$2,55','$0,60'],'average')
   ask('¿Cuánto gasté en snacks en noviembre de 2026?', ['$0,75','1 movimiento'],'sum')
   ask('Simula un ahorro del 50%', ['$0,75','$0,38'],'simulation')
   ask('Simula un ahorro del 50% en snacks en noviembre de 2026', ['$0,75','$0,38'],'simulation')
   ask('Muéstrame los diez gastos sin clasificar de mayor importe en noviembre de 2026', ['$32,00','$20,00','$12,00'],'list')
   ask('¿Cuánto gasto por día en almuerzos durante noviembre de 2026?', ['$5,50','$0,18'],'average')
   ask('¿Cuál es la media mensual de transporte en noviembre de 2026?', ['$2,55','$2,59'],'average')
  finally: browser.close();server.shutdown();server.server_close()
if __name__=='__main__':run()
