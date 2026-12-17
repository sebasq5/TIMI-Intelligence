"""Deterministic expense grouping over the existing verified ledger projection."""
from collections import defaultdict
import re

from agent.interpreter import _normalize
from finance.habits import merchant_key, pattern_id, safe_evidence
from finance.canonical import category as canonical_category


def requested_shape(text):
    """Recognize explicit dimensions; the agent can also select the structured tool."""
    norm = _normalize(text)
    dimension = None
    for pattern, name in ((r'\bsubcategorias?\b', 'subcategory'),
                          (r'\b(?:destinatarios?|beneficiarios?|a quien|a quienes)\b', 'recipient'),
                          (r'\bcomercios?\b', 'merchant'),
                          (r'\bcuentas?\b', 'account'),
                          (r'\b(?:categorias?|rubros?)\b', 'category')):
        if re.search(pattern, norm):
            dimension = name
            break
    if not dimension:
        return None
    grouping = re.search(r'\b(?:agrupad[oa]s?|por|principales|mayores|ranking|top|mas|quien|quienes|cada|lista|listar|muestra|muestrame)\b', norm)
    if not grouping:
        return None
    match = re.search(r'\b(?:top|primeros?|principales|mayores)\s+(\d{1,2})\b|\b(\d{1,2}|uno|una|dos|tres|cuatro|cinco|diez)\s+(?:principales|primeros?|mayores)\b', norm)
    numbers = {'uno':1,'una':1,'dos':2,'tres':3,'cuatro':4,'cinco':5,'diez':10}
    value = next((x for x in match.groups() if x), None) if match else None
    limit = min(50, max(1, int(value) if value and value.isdigit() else numbers.get(value, 0))) if value else None
    if limit is None and re.search(r'\b(?:a quien|a quienes).{0,70}\bmas\b', norm):
        limit = 1
    return {'dimension':dimension, 'limit':limit}


def group(snapshot, dimension, limit=None, category_filter=None, rows=None, decisions=None):
    rows = safe_evidence(snapshot) if rows is None else rows
    decisions = decisions or {}
    expenses = [r for r in rows if r.get('tx_type') == 'EXPENSE' and type(r.get('amount_cents')) is int and r['amount_cents'] > 0]
    if category_filter:
        expected = canonical_category(category_filter)
        expenses = [r for r in expenses if canonical_category(r.get('category')) == expected]
    total = sum(r['amount_cents'] for r in expenses)
    grouped = defaultdict(lambda: [0, 0])
    for r in expenses:
        if dimension in ('recipient', 'merchant'):
            key = merchant_key(r)
            label = f'{key[1]} · {key[0]}' if key else 'Sin destinatario identificable'
        elif dimension == 'category':
            label = canonical_category(r.get('category'))
        elif dimension == 'subcategory':
            key = merchant_key(r)
            saved = decisions.get(pattern_id(key), {}) if key else {}
            applies = saved.get('status') == 'confirmed' and canonical_category(r.get('category')) == 'Sin clasificar'
            label = r.get('subcategory') or (saved.get('subcategory') if applies else None) or 'Sin subcategoría identificada'
        elif dimension == 'account':
            label = r.get('account') or 'Cuenta no identificada'
        else:
            raise ValueError('Dimensión no admitida')
        grouped[label][0] += r['amount_cents']
        grouped[label][1] += 1
    items = [dict(name=k, amount_cents=v[0], count=v[1], percentage=(v[0]*100/total if total else 0)) for k,v in grouped.items()]
    items.sort(key=lambda x: (-x['amount_cents'], x['name']))
    return {'dimension':dimension, 'total_cents':total, 'count':len(expenses), 'groups':items[:limit] if limit else items, 'group_count':len(items), 'limit':limit}
