"""Local, evidence-based summaries. No email receipt time or inferred identity."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from collections import Counter, defaultdict
from statistics import median
from zoneinfo import ZoneInfo

UNKNOWN = {'', 'SIN IDENTIFICAR', 'SIN ESPECIFICAR', 'NO ESPECIFICADO', 'DESCONOCIDO', 'MOVIMIENTO BANCARIO', 'TRANSFERENCIA ENTRE CUENTAS', 'RECARGA DE SALDO', 'PAGO A COMERCIOS', 'TRANSFERENCIA', 'PAGO', 'COMPRA'}


def merchant_key(row):
    name = re.sub(r'\s+', ' ', str(row.get('merchant') or '').strip()).upper()
    entity = re.sub(r'\s+', ' ', str(row.get('entity') or '').strip()).upper()
    if name in UNKNOWN or not entity:
        return None
    return entity, name


def pattern_id(key):
    return hashlib.sha256(('\0'.join(key)).encode()).hexdigest()


def operation_local(row):
    """Only an explicitly sourced operation time with an offset is accepted."""
    if row.get('time_provenance') != 'operation':
        return None
    value = row.get('operation_timestamp')
    if not isinstance(value, str):
        return None
    try:
        instant = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if instant.tzinfo is None or instant.utcoffset() is None:
            return None
        local = instant.astimezone(ZoneInfo('America/Guayaquil'))
        if local.date().isoformat() != row.get('tx_date'):
            return None
        return local
    except (ValueError, OverflowError):
        return None


def operation_hour(row):
    local = operation_local(row)
    return local.hour if local is not None else None


def analyze(rows, decisions=None, university_break=None):
    decisions = decisions or {}
    expenses = [r for r in rows if r.get('tx_type') == 'EXPENSE' and type(r.get('amount_cents')) is int and r['amount_cents'] > 0]
    groups = defaultdict(list)
    dimensions = {name: Counter() for name in ('category','subcategory','merchant','day','weekday','week','month','hour')}
    timed = []
    applied = []
    for row in expenses:
        key = merchant_key(row)
        saved = decisions.get(pattern_id(key), {}) if key else {}
        category = row.get('category') or 'Sin clasificar'
        subcategory = row.get('subcategory') or None
        if saved.get('status') == 'confirmed' and category.lower().replace('_', ' ') in ('sin clasificar','sin identificar'):
            category = saved.get('category') or category
            subcategory = saved.get('subcategory') or None
            applied.append(row.get('id'))
        cents = row['amount_cents']
        dimensions['category'][category] += cents
        if subcategory:
            dimensions['subcategory'][subcategory] += cents
        if key:
            dimensions['merchant'][key[1] + ' · ' + key[0]] += cents
            groups[key].append(row)
        try:
            day = dt.date.fromisoformat(row['tx_date'])
        except (ValueError, TypeError, KeyError):
            continue
        dimensions['day'][day.isoformat()] += cents
        dimensions['weekday'][str(day.weekday())] += cents
        iso = day.isocalendar()
        dimensions['week'][f'{iso.year}-S{iso.week:02}'] += cents
        dimensions['month'][day.strftime('%Y-%m')] += cents
        hour = operation_hour(row)
        if hour is not None:
            dimensions['hour'][f'{hour:02}:00'] += cents
            timed.append(row)
    threshold = median(r['amount_cents'] for r in expenses) / 2 if len(expenses) >= 8 else None
    findings = []
    for key, group in groups.items():
        days = sorted({r['tx_date'] for r in group})
        if len(days) < 3:
            continue
        amounts = [r['amount_cents'] for r in group]
        hours = [h for r in group if (h := operation_hour(r)) is not None]
        intervals = [(dt.date.fromisoformat(b)-dt.date.fromisoformat(a)).days for a,b in zip(days,days[1:])]
        monthly = len(days) >= 3 and len(set(amounts)) == 1 and all(25 <= d <= 35 for d in intervals)
        small = threshold is not None and all(a <= threshold for a in amounts)
        clusters = [(sum(1 for h in hours if (h - begin) % 24 < 3), begin) for begin in range(24)]
        best_count, best_start = max(clusters, default=(0, 0))
        clustered = best_count >= 3 and len(hours) >= 3 and best_count * 5 >= len(hours) * 3
        identity = pattern_id(key)
        previous = decisions.get(identity, {})
        renewed = len(group) >= previous.get('evidence_count',0)+2 and days[-1] > previous.get('latest','')
        evidence_digest = hashlib.sha256('\0'.join(sorted(str(r.get('id', '')) for r in group)).encode()).hexdigest()
        findings.append(dict(id=identity, merchant=key[1], entity=key[0], count=len(group), days=len(days), evidence_digest=evidence_digest,
            total_cents=sum(amounts), first=days[0], latest=days[-1], small=small, possible_subscription=monthly,
            hours=hours, cluster_start=best_start if clustered else None, cluster_count=best_count if clustered else 0,
            status=previous.get('status','observed'), category=previous.get('category',''),
            subcategory=previous.get('subcategory',''), resurface=renewed,
            note='Repetición observada. La finalidad del pago necesita tu confirmación.'))
    findings.sort(key=lambda x: (-x['total_cents'], -x['count'], x['merchant']))
    matching_break = []
    if isinstance(university_break, dict):
        try:
            start = dt.time.fromisoformat(university_break['start'])
            end = dt.time.fromisoformat(university_break['end'])
            days = university_break['weekdays']
            if not isinstance(days, list) or not days or not all(type(d) is int and 0 <= d <= 6 for d in days) or start >= end:
                raise ValueError('invalid routine')
            matching_break = [r for r in timed if (local := operation_local(r)) is not None and local.weekday() in days and start <= local.time().replace(tzinfo=None) < end]
        except (ValueError, TypeError, KeyError):
            matching_break = []
    break_days = len({r['tx_date'] for r in matching_break})
    break_observation = dict(count=len(matching_break), days=break_days, total_cents=sum(r['amount_cents'] for r in matching_break)) if break_days >= 2 and len(matching_break) >= 3 else None
    return dict(expense_count=len(expenses), total_cents=sum(r['amount_cents'] for r in expenses),
        time_count=len(timed), time_unavailable=len(expenses)-len(timed),
        night_count=sum(1 for r in timed if operation_hour(r) >= 21 or operation_hour(r) < 6),
        night_cents=sum(r['amount_cents'] for r in timed if operation_hour(r) >= 21 or operation_hour(r) < 6),
        groups={k: [{'label': label, 'amount_cents': cents} for label,cents in sorted(v.items(),key=lambda x:(-x[1],x[0]))] for k,v in dimensions.items()},
        habits=findings, applied_count=len(applied), threshold_cents=threshold, university_break=break_observation)


def explicit_operation_time(text, tx_date):
    """Accept one explicitly labeled operation instant with numeric UTC offset."""
    if not isinstance(text, str) or not isinstance(tx_date, str):
        return None
    pattern = r'fecha\s+y\s+hora\s+de\s+(?:la\s+)?(?:operaci[oó]n|transacci[oó]n)\s*:\s*(20\d\d-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d))'
    matches = re.findall(pattern, text, re.I)
    if len(matches) != 1:
        return None
    timestamp = matches[0].replace(' ', 'T')
    probe = {'time_provenance': 'operation', 'operation_timestamp': timestamp, 'tx_date': tx_date}
    return timestamp if operation_hour(probe) is not None else None


def attach_operation_times(rows, txs, times):
    """Attach owner-scoped timestamps to canonical Gmail rows, without changing them."""
    by_id = {str(t['id']): t['gmail_msg_id'] for t in txs}
    enriched = []
    for original in rows:
        row = dict(original)
        if row.get('id', '').startswith('gmail:'):
            stamp = times.get(by_id.get(row['id'][6:]))
            if isinstance(stamp, str):
                probe = {**row, 'operation_timestamp': stamp, 'time_provenance': 'operation'}
                if operation_hour(probe) is not None:
                    row = probe
        enriched.append(row)
    return enriched


def safe_evidence(snapshot):
    """Keep only canonical rows outside documents with failed row/header checks."""
    if snapshot['audit']['errors']:
        return []
    excluded = {'pdf:' + str(i) for gap in snapshot['audit']['gaps'] for i in gap.get('ids', [])}
    return [row for row in snapshot['records'] if row['id'] not in excluded]
