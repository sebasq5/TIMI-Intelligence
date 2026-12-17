"""Opt-in real planner browser check with an isolated synthetic ledger."""
import json, sqlite3, tempfile, threading, sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from web.app import create_server
from gmail_integration.extractor import extract_from_email
from finance.classifications import apply_rows

class RealSynthetic:
 name='deepseek'; external_financial_data_allowed=False  # Synthetic-only adapter.
 def __init__(self, provider):self.provider=provider;self.model=provider.model;self.calls=[]
 def chat_decision(self, **kwargs):
  import time
  assert kwargs['owner_id']=='test@example.com', 'Solo se permite la identidad sintética de esta prueba'
  start=time.monotonic()
  response=self.provider.chat_decision(**kwargs)
  self.calls.append({'latency':round(time.monotonic()-start,2),'payload':kwargs['user_payload'],'content':response.content})
  return response

def run():
 with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
  server,state=create_server(Path(tmp)/'test.sqlite3',port=0); owner='test@example.com'
  for i,amount in enumerate(('2.50','3.00','1.05','1.50','0.75','12.00','20.00')):
   tx=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el 2026-11-0{i+1} por USD {amount} en Comercio: Tienda {i}.')
   state.sync_store.ingest_extracted([tx]);state.sync_store.review_transaction(owner,i+1,'CONFIRMED')
  snap=state.personal_agent.engine.snapshot(owner,'2026-11-01','2026-11-30');db=state.sync_store._connect();db.execute('BEGIN IMMEDIATE')
  db.executemany('INSERT INTO timi_amount_rules VALUES(?,?,?,?,?)',[(owner,250,250,'Alimentación','Almuerzos'),(owner,300,300,'Alimentación','Almuerzos'),(owner,105,105,'Transporte','Transporte'),(owner,150,150,'Transporte','Transporte'),(owner,1,99,'Alimentación','Snacks')]);apply_rows(db,owner,snap['records']);db.execute('COMMIT')
  # SQL is independent of the interpreter, engine and render functions.
  oracle=db.execute("SELECT c.category,c.subcategory,count(*),sum(t.amount_cents) FROM imported_transactions t JOIN timi_classifications c ON c.owner_id=t.owner_id AND c.record_id=('gmail:' || t.id) WHERE t.owner_id=? AND c.state='active' GROUP BY c.category,c.subcategory",(owner,)).fetchall()
  exact=db.execute("SELECT COUNT(*),SUM(t.amount_cents) FROM imported_transactions t JOIN timi_classifications c ON c.owner_id=t.owner_id AND c.record_id=('gmail:' || t.id) WHERE t.owner_id=? AND t.verification_status='CONFIRMED' AND lower(t.merchant)=lower(?) AND c.subcategory=? AND c.state='active'",(owner,'Tienda 0','Almuerzos')).fetchone()
  assert tuple(exact)==(1,250),tuple(exact)
  db.close();oracle=[tuple(x) for x in oracle]
  assert oracle==[('Alimentación','Almuerzos',2,550),('Alimentación','Snacks',1,75),('Transporte','Transporte',2,255)], oracle
  print('SQL',oracle,flush=True)
  from agent.providers import ProviderFactory
  from resources.cost_guard import CostGuard
  from decimal import Decimal
  guard=CostGuard(Path(tmp)/'cost.sqlite3',daily_budget_usd=Decimal('0.05'),monthly_budget_usd=Decimal('0.05'))
  provider,_=ProviderFactory.build(guard);assert provider.name=='deepseek' and not provider.external_financial_data_allowed
  planner=RealSynthetic(provider)
  state.ui.save(owner,'profile',{'done':True});state.personal_agent.provider=planner;state.personal_agent.fallback=planner
  threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}';browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
  try:
   ctx=browser.new_context();ctx.route('**/*',lambda route:route.continue_() if route.request.url.startswith(url) else route.abort())
   ctx.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url}]);page=ctx.new_page();page.set_default_timeout(120000)
   def inject(route):
    data=route.request.post_data_json;data['ref_date_iso']='2026-12-16';route.continue_(post_data=json.dumps(data))
   page.route('**/api/personal/chat',inject);page.goto(url+'/#assistant');page.wait_for_selector('#chatInput:enabled')
   def ask(q, expected, operation=None, filters=None):
    n=page.locator('.reply').count();page.fill('#chatInput',q)
    with page.expect_response(lambda r:'/api/personal/chat' in r.url) as event: page.click('#chatSendBtn')
    response=event.value.json();expect(page.locator('.reply')).to_have_count(n+1);page.wait_for_selector('#chatSendBtn:has-text("Enviar")');visible=page.locator('.reply').last.inner_text()
    assert all(x in visible for x in expected),(q,visible,response)
    if operation: assert response['semantic_contract']['operation']==operation,(q,response)
    if filters:
     assert all(response['semantic_contract'].get(k)==v for k,v in filters.items()),(q,response)
    print('PASS',q,visible,'contract',response.get('semantic_contract'),flush=True)
   ask('¿Cuál es mi promedio semanal de transporte en noviembre de 2026?', ['$2,55','$0,60'],'average')
   ask('¿Cuánto gasté en snacks en noviembre de 2026?', ['$0,75','1 movimiento'],'sum')
   ask('Simula un ahorro del 50%', ['$0,75','$0,38'],'simulation')
   ask('¿Cuánto gasté en alimentación y snacks en noviembre de 2026?', ['$0,75','categoría Alimentación'],'sum',{'category':'Alimentación','subcategory':'Snacks'})
   ask('¿Cuál es mi promedio semanal de almuerzos del comercio "Tienda 0" y fuente "Gmail" en noviembre de 2026?', ['$2,50','$0,58'],'average',{'merchant':'Tienda 0','source':'Gmail','subcategory':'Almuerzos'})
   ask('Simula un ahorro del 50%', ['$2,50','$1,25'],'simulation',{'merchant':'Tienda 0','source':'Gmail','subcategory':'Almuerzos'})
   ask('¿Cuánto gasté del destinatario "Tienda 0" en noviembre de 2026?', ['$2,50','descripción exacta'],'sum',{'recipient':'Tienda 0'})
   ask('¿Cuánto gasté de categoría "Alimentación" en noviembre de 2026?', ['$6,25','categoría Alimentación'],'sum',{'private_category':'Alimentación'})
   ask('Simula un ahorro del 50% en snacks en noviembre de 2026', ['$0,75','$0,38'],'simulation')
   ask('Simula reducir $0.25 en snacks en noviembre de 2026', ['$0,75','$0,25','$0,50'],'simulation',{'amount_cents':25})
   ask('Muéstrame los diez gastos sin clasificar de mayor importe en noviembre de 2026', ['$32,00','$20,00','$12,00'],'list')
   ask('Lista los cinco gastos sin clasificar más altos de noviembre de 2026', ['$32,00','$20,00','$12,00'],'list',{'limit':5})
   ask('¿Y el anterior?', ['2026-10-01','$0,00'],'list')
   ask('¿Cuánto gasto por día en almuerzos durante noviembre de 2026?', ['$5,50','$0,18'],'average')
   ask('¿Cuál es la media mensual de transporte en noviembre de 2026?', ['$2,55','$2,59'],'average')
   ask('¿Cuál fue el promedio por semana de mis pasajes en noviembre de 2026?', ['$2,55','$0,60'],'average',{'category':'Transporte'})
   ask('¿Cuál es el total de refrigerios durante noviembre de 2026?', ['$0,75'],'sum',{'subcategory':'Snacks'})
  finally:
   print('COST',guard.usage_summary(),'CALLS',json.dumps(planner.calls,ensure_ascii=False),flush=True)
   browser.close();server.shutdown();server.server_close()
if __name__=='__main__':run()
