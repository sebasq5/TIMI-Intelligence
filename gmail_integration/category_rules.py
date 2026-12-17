"""Local, owner-scoped category rules and reversible applications."""
import re
from collections import defaultdict
from finance.canonical import category as canonical_category
from finance.habits import merchant_key

ALLOWED = {'Alimentación','Transporte','Hogar','Salud','Compras','Educación','Ocio','Servicios'}
BLOCKED = re.compile(r'\b(?:transferencia|transfer|traspaso|recarga|retiro|propia|propias|cuenta)\b', re.I)
UNKNOWN = {'sin clasificar', 'sin_clasificar', ''}


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS personal_category_rules (
        id INTEGER PRIMARY KEY, owner_id TEXT NOT NULL, entity TEXT NOT NULL, merchant TEXT NOT NULL,
        category TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
        UNIQUE(owner_id,entity,merchant))''')
    db.execute('''CREATE TABLE IF NOT EXISTS personal_category_history (
        id INTEGER PRIMARY KEY, owner_id TEXT NOT NULL, tx_id INTEGER NOT NULL,
        old_category TEXT NOT NULL, new_category TEXT NOT NULL, rule_id INTEGER NOT NULL,
        state TEXT NOT NULL DEFAULT 'applied', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(tx_id) REFERENCES imported_transactions(id) ON DELETE CASCADE,
        FOREIGN KEY(rule_id) REFERENCES personal_category_rules(id))''')


def eligible(row):
    return (row['tx_type']=='EXPENSE' and row['verification_status'] in ('CONFIRMED','PENDING_REVIEW')
            and not row['injection_detected'] and row['operation_status']=='APPROVED'
            and not row['original_block'] and merchant_key(dict(row)) is not None
            and not BLOCKED.search(row['merchant'] or '')
            and not BLOCKED.search(row['category'] or ''))


def build_rules(db, owner):
    """Learn only from two consistent prior labels for the same exact entity and name."""
    rows = db.execute('''SELECT * FROM imported_transactions WHERE owner_id=? AND tx_type='EXPENSE'
        AND verification_status='CONFIRMED' AND NOT EXISTS (SELECT 1 FROM personal_category_history h
        WHERE h.owner_id=imported_transactions.owner_id AND h.tx_id=imported_transactions.id)''',(owner,)).fetchall()
    groups = defaultdict(list)
    for row in rows:
        if eligible(row): groups[(row['entity'],row['merchant'])].append(row)
    created=0
    for (entity,merchant), members in groups.items():
        labeled=[canonical_category(r['category']) for r in members if canonical_category(r['category']) in ALLOWED]
        distinct=set(labeled)
        if len(labeled)<2 or len(distinct)!=1 or not any((r['category'] or '').lower() in UNKNOWN for r in members): continue
        # Conflicting labels, including labels outside our supported set, invalidate evidence.
        other={canonical_category(r['category']) for r in members if (r['category'] or '').lower() not in UNKNOWN}
        if other != distinct: continue
        created += db.execute('INSERT OR IGNORE INTO personal_category_rules(owner_id,entity,merchant,category) VALUES(?,?,?,?)', (owner,entity,merchant,next(iter(distinct)))).rowcount
    return created


def apply(db, owner, tx_ids=None):
    sql='SELECT * FROM imported_transactions WHERE owner_id=?'
    params=[owner]
    if tx_ids is not None:
        if not tx_ids: return 0
        sql+=' AND id IN ('+','.join('?' for _ in tx_ids)+')';params.extend(tx_ids)
    count=0
    for row in db.execute(sql,params).fetchall():
        if not eligible(row) or (row['category'] or '').lower() not in UNKNOWN: continue
        if db.execute('SELECT 1 FROM personal_category_history WHERE owner_id=? AND tx_id=?',(owner,row['id'])).fetchone(): continue
        rule=db.execute('SELECT id,category FROM personal_category_rules WHERE owner_id=? AND entity=? AND merchant=? AND active=1',(owner,row['entity'],row['merchant'])).fetchone()
        if not rule: continue
        db.execute('INSERT INTO personal_category_history(owner_id,tx_id,old_category,new_category,rule_id) VALUES(?,?,?,?,?)',(owner,row['id'],row['category'],rule['category'],rule['id']))
        db.execute('UPDATE imported_transactions SET category=? WHERE owner_id=? AND id=?',(rule['category'],owner,row['id']))
        count+=1
    return count
