import hashlib
import json
import sqlite3
import threading
import time
import urllib.request
from gmail_integration.extractor import extract_from_email
from gmail_integration.sync_store import PersonalSyncStore
from web.app import create_server, PERSONAL_SESSION_SECONDS


def item(owner, ident, merchant, day):
    return extract_from_email(owner,ident,'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el {day} por USD 10.00 en Comercio: {merchant}.')


def test_local_rules_reversible_owner_scoped_and_transfer_safe(tmp_path):
    store=PersonalSyncStore(tmp_path/'ledger.sqlite3')
    for i in range(3):
        store.ingest_extracted([item('ana',str(i),'Papeleria','2026-11-0'+str(i+1))]);store.review_transaction('ana',i+1,'CONFIRMED')
    store.set_category('ana',1,'Educación');store.set_category('ana',2,'Educación')
    outcome=store.categorize_from_evidence('ana');assert outcome=={'rules_created':1,'classified':1}
    assert [t for t in store.list_transactions('ana') if t['id']==3][0]['category_auto']
    store.ingest_extracted([item('ana','future','Papeleria','2026-11-04')])
    assert [t for t in store.list_transactions('ana') if t['gmail_msg_id']=='future'][0]['category']=='Educación'
    transfer=extract_from_email('ana','transfer','notificaciones@pichincha.com','Transferencia enviada','Transferencia enviada el 2026-11-07 por USD 10.00 en Comercio: Papeleria.')
    store.ingest_extracted([transfer])
    assert [t for t in store.list_transactions('ana') if t['gmail_msg_id']=='transfer'][0]['category']=='sin_clasificar'
    store.ingest_extracted([item('bea','x','Papeleria','2026-11-05')])
    assert store.list_transactions('bea')[0]['category']=='sin_clasificar'
    assert not store.revert_automatic_category('bea',3)
    assert store.revert_automatic_category('ana',3)
    assert [t for t in store.list_transactions('ana') if t['id']==3][0]['category']=='sin_clasificar'
    store.ingest_extracted([item('ana','later','Papeleria','2026-11-06')])
    assert [t for t in store.list_transactions('ana') if t['gmail_msg_id']=='later'][0]['category']=='sin_clasificar'
    assert store.categorize_from_evidence('ana')['classified']==0
    with sqlite3.connect(store.db_path) as db:
        assert db.execute("select count(*) from personal_category_history where state='reverted'").fetchone()[0]==1
        db.execute("update imported_transactions set tx_type='TRANSFER_INTERNAL',category='sin_clasificar' where id=4")
        db.execute('update personal_category_rules set active=1')
    store.categorize_from_evidence('ana')
    assert [t for t in store.list_transactions('ana') if t['id']==4][0]['category']=='sin_clasificar'


def test_session_30_days_and_logout_does_not_disconnect(tmp_path):
    server,state=create_server(tmp_path/'demo.sqlite3',port=0)
    owner='synthetic@example.com';token=state.issue_personal_cookie_session(owner)
    with sqlite3.connect(state.session_db) as db:
        expires=db.execute('select expires from sessions where sid=?',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()[0]
    assert PERSONAL_SESSION_SECONDS-5 <= expires-time.time() <= PERSONAL_SESSION_SECONDS
    called=[]
    state.oauth.revoke_and_disconnect=lambda owner: called.append(owner)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/personal/logout',b'{}',{'Content-Type':'application/json','Cookie':'finex_personal_sid='+token})
        with urllib.request.urlopen(req) as r:
            assert json.load(r)['logged_out'] and 'Max-Age=0' in r.headers['Set-Cookie']
        assert state.resolve_personal_session('finex_personal_sid='+token) is None
        assert not called
    finally: server.shutdown();server.server_close()


def test_correction_disables_rule_and_reprocessing_does_not_overwrite_it(tmp_path):
    store=PersonalSyncStore(tmp_path/'ledger.sqlite3')
    for i in range(3):
        store.ingest_extracted([item('ana',str(i),'Papeleria','2026-11-0'+str(i+1))])
        store.review_transaction('ana',i+1,'CONFIRMED')
        if i < 2: store.set_category('ana',i+1,'Educación')
    assert store.categorize_from_evidence('ana')['classified']==1
    store.ingest_extracted([item('ana','3','Papeleria','2026-11-04')])
    assert store.set_category('ana',4,'Compras')
    store.reprocess_transaction('ana','3',item('ana','3','Papeleria','2026-11-04'))
    row=next(t for t in store.list_transactions('ana') if t['id']==4)
    assert row['category']=='Compras' and not row['category_auto']
    with sqlite3.connect(store.db_path) as db:
        assert db.execute('select active from personal_category_rules').fetchone()[0]==0
