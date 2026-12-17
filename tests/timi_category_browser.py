"""Exercise local rule review and logout against a temporary synthetic account."""
import tempfile, threading, time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from web.app import create_server
from gmail_integration.extractor import extract_from_email

def run():
 with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
  server,state=create_server(Path(tmp)/'demo.sqlite3',port=0);owner='synthetic@example.com'
  for i in range(3):
   tx=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el 2026-12-{i+10} por USD 10.00 en Comercio: Papeleria.')
   state.sync_store.ingest_extracted([tx]);state.sync_store.review_transaction(owner,i+1,'CONFIRMED')
  state.sync_store.set_category(owner,1,'Educación');state.sync_store.set_category(owner,2,'Educación');assert state.sync_store.categorize_from_evidence(owner)['classified']==1
  state.ui.save(owner,'profile',{'done':True});threading.Thread(target=server.serve_forever,daemon=True).start();url=f'http://127.0.0.1:{server.server_port}'
  browser=pw.chromium.launch(executable_path='/bin/google-chrome',args=['--no-sandbox'])
  try:
   ctx=browser.new_context(viewport={'width':1200,'height':850});ctx.add_cookies([{'name':'finex_personal_sid','value':state.issue_personal_cookie_session(owner),'url':url}]);page=ctx.new_page();page.goto(url+'/#review');page.wait_for_selector('#personalTxList')
   expect(page.get_by_text('Categoría automática basada en movimientos similares.')).to_be_visible()
   cookie = next(c for c in ctx.cookies(url) if c['name']=='finex_personal_sid')
   assert cookie['httpOnly'] and 30*86400-30 <= cookie['expires']-time.time() <= 30*86400
   page.on('dialog',lambda dialog:dialog.accept());page.get_by_role('button',name='Revertir categoría automática').click();expect(page.get_by_text('Categoría automática basada en movimientos similares.')).to_have_count(0)
   assert [t for t in state.sync_store.list_transactions(owner) if t['id']==3][0]['category']=='sin_clasificar'
   page.click('[data-view=settings]');page.get_by_role('button',name='Cerrar sesión').click();page.wait_for_url(url+'/');assert not ctx.cookies(url) or not any(c['name']=='finex_personal_sid' for c in ctx.cookies(url))
   print('PASS · revertir clasificación, desactivar regla y cerrar sesión local')
  finally:browser.close();server.shutdown();server.server_close()
if __name__=='__main__':run()
