"""Local reversible annotations. Financial ledger entries are never rewritten."""
import re
import unicodedata
from collections import Counter, defaultdict


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS timi_classification_preferences (
        owner_id TEXT PRIMARY KEY, personal_rules_enabled INTEGER NOT NULL DEFAULT 0)''')
    db.execute('''CREATE TABLE IF NOT EXISTS timi_classifications (
        owner_id TEXT NOT NULL, record_id TEXT NOT NULL, category TEXT NOT NULL,
        subcategory TEXT NOT NULL DEFAULT '', provenance TEXT NOT NULL, state TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(owner_id,record_id))''')
    db.execute('''CREATE TABLE IF NOT EXISTS timi_amount_rules (
        owner_id TEXT NOT NULL, min_cents INTEGER NOT NULL, max_cents INTEGER NOT NULL,
        category TEXT NOT NULL, subcategory TEXT NOT NULL, PRIMARY KEY(owner_id,min_cents,max_cents))''')
    db.execute('''CREATE TABLE IF NOT EXISTS timi_family_patterns (
        owner_id TEXT NOT NULL, required_tokens TEXT NOT NULL, PRIMARY KEY(owner_id,required_tokens))''')


def normalize(s):
    return re.sub(r'\s+', ' ', ''.join(c for c in unicodedata.normalize('NFKD',str(s or '').lower()) if not unicodedata.combining(c))).strip()


def infer(row, amount_rules=(), family_patterns=()):
    """Personal rules explicitly authorized by the account owner; no identity inference."""
    desc=normalize(row.get('merchant'))
    kind=row.get('tx_type')
    category=normalize(row.get('category')).replace('_',' ')
    if kind=='INCOME':
        # A shared first name alone cannot identify an individual.
        words=set(re.findall(r'[a-z]+',desc))
        if any(set(pattern.split()) <= words for pattern in family_patterns):
            return ('Apoyo familiar','Apoyo familiar','Regla personal: remitente identificado por nombre y apellido')
        return None
    if kind!='EXPENSE':
        return None
    if re.search(r'\b(?:transferencia entre cuentas|cuentas propias|cuenta propia|transferencia interna|traspaso propio|recarga de saldo)\b',desc):
        return None
    cents=row.get('amount_cents')
    if type(cents) is not int or cents <= 0: return None
    for lower,upper,cat,sub in amount_rules:
        if lower<=cents<=upper:
            if category in ('','sin clasificar') or category==normalize(cat):
                return (cat if category in ('','sin clasificar') else row['category'],sub,'Regla personal: importe autorizado')
            return None
    rules=[(r'\b(?:supermaxi|supermercado|panaderia|restaurante)\b','Alimentación','Compras de alimentos'),
           (r'\b(?:gasolinera|primax|taxi|uber)\b','Transporte','Transporte')]
    for pattern,cat,sub in rules:
        if re.search(pattern,desc) and category in ('','sin clasificar'): return (cat,sub,'Descripción explícita del comercio')
    return None


def apply_rows(db,owner,rows):
    counts=Counter()
    amount_rules=db.execute('SELECT min_cents,max_cents,category,subcategory FROM timi_amount_rules WHERE owner_id=? ORDER BY min_cents',(owner,)).fetchall()
    family_patterns=[r[0] for r in db.execute('SELECT required_tokens FROM timi_family_patterns WHERE owner_id=?',(owner,)).fetchall()]
    known=defaultdict(list)
    for row in rows:
        name=normalize(row.get('merchant')); entity=normalize(row.get('entity')); cat=row.get('category') or ''
        if (row.get('tx_type')=='EXPENSE' and not row.get('classification_provenance') and
            normalize(cat).replace('_',' ') not in ('','sin clasificar') and
            name and entity and not re.search(r'\b(?:transferencia|traspaso|recarga|pago|compra)\b',name) and
            re.search(r'[a-z]{3}',name)):
            known[(entity,name)].append((cat,row.get('tx_date')))
    for row in rows:
        suggestion=infer(row,amount_rules,family_patterns)
        if not suggestion and row.get('tx_type')=='EXPENSE' and normalize(row.get('category')).replace('_',' ') in ('','sin clasificar'):
            samples=known.get((normalize(row.get('entity')),normalize(row.get('merchant'))),[])
            cats={normalize(cat):cat for cat,_ in samples}
            if len(cats)==1 and next(iter(cats)) in ('alimentacion','transporte','educacion','salud','hogar','servicios','compras','ocio') and len({day for _,day in samples if day})>=2:
                suggestion=(next(iter(cats.values())),'','Descripción exacta y categoría repetida en gastos previos')
        if not suggestion: continue
        cat,sub,reason=suggestion
        if row.get('tx_type')=='INCOME' and normalize(row.get('category')) not in ('','ingresos','sin clasificar','sin_clasificar'):
            # Preserve any existing user category; the family label is a subcategory.
            cat=row['category']
        inserted=db.execute('''INSERT OR IGNORE INTO timi_classifications(owner_id,record_id,category,subcategory,provenance,state)
            VALUES(?,?,?,?,?,'active')''',(owner,row['id'],cat,sub,reason)).rowcount
        if inserted: counts[(cat,sub)] += 1
    return counts


def apply_future(db, owner, txids):
    if not db.execute('SELECT 1 FROM timi_classification_preferences WHERE owner_id=? AND personal_rules_enabled=1',(owner,)).fetchone(): return
    for txid in txids:
        row=db.execute('SELECT id,tx_type,amount_cents,merchant,category FROM imported_transactions WHERE id=? AND owner_id=? AND verification_status IN (\'PENDING_REVIEW\',\'CONFIRMED\') AND injection_detected=0 AND original_block IS NULL',(txid,owner)).fetchone()
        if row:
            data=dict(row); data['id']='gmail:'+str(data['id']); apply_rows(db,owner,[data])
