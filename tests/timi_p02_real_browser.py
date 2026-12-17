"""Opt-in synthetic-only Lab UI test with real DeepSeek and a temporary ledger."""
import datetime as dt,tempfile,threading,sqlite3
from decimal import Decimal
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from web.app import create_server
from agent.academic import LocalAgent
from agent.providers import ProviderFactory
from benchmarks.synthetic_deepseek import SyntheticDeepSeek
from benchmarks.academic import CASES
from resources.cost_guard import CostGuard

with tempfile.TemporaryDirectory(prefix='timi-lab-browser-') as folder,sync_playwright() as pw:
 root=Path(folder);server,state=create_server(root/'fixture.sqlite3',port=0,oauth_config_path=root/'absent.json')
 guard=CostGuard(root/'budget.sqlite3',daily_budget_usd=Decimal('0.01'),monthly_budget_usd=Decimal('0.01'));real,_=ProviderFactory.build(guard);provider=SyntheticDeepSeek(real)
 state.academic_agent=LocalAgent(state.academic_ledger,provider=provider,fixed_today=dt.date(2026,12,13),iterations=4,calls=8,seconds=35)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
 try:
  page=browser.new_page();page.set_default_timeout(90000);page.goto(f'http://127.0.0.1:{server.server_port}/')
  page.get_by_text('Omitir',exact=True).click();page.click('[data-view="settings"]');page.click('summary');page.click('a[href="/lab"]');page.click('#welcomeExploreBtn')
  for prompt in ('P00','P01','P02'):
   page.click('[data-view="demo-config"]');page.select_option('#modeSelect','academic');page.select_option('#promptChoice',prompt);page.click('[data-view="assistant"]');page.fill('#chatInput',CASES[0][1])
   with page.expect_response('**/api/academic/run') as event:page.click('#chatSendBtn')
   assert event.value.ok
   expect(page.locator('#agentTrace')).to_contain_text('saldo_contable_centavos')
   expect(page.locator('#agentState')).to_contain_text('COMPLETED')
   assert '125000' in page.locator('#agentTrace').text_content()
   visible=page.locator('#agentProposals').inner_text()
   assert '1250' in visible.replace(',',''),visible
   print('PASS navegador sintético',prompt,flush=True)
  page.fill('#chatInput',CASES[6][1])
  with page.expect_response('**/api/academic/run') as event:page.click('#chatSendBtn')
  assert event.value.ok
  expect(page.locator('#agentState')).to_contain_text('PENDING_CONFIRMATION')
  button=page.locator('#agentProposals button').filter(has_text='Confirmar registrar_movimiento')
  with page.expect_response('**/api/academic/confirm') as confirmation:button.click()
  payload=confirmation.value.json();assert payload['continuation']['status']=='COMPLETED',payload
  with sqlite3.connect(state.academic_ledger.path) as db:
   balance=db.execute("SELECT SUM(CASE tipo WHEN 'INCOME' THEN cents WHEN 'EXPENSE' THEN -cents ELSE 0 END) FROM academic_movements WHERE owner='owner_ana' AND fecha<='2026-12-13'").fetchone()[0]
  assert balance==123766,balance
  expect(page.locator('#agentProposals')).to_contain_text('1237.66')
  print('PASS navegador sintético P02 escritura confirmada y saldo verificado por SQL',flush=True)
  print('COST',guard.usage_summary(),flush=True)
 finally:browser.close();server.shutdown();server.server_close()
