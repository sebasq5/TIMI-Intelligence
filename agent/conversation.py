"""Conversation-scoped clarification, using the existing persistent memory."""
from __future__ import annotations

import datetime as dt
import re
from agent.interpreter import _normalize, _parse_period

PERIOD_OPTIONS = ['Hoy', 'Esta semana', 'Este mes', 'Período personalizado']
SAVING_OPTIONS = ['Gastos diarios', 'Suscripciones', 'Ambos']


def _current(memory, owner, conversation):
    for entry in reversed(memory.recent_turns(owner, conversation, limit=50)):
        if 'clarification' in entry:
            return entry['clarification'] or None
    return None


def _store(memory, owner, conversation, state):
    memory.record_turn(owner, conversation, {'clarification': state})


def _last_context(memory, owner, conversation):
    for entry in reversed(memory.recent_turns(owner, conversation, limit=50)):
        if entry.get('context_reset'):
            return None
        if entry.get('plan') and entry.get('period'):
            return entry
    return None


def _period(text, today):
    norm = _normalize(text)
    if re.search(r'\b(?:ultimos|ultimas)\s+(?:3|tres)\s+meses\b', norm):
        from agent.personal_agent import rolling_period
        return rolling_period(today)
    if re.search(r'\bmes anterior\b', norm):
        norm = re.sub(r'\bmes anterior\b', 'mes pasado', norm)
    if re.search(r'\b(?:hoy|ayer|esta semana|este mes|mes pasado|semana pasada)\b', norm):
        if 'semana pasada' in norm:
            start = today - dt.timedelta(days=today.weekday()+7)
            return start.isoformat(), (start+dt.timedelta(days=6)).isoformat()
        ok, start, stop, _ = _parse_period(norm, today)
        return (start, (dt.date.fromisoformat(stop)-dt.timedelta(days=1)).isoformat()) if ok else None
    match = re.search(r'\b(20\d\d-\d\d-\d\d)\s*(?:a|al|hasta)\s*(20\d\d-\d\d-\d\d)\b', norm)
    if match:
        try:
            start, end = map(dt.date.fromisoformat, match.groups())
            return (start.isoformat(),end.isoformat()) if start <= end else None
        except ValueError:
            return None
    ok, start, stop, _ = _parse_period(norm, today)
    # Explicit month plus year is accepted; an unspecified period is not.
    if ok and re.search(r'\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+(?:de\s+)?20\d\d\b', norm):
        return start,(dt.date.fromisoformat(stop)-dt.timedelta(days=1)).isoformat()
    return None


def _category(norm):
    if re.search(r'\b(?:comida|alimentacion|alimentos)\b', norm): return 'alimentacion'
    if re.search(r'\b(?:transporte|taxi|bus)\b', norm): return 'transporte'
    for label in ('salud','educacion','hogar','vivienda','compras','ocio','servicios','entretenimiento','tecnologia','viajes','mascotas','familia','comisiones'):
        if re.search(r'\b' + label + r'\b', norm): return label
    return None


def _recipient(text):
    """Only explicit payee/merchant phrases, with periods removed, are accepted."""
    norm = _normalize(text)
    if _category(norm) or re.search(r'\b(?:a quien|en que|donde)\b', norm):
        return None
    match = re.search(r'\b(?:gaste|gasto|gastado|pague|pago|pagado)\s+(?:a|en)\s+(.+)', norm)
    if not match:
        return None
    name = re.split(r'\b(?:hoy|ayer|esta semana|este mes|mes pasado|semana pasada|durante|desde)\b', match.group(1), maxsplit=1)[0].strip(' ?¿!. ,')
    if not name or len(name)>80 or name in ('total','general','mis gastos','todo', 'suscripciones', 'mis suscripciones', 'gastos diarios', 'mi cuenta', 'mi tarjeta', 'mi banco'):
        return None
    return name


def _objective(norm):
    if re.search(r'\b(?:ahorrar|ahorro|reducir gastos)\b', norm) and re.search(r'\b(?:como|puedo|ayuda|opciones|oportunidades)\b', norm): return 'saving'
    if re.search(r'\b(?:en que|donde|que categoria|a quien)\b.{0,50}\b(?:gasto|pago|gastado|pagado)\b.{0,20}\bmas\b', norm): return 'ranking'
    if re.search(r'\b(?:cuanto|cuantos|total)\b.{0,30}\b(?:gasto|gaste|gastado|pago|pague|pagado)\b', norm): return 'expense'
    if re.search(r'\b(?:cuanto|cuantos|cuales|total)\b.{0,30}\b(?:ingreso|ingresos|recibi|gane)\b', norm): return 'income'
    if re.search(r'\b(?:ver|muestra|mostrar|consulta|consultar|revisa|revisar|analiza)\b.{0,35}\bingresos?\b', norm): return 'income'
    if re.search(r'\b(?:ver|muestra|mostrar|consulta|consultar|revisa|revisar|analiza)\b.{0,35}\bgastos?\b', norm): return 'expense'
    return None


def prepare(memory, owner, conversation, text, today, classify_change=None):
    """Return a clarification or a completed request. No ledger reads occur here."""
    norm = _normalize(text)
    pending = _current(memory, owner, conversation)
    if not pending:
        prior = _last_context(memory, owner, conversation)
        if prior and prior.get('semantic_contract') and re.match(r'^[\s¿?]*(?:y\s+|simula\w*\s+|reduce\s+)', norm):
            period = _period(text, today)
            if not period and re.fullmatch(r'[¿?\s]*(?:y\s+)?el\s+anterior[.!?¿ ]*', norm):
                first, last_day = map(dt.date.fromisoformat, prior['period'])
                if first.day == 1 and (last_day + dt.timedelta(days=1)).day == 1:
                    end = first - dt.timedelta(days=1)
                    period = (end.replace(day=1).isoformat(), end.isoformat())
                else:
                    duration = (last_day-first).days+1
                    period = ((first-dt.timedelta(days=duration)).isoformat(), (first-dt.timedelta(days=1)).isoformat())
            return {'text':text, 'period': period or tuple(prior['period'])}
    # A complete new question always starts a new intent, even if it contains a period.
    new_question = bool(_objective(norm) or re.search(r'\b(?:quien eres|que puedes|que sabes|hola|saldo bancario)\b', norm) or re.search(r'\b(?:tengo|dime|muestra|quiero ver)\b.{0,40}\b(?:suscripciones|habitos|presupuesto|metas)\b', norm))
    if pending and not new_question and not _period(text, today) and classify_change and ('?' in text or '¿' in text) and len(norm.split()) >= 4:
        new_question = classify_change(text, pending.get('slot') or pending['objective'])
    if pending and new_question:
        _store(memory, owner, conversation, None)
        memory.record_turn(owner, conversation, {'context_reset': True})
        pending = None
    if pending:
        if pending.get('slot') == 'ready' and norm.strip(' .!?¿') == 'continuar':
            return {'text':pending['question'], 'resolved':True}
        if pending.get('slot') == 'recipient':
            recipient = norm.strip(' ?¿!.,')
            if not recipient or len(recipient)>80:
                return {'reply':'¿A qué comercio o persona te refieres? Escribe el nombre tal como aparece en tus movimientos.', 'options':[]}
            period = _period(text, today)
            if period:
                recipient = re.split(r'\b(?:hoy|ayer|esta semana|este mes|mes pasado|semana pasada|desde)\b', recipient, maxsplit=1)[0].strip(' ?¿!.,')
                if recipient:
                    pending.update(recipient=recipient, slot='period', period=list(period))
                    _store(memory, owner, conversation, pending)
                    return {'text':pending['question'], 'recipient':recipient, 'period':period, 'resolved':True}
            pending['recipient'] = recipient
            pending['slot'] = 'period'
            _store(memory, owner, conversation, pending)
            return {'reply':'Entendido. ¿De qué período quieres revisar esos pagos?', 'options':PERIOD_OPTIONS}
        if pending.get('slot') == 'category':
            selected = _category(norm)
            if selected:
                pending['category'] = selected
                pending['question'] += ' en ' + selected
                if pending.get('period'):
                    _store(memory, owner, conversation, pending)
                    return {'text':pending['question'], 'category':selected, 'period':tuple(pending['period']), 'resolved':True}
                if 'period' in pending.get('missing', []):
                    pending['slot'] = 'period'
                    _store(memory, owner, conversation, pending)
                    return {'reply':'Perfecto. ¿Qué período quieres revisar?', 'options':PERIOD_OPTIONS}
                pending['slot'] = 'ready'
                _store(memory, owner, conversation, pending)
                return {'text':pending['question'], 'resolved':True}
            return {'reply':'¿Quieres revisar alimentación o transporte? También puedes escribir otra pregunta.', 'options':['Alimentación','Transporte']}
        if re.fullmatch(r'(?:periodo personalizado|otro periodo)[.!? ]*', norm):
            pending['custom'] = True
            _store(memory, owner, conversation, pending)
            return {'reply': 'Claro. Escribe las fechas de inicio y fin, por ejemplo 2026-01-01 a 2026-01-31.', 'options': []}
        if pending['objective'] == 'saving':
            choices = {'gastos diarios':'gastos diarios', 'suscripciones':'suscripciones', 'ambos':'gastos diarios y suscripciones', 'todas las oportunidades':'todas las oportunidades'}
            choice = pending.get('choice') if norm.strip(' .!?¿') == 'continuar' else choices.get(norm.strip(' .!?¿'))
            if choice:
                pending['choice'] = choice
                _store(memory, owner, conversation, pending)
                return {'text': 'Analiza ' + choice + ' y oportunidades de ahorro en los últimos tres meses.', 'resolved': True}
        else:
            period = tuple(pending['period']) if norm.strip(' .!?¿') == 'continuar' and pending.get('period') else _period(text, today)
            if re.fullmatch(r'(?:y\s+)?el\s+anterior[.!?¿ ]*', norm):
                last = _last_context(memory, owner, conversation)
                if last:
                    first, last_day = map(dt.date.fromisoformat, last['period'])
                    if first.day == 1 and (last_day+dt.timedelta(days=1)).day == 1:
                        prior = first-dt.timedelta(days=1)
                        period = (prior.replace(day=1).isoformat(),prior.isoformat())
                    else:
                        duration=(last_day-first).days+1
                        period=((first-dt.timedelta(days=duration)).isoformat(),(first-dt.timedelta(days=1)).isoformat())
            category = _category(norm)
            if category and re.fullmatch(r'(?:y\s+)?sol(?:o|amente)\s+(?:en\s+)?(?:comida|alimentacion|alimentos|transporte|taxi|bus)[.!? ]*', norm):
                pending['category'] = category
                pending['objective'] = 'expense'
                _store(memory, owner, conversation, pending)
                return {'reply': 'Entendido. ¿De qué período quieres ver esos gastos?', 'options': PERIOD_OPTIONS}
            if period:
                if category and re.search(r'\b(?:solo|solamente)\b', norm):
                    pending['category'] = category
                    pending['objective'] = 'expense'
                pending['period'] = list(period)
                _store(memory, owner, conversation, pending)
                question = pending['question']
                if pending.get('category') and pending['objective'] == 'expense':
                    question = '¿Cuánto gasté en ' + pending['category'] + '?'
                return {'text': question, 'period': period, 'recipient': pending.get('recipient'), 'category': pending.get('category') if pending['objective']=='expense' or (pending['objective']=='model' and _objective(_normalize(question))=='expense') else None, 'resolved': True}
        # A complete new request starts its own context; unrelated short answers do not.
        if _objective(norm) or re.search(r'\b(?:quien eres|que puedes|hola|saldo bancario)\b', norm):
            _store(memory, owner, conversation, None)
        else:
            return {'reply': 'No estoy segura de esa opción. ' + ('¿Quieres gastos diarios, suscripciones o ambos?' if pending['objective']=='saving' else '¿Qué período quieres consultar?'), 'options': SAVING_OPTIONS if pending['objective']=='saving' else PERIOD_OPTIONS}
    if re.fullmatch(r'(?:y\s+)?el\s+anterior[.!?¿ ]*', norm):
        last = _last_context(memory, owner, conversation)
        if not last:
            return {'reply':'¿Qué consulta o período anterior quieres revisar?', 'options':[]}
        if last.get('recipient'):
            start, end = map(dt.date.fromisoformat, last['period'])
            if start.day == 1 and (end + dt.timedelta(days=1)).day == 1:
                prior = start-dt.timedelta(days=1)
                new_start, new_end = prior.replace(day=1), prior
            else:
                duration=(end-start).days+1
                new_start, new_end=start-dt.timedelta(days=duration),start-dt.timedelta(days=1)
            return {'text':text, 'recipient':last['recipient'], 'period':(new_start.isoformat(),new_end.isoformat())}
    if re.fullmatch(r'(?:y\s+)?sol(?:o|amente)\s+(?:en\s+)?(?:comida|alimentacion|alimentos|transporte|taxi|bus)[.!?¿ ]*', norm):
        last = _last_context(memory, owner, conversation)
        category = _category(norm)
        if not last:
            _store(memory, owner, conversation, {'objective':'expense','question':'¿Cuánto gasté en '+category+'?','category':category})
            return {'reply':'¿De qué período quieres ver esos gastos?', 'options':PERIOD_OPTIONS}
        return {'text':'¿Cuánto gasté en '+category+'?', 'category':category, 'period':tuple(last['period'])}
    objective = _objective(norm)
    # A clear “y …” follow-up may reuse the last period; a new question may not.
    if objective and re.match(r'^[¿? ]*y\s+', norm) and not _period(text, today):
        last = _last_context(memory, owner, conversation)
        if last:
            return {'text':text, 'period':tuple(last['period']), 'recipient':_recipient(text) if objective == 'expense' else None}
    if objective and not re.match(r'^[¿? ]*y\s+', norm):
        memory.record_turn(owner, conversation, {'context_reset': True})
    recipient = _recipient(text) if objective == 'expense' else None
    if objective == 'expense' and re.search(r'\b(?:le\s+pague|le\s+pago|le\s+he\s+pagado)\b', norm) and not recipient and not re.search(r'\ba\s+quien\b', norm):
        _store(memory, owner, conversation, {'objective':'expense','question':text,'slot':'recipient'})
        return {'reply':'¿A qué comercio o persona te refieres? Escribe el nombre tal como aparece en tus movimientos.', 'options':[]}
    if objective == 'saving' and not re.search(r'\b(?:diari[oa]s?|suscripciones|ambos|todas|todo)\b', norm) and not re.search(r'\b(?:recomendaciones?|oportunidades)\b', norm):
        _store(memory, owner, conversation, {'objective':objective, 'question':text})
        return {'reply':'Para buscar pistas de ahorro, ¿revisamos tus gastos diarios, tus suscripciones o ambos?', 'options':SAVING_OPTIONS}
    if objective in ('ranking','expense','income') and not _period(text,today) and not re.search(r'\b(?:semanalmente|promedio semanal|media semanal|por semana)\b', norm):
        _store(memory, owner, conversation, {'objective':objective,'question':text,'category':_category(norm),'recipient':recipient})
        return {'reply':'¿Qué período quieres que investigue?', 'options':PERIOD_OPTIONS}
    if recipient:
        return {'text':text, 'recipient':recipient, 'period':_period(text,today)}
    category = _category(norm)
    if objective == 'expense' and category and _period(text,today):
        return {'text':text, 'category':category, 'period':_period(text,today)}
    return {'text':text, 'period':_period(text,today)}


def begin_from_plan(memory, owner, conversation, question, missing, confirmed_period=None):
    """Persist recognized missing slots reported by the existing planner."""
    if not isinstance(missing, list):
        return None
    joined = _normalize(' '.join(x for x in missing if isinstance(x, str)))
    slots = []
    if re.search(r'periodo|fecha|intervalo', joined): slots.append('period')
    if re.search(r'categoria|rubro', joined): slots.append('category')
    if not slots:
        return None
    slot = 'category' if 'category' in slots else 'period'
    _store(memory, owner, conversation, {'objective':'model','question':question,'slot':slot,'missing':slots,'period':list(confirmed_period) if confirmed_period else None})
    if slot == 'category':
        return {'reply':'¿Qué categoría quieres investigar?', 'options':['Alimentación','Transporte']}
    return {'reply':'¿Qué período quieres que investigue?', 'options':PERIOD_OPTIONS}


def complete(memory, owner, conversation):
    """Close a pending request only after the resolved turn succeeded."""
    _store(memory, owner, conversation, None)


def recipient_result(engine, owner, recipient, period):
    """Exact locally verified description only. No fuzzy identity resolution."""
    from finance.habits import safe_evidence
    from agent.personal_narrative import money
    start, end = period
    snap = engine.snapshot(owner, start, end)
    if snap['audit']['errors']:
        return {'status':'INCONSISTENT','natural_reply':'Encontré datos contradictorios. Necesito revisarlos antes de calcular.'}
    rows = [r for r in safe_evidence(snap) if r['tx_type']=='EXPENSE' and _normalize(r.get('merchant') or '') == _normalize(recipient)]
    warning = bool(snap['audit']['gaps'] or snap['audit']['provisional'] or snap['audit']['uncertain'])
    suffix = ' Hay información incompleta o movimientos por revisar, así que el resultado podría cambiar.' if warning else ''
    if not rows:
        return {'status':'NO_DATA','natural_reply':f'No encontré gastos con la descripción exacta «{recipient}» del {start} al {end}. Puede aparecer con otro nombre.'+suffix,'period':snap['period']}
    total = sum(r['amount_cents'] for r in rows)
    return {'status':'PARTIAL' if warning else 'VERIFIED','natural_reply':f'Encontré {money(total)} en pagos con la descripción exacta «{recipient}» del {start} al {end}.'+suffix,
            'exact_amount_cents':total,'period':snap['period'], 'calculation_details':f'Suma local de {len(rows)} movimientos incluidos con esa descripción. Se excluyen extractos con diferencias y posibles coincidencias.', 'audit':snap['audit']}


def category_result(engine, owner, category, period):
    """Calculate an explicitly selected category locally without widening the filter."""
    from finance.habits import safe_evidence
    from finance.canonical import category as canonical_category
    from agent.personal_narrative import money
    start, end = period
    snap = engine.snapshot(owner, start, end)
    if snap['audit']['errors']:
        return {'status':'INCONSISTENT','natural_reply':'Encontré datos contradictorios. Necesito revisarlos antes de calcular.'}
    wanted = canonical_category(category)
    rows = [r for r in safe_evidence(snap) if r['tx_type']=='EXPENSE' and _normalize(r.get('category') or '') == _normalize(wanted)]
    warning = bool(snap['audit']['gaps'] or snap['audit']['provisional'] or snap['audit']['uncertain'])
    suffix = ' Hay información incompleta o movimientos por revisar, así que el resultado podría cambiar.' if warning else ''
    if not rows:
        return {'status':'NO_DATA','natural_reply':f'No encontré gastos clasificados como {wanted.lower()} del {start} al {end}.'+suffix,'period':snap['period']}
    total = sum(r['amount_cents'] for r in rows)
    return {'status':'PARTIAL' if warning else 'VERIFIED','natural_reply':f'Encontré {money(total)} en gastos de {wanted.lower()} del {start} al {end}.'+suffix,
            'exact_amount_cents':total,'period':snap['period'], 'calculation_details':f'Suma local de {len(rows)} movimientos incluidos en {wanted.lower()}. Se excluyen extractos con diferencias y posibles coincidencias.', 'audit':snap['audit']}
