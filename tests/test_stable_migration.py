import sqlite3
from pathlib import Path
import pytest
from verification import stable_statement_migration as migration
from finance.canonical import read_ledger


def make_db(path, candidate=False):
    with sqlite3.connect(path) as c:
        c.executescript('''
        CREATE TABLE bank_statements(owner_id TEXT,gmail_msg_id TEXT,entity TEXT,masked_account TEXT,period_label TEXT,opening_balance_cents INTEGER,total_credits_cents INTEGER,total_debits_cents INTEGER,closing_balance_cents INTEGER,equation_verified INTEGER,discrepancy_cents INTEGER,pdf_sha256 TEXT, PRIMARY KEY(owner_id,gmail_msg_id));
        CREATE TABLE statement_movements(id INTEGER PRIMARY KEY AUTOINCREMENT,owner_id TEXT,statement_msg_id TEXT,row_index INTEGER,entity TEXT,masked_account TEXT,tx_date TEXT,doc_ref TEXT,description TEXT,amount_cents INTEGER,signed_cents INTEGER,running_balance_cents INTEGER,is_internal_transfer INTEGER, UNIQUE(owner_id,statement_msg_id,row_index));
        CREATE TABLE imported_transactions(id INTEGER PRIMARY KEY,owner_id TEXT,gmail_msg_id TEXT,tx_date TEXT,amount_cents INTEGER,tx_type TEXT,entity TEXT,merchant TEXT,category TEXT,verification_status TEXT);
        CREATE TABLE reconciliation_links(owner_id TEXT,statement_movement_id INTEGER,gmail_tx_id INTEGER,match_level TEXT, PRIMARY KEY(owner_id,statement_movement_id,gmail_tx_id));
        INSERT INTO bank_statements VALUES('u','doc','bank','xxxx','01/01/2026',10000,0,500,9500,1,0,'hash');
        INSERT INTO imported_transactions VALUES(1,'u','msg','2026-01-01',500,'EXPENSE','bank','shop','comida','CONFIRMED');
        ''')
        if candidate:
            c.execute("INSERT INTO statement_movements VALUES(51,'u','doc',1,'bank','xxxx','2026-01-01','REF2','transferencia',500,-500,9500,1)")
            c.execute("INSERT INTO statement_movements VALUES(52,'u','doc',2,'bank','xxxx','2026-01-02','REF1','old',100,100,9600,0)")
            c.execute("INSERT INTO reconciliation_links VALUES('u',51,1,'PROBABLE_DATE_AMOUNT_ENTITY')")
        else:
            c.execute("INSERT INTO statement_movements VALUES(10,'u','doc',1,'bank','xxxx','2026-01-02','REF1','old',100,100,9600,0)")


def files(tmp_path,monkeypatch):
    fake=tmp_path/'verification'/'stable_statement_migration.py'
    fake.parent.mkdir()
    monkeypatch.setattr(migration,'__file__',str(fake))
    root=tmp_path/'data'/'timi_audit_20261216';root.mkdir(parents=True)
    base=root/'stable_candidate.sqlite3';candidate=root/'candidate.sqlite3'
    make_db(base);make_db(candidate,True)
    return base,candidate


def logical(path):
    with sqlite3.connect(path) as c:
        return {t: c.execute('SELECT * FROM '+t+' ORDER BY rowid').fetchall() for t in ('statement_movements','reconciliation_links','statement_transfer_review','imported_transactions')}


def test_migration_preserves_id_links_and_is_idempotent(tmp_path,monkeypatch):
    base,candidate=files(tmp_path,monkeypatch)
    first=migration.apply_to_copy(base,candidate)
    assert first=={'preserved':1,'inserted':1,'new_links':1,'pending_transfers':1}
    saved=logical(base)
    assert saved['statement_movements'][0][0] == 10
    result=migration.apply_to_copy(base,candidate)
    assert result['inserted']==0 and result['new_links']==0
    assert logical(base)==saved
    view=read_ledger(base,'u','2026-01-01','2026-01-31')
    assert len(view['records'])==1
    assert {r['status'] for r in view['provisional']}=={'TRANSFER_REVIEW','CONFIRMED'}
    assert not view['internal']


def test_migration_rolls_back_ambiguous_identity(tmp_path,monkeypatch):
    base,candidate=files(tmp_path,monkeypatch)
    with sqlite3.connect(candidate) as c:
        c.execute("INSERT INTO statement_movements VALUES(53,'u','doc',3,'bank','xxxx','2026-01-02','REF1','other',100,100,9600,0)")
    with pytest.raises(ValueError,match='única'):
        migration.apply_to_copy(base,candidate)
    with sqlite3.connect(base) as c:
        assert c.execute('SELECT id,row_index FROM statement_movements').fetchall()==[(10,1)]
        assert not c.execute("SELECT name FROM sqlite_master WHERE name='statement_transfer_review'").fetchone()


def test_migration_rejects_live_path(tmp_path,monkeypatch):
    _,candidate=files(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='copia'):
        migration.apply_to_copy(tmp_path/'personal_imported.sqlite3',candidate)


def test_existing_review_decision_is_not_overwritten(tmp_path,monkeypatch):
    base,candidate=files(tmp_path,monkeypatch)
    migration.apply_to_copy(base,candidate)
    with sqlite3.connect(base) as c:
        c.execute("UPDATE statement_transfer_review SET status='OWN'")
    migration.apply_to_copy(base,candidate)
    with sqlite3.connect(base) as c:
        assert c.execute('SELECT status FROM statement_transfer_review').fetchone()[0]=='OWN'
    view=read_ledger(base,'u','2026-01-01','2026-01-31')
    assert len(view['internal']) == 1
    assert all(row['status']!='TRANSFER_REVIEW' for row in view['provisional'])


def test_rejects_candidate_when_original_transactions_changed(tmp_path,monkeypatch):
    base,candidate=files(tmp_path,monkeypatch)
    with sqlite3.connect(base) as c:
        c.execute("UPDATE imported_transactions SET category='transporte'")
    with pytest.raises(ValueError,match='avisos o permisos'):
        migration.apply_to_copy(base,candidate)
    with sqlite3.connect(base) as c:
        assert c.execute('SELECT category FROM imported_transactions').fetchone()[0]=='transporte'
        assert c.execute('SELECT id,row_index FROM statement_movements').fetchall()==[(10,1)]
