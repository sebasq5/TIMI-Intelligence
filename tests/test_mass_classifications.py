import datetime as dt
from finance.classifications import infer
from finance.local_insights import answer
from gmail_integration.sync_store import PersonalSyncStore
from gmail_integration.extractor import extract_from_email
from finance.personal_intelligence import PersonalFinancialIntelligence
from finance.classifications import apply_rows
from gmail_integration.statement_verifier import StatementMovement, StatementSummary, save_statement_summary

RULES=[(250,250,'Alimentación','Almuerzos'),(300,300,'Alimentación','Almuerzos'),(105,105,'Transporte','Transporte'),(150,150,'Transporte','Transporte'),(1,99,'Alimentación','Snacks')]

def enable(store, owner):
    db=store._connect();db.execute('INSERT OR REPLACE INTO timi_classification_preferences VALUES(?,1)',(owner,))
    db.executemany('INSERT INTO timi_amount_rules VALUES(?,?,?,?,?)',[(owner,*r) for r in RULES]);db.close()


def test_personal_rules_and_no_identity_guessing():
    row={'tx_type':'EXPENSE','category':'Sin clasificar','merchant':'Tienda','amount_cents':250}
    assert infer(row,RULES)[:2]==('Alimentación','Almuerzos')
    assert infer({**row,'amount_cents':150},RULES)[:2]==('Transporte','Transporte')
    assert infer({**row,'amount_cents':99},RULES)[:2]==('Alimentación','Snacks')
    assert infer({**row,'amount_cents':0},RULES) is None
    assert infer({**row,'tx_type':'TRANSFER_INTERNAL'},RULES) is None
    assert infer({**row,'category':'Hogar'},RULES) is None
    assert infer({**row,'category':'Alimentación'},RULES)[:2]==('Alimentación','Almuerzos')
    assert infer({'tx_type':'INCOME','merchant':'Maria','category':'Ingresos','amount_cents':300},RULES,['perez maria']) is None
    assert infer({'tx_type':'INCOME','merchant':'Maria Pérez','category':'Hogar','amount_cents':300},RULES,['perez maria'])[1]=='Apoyo familiar'


def test_totals_and_weekly_average_remain_exact(tmp_path):
    store=PersonalSyncStore(tmp_path/'data.sqlite3');owner='demo@example.com';enable(store,owner)
    for i,amount in enumerate(('2.50','1.50','0.75','6.00')):
        row=extract_from_email(owner,str(i),'notificaciones@pichincha.com','Compra aprobada',f'Compra aprobada el 2026-11-0{i+1} por USD {amount} en Comercio: Ejemplo.')
        store.ingest_extracted([row]);store.review_transaction(owner,i+1,'CONFIRMED')
    eng=PersonalFinancialIntelligence(store.db_path);before=eng.snapshot(owner,'2026-11-01','2026-11-07')
    db=store._connect();db.execute('BEGIN IMMEDIATE');apply_rows(db,owner,before['records']);db.execute('COMMIT');db.close()
    after=eng.snapshot(owner,'2026-11-01','2026-11-07')
    assert before['facts']['total_expense_cents']==after['facts']['total_expense_cents']==1075
    assert sorted(r.get('subcategory','') for r in after['records'])==['','Almuerzos','Snacks','Transporte']
    weekly=answer(eng,owner,'weekly',('2026-11-01','2026-11-07'),dt.date(2026,11,7))
    assert '$10,75 por semana' in weekly['natural_reply'] and '÷ 7 días × 7' in weekly['calculation_details']
    lunch=answer(eng,owner,'lunch',('2026-11-01','2026-11-07'),dt.date(2026,11,7))
    assert '$2,50' in lunch['natural_reply']
    small=answer(eng,owner,'small',('2026-11-01','2026-11-07'),dt.date(2026,11,7))
    assert 'por semana' in small['natural_reply'] and 'alimentación' in small['natural_reply']


def test_new_verified_statement_uses_owner_rules_without_classifying_own_transfer(tmp_path):
    store=PersonalSyncStore(tmp_path/'statement.sqlite3')
    enable(store,'ana')
    movements=(StatementMovement(0,'2026-11-01','a','Compra',250,-250,None,False),
               StatementMovement(1,'2026-11-02','b','Transferencia propia',250,-250,None,True))
    summary=StatementSummary('new','ana','BANK','xxxx','2026-11',0,0,500,0,-500,True,0,2,True,'fakehash',movements)
    save_statement_summary(store.db_path,summary)
    import sqlite3
    with sqlite3.connect(store.db_path) as db:
        assert db.execute('select subcategory,count(*) from timi_classifications group by subcategory').fetchall()==[('Almuerzos',1)]


def test_future_import_personal_rules_are_owner_scoped_and_require_purchase(tmp_path):
    store=PersonalSyncStore(tmp_path/'future.sqlite3')
    enable(store,'ana')
    purchase=extract_from_email('ana','1','notificaciones@pichincha.com','Compra aprobada','Compra aprobada el 2026-11-01 por USD 2.50 en Comercio: Tienda.')
    transfer=extract_from_email('ana','2','notificaciones@pichincha.com','Transferencia enviada','Transferencia enviada el 2026-11-02 por USD 2.50 en Comercio: Tienda.')
    other=extract_from_email('bea','3','notificaciones@pichincha.com','Compra aprobada','Compra aprobada el 2026-11-03 por USD 2.50 en Comercio: Tienda.')
    store.ingest_extracted([purchase,transfer,other]);store.ingest_extracted([purchase])
    import sqlite3
    with sqlite3.connect(store.db_path) as db:
        assert db.execute('select owner_id,record_id,subcategory from timi_classifications').fetchall()==[('ana','gmail:1','Almuerzos')]
