import datetime as dt
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from finance.habits import analyze, explicit_operation_time, operation_hour
from gmail_integration.extractor import extract_from_email
from web.app import create_server


def record(day, cents, merchant='PUESTO', entity='bank', timestamp=None):
    row={'id':day+merchant,'tx_date':day,'amount_cents':cents,'tx_type':'EXPENSE','entity':entity,'merchant':merchant,'category':'Sin clasificar'}
    if timestamp:
        row.update(operation_timestamp=timestamp,time_provenance='operation')
    return row


def test_missing_hours_not_invented_and_timezone_normalized():
    assert explicit_operation_time('Recibido a las 13:00', '2026-12-01') is None
    assert explicit_operation_time('Fecha y hora de operación: 2026-12-01T17:15:00Z','2026-12-01') == '2026-12-01T17:15:00Z'
    assert explicit_operation_time('Fecha y hora de operación: 2026-12-01T17:15','2026-12-01') is None
    assert explicit_operation_time('Fecha y hora de operación: 2026-12-02T01:15:00Z','2026-12-02') is None
    rows=[record(f'2026-12-0{i}',250,timestamp=f'2026-12-0{i}T17:15:00Z') for i in (1,2,3)]
    report=analyze(rows)
    assert report['time_count']==3 and report['habits'][0]['cluster_count']==3
    assert all(operation_hour(r)==12 for r in rows)
    assert analyze([record('2026-12-01',250)])['time_count']==0
    assert operation_hour({**rows[0],'time_provenance':'receipt'}) is None


def test_repeated_small_and_confirmed_labels_are_reversible():
    rows=[record(f'2026-12-0{i}',250) for i in (1,2,3)] + [record(f'2026-12-{i}',2000,'OTRO') for i in (10,11,12,13,14)]
    report=analyze(rows);habit=next(x for x in report['habits'] if x['merchant']=='PUESTO')
    assert habit['small'] and habit['total_cents']==750
    saved={habit['id']:{'status':'confirmed','category':'Alimentación','subcategory':'Almuerzos','evidence_count':3,'latest':'2026-12-03'}}
    learned=analyze(rows,saved)
    assert learned['applied_count']==3 and learned['groups']['subcategory']==[{'label':'Almuerzos','amount_cents':750}]
    assert analyze(rows,{habit['id']:{'status':'rejected'}})['applied_count']==0
    rows[0]['category']='Transporte'
    assert analyze(rows,saved)['applied_count']==2
    assert analyze(rows[:3])['threshold_cents'] is None


def test_owner_scoped_confirm_correct_reject_without_modifying_ledger(tmp_path):
    server,state=create_server(tmp_path/'demo.sqlite3',port=0); thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    owner='test@example.com';today=dt.datetime.now(ZoneInfo('America/Guayaquil')).date()
    try:
        for i in range(3):
            day=today-dt.timedelta(days=i+1)
            x=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el {day} por USD 2.50 en Comercio: Puesto.')
            state.sync_store.ingest_extracted([x]);state.sync_store.review_transaction(owner,i+1,'CONFIRMED')
        db=sqlite3.connect(state.sync_store.db_path);before=db.execute('select * from imported_transactions order by id').fetchall();db.close()
        base=f'http://127.0.0.1:{server.server_port}';cookie=state.issue_personal_cookie_session(owner)
        def request(path, payload=None, session=cookie):
            req=urllib.request.Request(base+'/api/personal/'+path,None if payload is None else json.dumps(payload).encode(),{'Content-Type':'application/json','Cookie':'finex_personal_sid='+session})
            try:
                with urllib.request.urlopen(req,timeout=5) as r:return r.status,json.load(r)
            except urllib.error.HTTPError as e:return e.code,json.load(e)
        status,data=request('status');assert status==200
        habit=data['insights']['habits'][0];assert habit['count']==3
        payload={'id':habit['id'],'decision':'confirm','category':'Comida','subcategory':'Almuerzo','confirmed':True}
        assert request('habits',{**payload,'confirmed':False})[0]==400
        other=state.issue_personal_cookie_session('other@example.com')
        assert request('habits',payload,other)[0]==404
        assert request('habits',payload)[0]==200
        assert request('status')[1]['insights']['applied_count']==3
        server.shutdown();server.server_close()
        server,state=create_server(tmp_path/'demo.sqlite3',port=0)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        base=f'http://127.0.0.1:{server.server_port}'
        assert request('status')[1]['insights']['applied_count']==3
        assert request('habits',{**payload,'decision':'correct','category':'Transporte'})[0]==200
        assert request('habits',{**payload,'decision':'reject'})[0]==200
        assert request('status')[1]['insights']['applied_count']==0
        assert len(state.ui.read(owner)['habits'][habit['id']]['history'])==3
        db=sqlite3.connect(state.sync_store.db_path);assert db.execute('select * from imported_transactions order by id').fetchall()==before;db.close()
        assert request('delete_data',{'confirmed':True})[0]==200
        assert 'habits' not in state.ui.read(owner)
    finally:
        server.shutdown();server.server_close()


def test_break_context_requires_user_schedule_and_verified_times():
    rows=[record('2026-12-01',250,timestamp='2026-12-01T23:15:00Z'),record('2026-12-02',250,timestamp='2026-12-02T23:15:00Z'),record('2026-12-03',250,timestamp='2026-12-03T23:15:00Z')]
    routine={'start':'18:00','end':'19:00','weekdays':[1,2,3]}
    assert analyze(rows)['university_break'] is None
    assert analyze(rows,university_break=routine)['university_break']=={'count':3,'days':3,'total_cents':750}
    assert analyze([{k:v for k,v in row.items() if k!='time_provenance'} for row in rows],university_break=routine)['university_break'] is None


def test_unreliable_documents_and_generic_names_do_not_create_habits():
    from finance.habits import safe_evidence
    rows=[{**record(f'2026-12-0{i}',200,'PAGO A COMERCIOS'), 'id':f'pdf:{i}'} for i in (1,2,3)]
    assert analyze(rows)['habits']==[]
    snap={'records':rows,'audit':{'errors':[],'gaps':[{'ids':[1,2]}]}}
    assert [r['id'] for r in safe_evidence(snap)]==['pdf:3']
    snap['audit']['errors'].append(['bad'])
    assert safe_evidence(snap)==[]


def test_operation_time_attachment_rejects_receipt_or_ambiguous_times():
    from finance.habits import attach_operation_times
    txs=[{'id':7,'gmail_msg_id':'msg'}]
    row={**record('2026-12-01',250),'id':'gmail:7'}
    assert operation_hour(attach_operation_times([row],txs,{'msg':'2026-12-01T17:15:00Z'})[0])==12
    assert operation_hour(attach_operation_times([row],txs,{'msg':'2026-12-01T17:15'})[0]) is None
    text='Fecha y hora de operación: 2026-12-01T17:15:00Z\nFecha y hora de operación: 2026-12-01T18:15:00Z'
    assert explicit_operation_time(text,'2026-12-01') is None
