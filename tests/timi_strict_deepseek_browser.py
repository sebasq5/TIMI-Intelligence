"""Opt-in DeepSeek browser check with temporary synthetic data and a strict budget."""
import json, sqlite3, tempfile, threading
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from web.app import create_server
from gmail_integration.extractor import extract_from_email
from agent.providers import ProviderFactory
from resources.cost_guard import CostGuard

with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
 root=Path(tmp);server,state=create_server(root/'lab.sqlite3',port=0);owner='test@example.com'
 for i,amount in enumerate(('1.05','1.50')):
  tx=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el 2026-11-0{i+1} por USD {amount} en Comercio: Sintetico.')
  state.sync_store.ingest_extracted([tx]);state.sync_store.review_transaction(owner,i+1,'CONFIRMED');state.sync_store.set_category(owner,i+1,'transporte')
 with sqlite3.connect(state.sync_store.db_path) as db:
  count,total=db.execute("SELECT COUNT(*), SUM(amount_cents) FROM imported_transactions WHERE owner_id=? AND tx_type='EXPENSE' AND verification_status='CONFIRMED' AND category='transporte' AND tx_date BETWEEN '2026-09-16' AND '2026-12-16'",(owner,)).fetchone()
 assert (count,total)==(2,255)
 guard=CostGuard(root/'guard.sqlite3',daily_budget_usd=Decimal('0.05'),monthly_budget_usd=Decimal('0.05'));provider,_=ProviderFactory.build(guard)
 assert provider.name=='deepseek' and not provider.external_financial_data_allowed
 state.personal_agent.provider=provider;state.ui.save(owner,'profile',{'done':True});threading.Thread(target=server.serve_forever,daemon=True).start()
 url=f'http://127.0.0.1:{server.server_port}';browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
 try:
  ctx=browser.new_context();ctx.route('**/*',lambda r:r.continue_() if r.request.url.startswith(url) else r.abort());ctx.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url}]);page=ctx.new_page();page.set_default_timeout(60000)
  def inject(route):
   payload=route.request.post_data_json;payload['ref_date_iso']='2026-12-16';route.continue_(post_data=json.dumps(payload))
  page.route('**/api/personal/chat',inject);page.goto(url+'/#assistant');page.wait_for_selector('#chatInput:enabled');page.fill('#chatInput','¿Cuánto gasto semanalmente en transporte?')
  with page.expect_response(lambda response:'/api/personal/chat' in response.url) as event:page.click('#chatSendBtn')
  result=event.value.json();expect(page.locator('.reply').last).to_contain_text('$2,55');expected=int((Decimal(total)*7/Decimal(92)).quantize(Decimal('1'),rounding=ROUND_HALF_UP));assert expected==19
  expect(page.locator('.reply').last).to_contain_text('$0,19');assert result['semantic_validation']=='verified_deepseek' and result['matched_total_cents']==total and result['semantic_contract']['category']=='Transporte'
  print('PASS browser synthetic SQL: transport 255 cents, weekly 19 cents, correct contract');print('COST',guard.usage_summary())
 finally:browser.close();server.shutdown();server.server_close()
