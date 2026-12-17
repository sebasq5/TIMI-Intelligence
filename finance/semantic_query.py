"""Constrained local query contract for arithmetic over the canonical projection.

The contract covers a limited set of combinations. Unsupported requests are
rejected or handled by the existing routes; the provider enforces abstraction.
"""
from dataclasses import dataclass, asdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import re
import unicodedata
from agent.interpreter import _normalize
from agent.personal_agent import rolling_period
from agent.personal_narrative import money

def _exact_label(value):
    """Fold case and whitespace only; do not merge distinct accented names."""
    return ' '.join(unicodedata.normalize('NFKC', value or '').casefold().split())

@dataclass(frozen=True)
class Query:
    operation: str
    movement_type: str = 'EXPENSE'
    category: str | None = None
    subcategory: str | None = None
    merchant: str | None = None
    recipient: str | None = None
    account: str | None = None
    source: str | None = None
    private_category: str | None = None
    frequency: str | None = None
    order: str | None = None
    direction: str = 'descending'
    limit: int | None = None
    percentage: str | None = None
    amount_cents: int | None = None
    small: bool = False
    unsupported_filter: bool = False


def parse(text):
    from security.entity_spans import mentions
    try:
        spans = mentions(text)
    except ValueError:
        return None
    values = {kind:value for _,_,kind,value in spans}
    remainder = text
    for start,end,_,_ in reversed(spans):
        remainder = remainder[:start] + ' ' + remainder[end:]
    n = _normalize(remainder)
    unsupported = bool(re.search(r'\b(?:cuenta|cuentas|fuente|gmail|comercio|comercios|destinatario|destinatarios|beneficiario|banco)\b', n))
    unsupported = unsupported or 'sender' in values or bool(values.get('merchant') and values.get('recipient'))
    if values.get('source') and _normalize(values['source']) not in ('gmail','extracto','pdf'):
        unsupported = True
    filters = {key:values.get(key) for key in ('merchant','recipient','account','source')}
    filters['private_category'] = values.get('category')
    if re.search(r'\b(?:transportes?|pasajes?|movilidad)\b', n) and re.search(r'\b(?:alimentacion|alimentos?)\b', n):
        unsupported = True
    category = subcategory = None
    if re.search(r'\b(?:snacks?|bocadillos?|refrigerios?)\b', n):
        subcategory = 'Snacks'
    elif re.search(r'\b(?:almuerzos?|comidas? del mediodia)\b', n):
        subcategory = 'Almuerzos'
    if re.search(r'\b(?:transportes?|pasajes?|movilidad)\b', n):
        category = 'Transporte'
    elif re.search(r'\b(?:alimentacion|alimentos?)\b', n) or (not subcategory and re.search(r'\bcomidas?\b', n)):
        category = 'Alimentación'
    elif re.search(r'\bsin (?:clasificar|categoria)\b', n):
        category = 'Sin clasificar'
    small = bool(re.search(r'\b(?:hormiga|pequenos gastos|gastos pequenos)\b', n))
    freq = next((key for pattern,key in [(r'\b(?:diari[oa]s?|por dia|al dia|cada dia)\b','day'),(r'\b(?:semanal(?:mente|es)?|por semana|a la semana|cada semana)\b','week'),(r'\b(?:mensual(?:mente|es)?|por mes|al mes|cada mes)\b','month')] if re.search(pattern,n)),None)
    percent = re.search(r'(\d+(?:[.,]\d+)?)\s*(?:%|por ciento)',n)
    amount = re.search(r'(?:reduc\w*|ahorr\w*)\s+(?:en\s+)?\$\s*(\d+(?:[.,]\d{1,2})?)',n)
    simulation = bool(re.search(r'\b(?:simul\w*|reduc\w*|ahorr\w*)\b',n) and (percent or amount))
    ranking = bool(re.search(r'\b(?:mayores|mayor|menores|menor|altos?|bajos?|ordenad\w*|ordenar|top|principales)\b',n))
    individual = bool(re.search(r'\b(?:movimientos?|operaciones?|gastos?)\b',n)) and bool(re.search(r'\b(?:lista\w*|muestra\w*|dame|ver|cuales|diez|primeros?|mayores|menores)\b',n))
    numbers={'uno':1,'una':1,'dos':2,'tres':3,'cuatro':4,'cinco':5,'diez':10,'veinte':20}
    m=re.search(r'\b(\d{1,2}|uno|una|dos|tres|cuatro|cinco|diez|veinte)\s+(?:principales\s+|mayores\s+|primeros?\s+)?(?:gastos?|movimientos?|operaciones?)\b',n)
    limit=(int(m.group(1)) if m.group(1).isdigit() else numbers[m.group(1)]) if m else None
    if simulation:
        pct = Decimal(percent.group(1).replace(',','.')) if percent else None
        cents = int((Decimal(amount.group(1).replace(',','.'))*100).quantize(Decimal('1'))) if amount else None
        if pct is not None and not 0 <= pct <= 100: return None
        return Query('simulation',category=category,subcategory=subcategory,percentage=str(pct) if pct is not None else None,amount_cents=cents,small=small,unsupported_filter=unsupported,**filters)
    if freq and re.search(r'\b(?:gast\w*|promedio|media)\b',n):
        return Query('average',category=category,subcategory=subcategory,frequency=freq,small=small,unsupported_filter=unsupported,**filters)
    if ranking and individual and (category or subcategory or limit):
        return Query('list',category=category,subcategory=subcategory,order='date' if re.search(r'\b(?:fecha|recientes?|antiguos?)\b',n) else 'amount',direction='ascending' if re.search(r'\b(?:menores?|bajos?|antiguos?|ascendente)\b',n) else 'descending',limit=min(limit or 10,50),small=small,unsupported_filter=unsupported,**filters)
    if (subcategory=='Snacks' or values) and re.search(r'\b(?:gast\w*|cuanto|total)\b',n):
        return Query('sum',category=category,subcategory=subcategory,small=small,unsupported_filter=unsupported,**filters)
    return None


def execute(engine, owner, query, period, today, *, enrich=None):
    if query.unsupported_filter:
        return {'status':'NEEDS_CLARIFICATION','natural_reply':'No puedo aplicar con seguridad el filtro de cuenta, fuente o destinatario a este cálculo. Reformula la consulta sin ese filtro o consúltalo por separado.'}
    if query.account and enrich is None:
        return {'status':'NEEDS_CLARIFICATION','natural_reply':'No tengo información suficiente para aplicar ese filtro de cuenta.'}
    start, requested_end = period or rolling_period(today)
    end = min(requested_end, today.isoformat())
    if start > end: return {'status':'NO_DATA','natural_reply':'Ese período aún no comienza.'}
    snap=engine.snapshot(owner,start,end)
    if snap['audit']['errors']: return {'status':'INCONSISTENT','natural_reply':'Encontré datos contradictorios y no puedo calcular esta respuesta con seguridad.'}
    rows=[r for r in snap['records'] if r.get('tx_type')==query.movement_type and type(r.get('amount_cents')) is int and r['amount_cents']>0]
    if query.account and enrich:
        rows = enrich(owner, rows)
    if query.category: rows=[r for r in rows if _normalize(r.get('category') or 'Sin clasificar')==_normalize(query.category)]
    if query.subcategory: rows=[r for r in rows if _normalize(r.get('subcategory') or '')==_normalize(query.subcategory)]
    if query.private_category: rows=[r for r in rows if _exact_label(r.get('category'))==_exact_label(query.private_category)]
    if query.merchant or query.recipient:
        name = query.merchant or query.recipient
        rows=[r for r in rows if _exact_label(r.get('merchant'))==_exact_label(name)]
    if query.account: rows=[r for r in rows if _exact_label(r.get('account'))==_exact_label(query.account)]
    if query.source:
        prefix = 'gmail:' if _normalize(query.source)=='gmail' else 'pdf:'
        rows=[r for r in rows if str(r.get('id','')).startswith(prefix)]
    if query.small: rows=[r for r in rows if r['amount_cents']<500]
    total=sum(r['amount_cents'] for r in rows)
    days=(date.fromisoformat(end)-date.fromisoformat(start)).days+1
    label=query.subcategory or query.category or ('gastos menores de $5,00' if query.small else 'gastos')
    if query.category and query.subcategory:
        label=f'{query.subcategory} (categoría {query.category})'
    if query.small and (query.category or query.subcategory):
        label+=' con importe menor de $5,00'
    applied = []
    if query.private_category: applied.append('categoría '+query.private_category)
    if query.merchant or query.recipient: applied.append('descripción exacta '+(query.merchant or query.recipient))
    if query.account: applied.append('cuenta '+query.account)
    if query.source: applied.append('fuente '+query.source)
    if applied: label += ' · ' + ' · '.join(applied)
    unit = 'movimiento' if len(rows) == 1 else 'movimientos'
    base=f'Del {start} al {end}, encontré {money(total)} en {label} ({len(rows)} {unit}).'
    if query.operation=='average':
        factor={'day':Decimal(1),'week':Decimal(7),'month':Decimal('30.436875')}[query.frequency]
        avg=int((Decimal(total)*factor/Decimal(days)).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
        unit={'day':'día','week':'semana','month':'mes medio de 30,436875 días'}[query.frequency]
        text=f'{base} En {days} días, el promedio es {money(avg)} por {unit}.'
        detail=f'{money(total)} ÷ {days} días × {factor}; incluye días sin movimientos. Es una media del intervalo, no una predicción.'
    elif query.operation=='simulation':
        if query.percentage is not None:
            savings=int((Decimal(total)*Decimal(query.percentage)/100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
            detail=f'{money(total)} × {query.percentage} % = {money(savings)}.'
        else:
            savings=min(total,query.amount_cents);detail=f'Reducción solicitada: {money(query.amount_cents)}; limitada al gasto observado.'
        text=f'{base} Si reduces ese gasto en {money(savings)}, ahorrarías {money(savings)} en un período equivalente y gastarías {money(total-savings)}. Es una simulación, no una garantía.'
    elif query.operation=='list':
        rows.sort(key=lambda r: (r['tx_date'],r['amount_cents']) if query.order=='date' else (r['amount_cents'],r['tx_date']),reverse=query.direction=='descending')
        selected=rows[:query.limit]
        entries=[f"- {r['tx_date']} · {r.get('merchant') or 'Sin descripción'} · {money(r['amount_cents'])}" for r in selected]
        order_label = ('más recientes' if query.direction == 'descending' else 'más antiguos') if query.order == 'date' else ('de mayor importe' if query.direction == 'descending' else 'de menor importe')
        text=base+f' Estos son los {len(selected)} movimientos {order_label}:\n'+'\n'.join(entries)
        detail=f'Se ordenaron {len(rows)} movimientos individuales y se muestran hasta {query.limit}.'
    else: text=base;detail=f'Suma de {len(rows)} movimientos con la subcategoría indicada.'
    text+=' Fuentes: movimientos incluidos de extractos verificados y avisos confirmados; se excluyen provisionales, duplicados vinculados y transferencias internas identificadas. La cobertura puede ser incompleta.'
    if query.account: text+=' Los avisos sin cuenta identificada no se incluyen en ese filtro.'
    if query.merchant or query.recipient: text+=' La descripción exacta no demuestra por sí sola la identidad de una persona.'
    if snap['audit']['gaps']:
        text+=' Algunos análisis agrupados excluyen extractos con diferencias en sus cabeceras; por eso sus totales pueden ser menores que esta consulta.'
    if requested_end>end: text+=f' Período solicitado hasta {requested_end}; consulté solo hasta {end}.'
    return {'status':'PARTIAL' if snap['audit']['gaps'] or snap['audit']['provisional'] or snap['audit']['uncertain'] else 'VERIFIED','natural_reply':text,'calculation_details':detail,'period':{'start':start,'end':requested_end},'effective_period':{'start':start,'end':end},'semantic_contract':asdict(query),'tool':'canonical_filtered_query','matched_count':len(rows),'matched_total_cents':total}


def interpret_with_deepseek(provider, owner, conversation, text, baseline, previous=None):
    """Ask DeepSeek for a plan and reject disagreements with explicit constraints.

    The provider applies a fail-closed privacy abstraction before transmission.
    The ledger is never included. Uncertainty or disagreement means no execution.
    """
    from contracts.types import loads_strict_json
    import json
    if getattr(provider, 'name', None) != 'deepseek' or getattr(provider, 'external_financial_data_allowed', True) is not False:
        return None, 'provider_unavailable'
    properties={
        'operation':{'type':'string','enum':['sum','average','simulation','list','unsupported']},
        'category':{'type':['string','null']},'subcategory':{'type':['string','null']},
        'merchant':{'type':['string','null']},'recipient':{'type':['string','null']},
        'account':{'type':['string','null']},'source':{'type':['string','null']},'private_category':{'type':['string','null']},
        'frequency':{'type':['string','null'],'enum':['day','week','month',None]},
        'order':{'type':['string','null'],'enum':['amount','date',None]},
        'direction':{'type':'string','enum':['ascending','descending']},
        'limit':{'type':['integer','null']},'percentage':{'type':['string','null']},
        'amount_cents':{'type':['integer','string','null']},'small':{'type':'boolean'},
        'other_filter':{'type':'boolean'},'continuation':{'type':'boolean'}
    }
    schema={'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}
    system=('Interpreta la solicitud financiera como JSON. No calcules ni inventes datos. '
      'Operaciones admitidas: sum, average, simulation y list; usa unsupported para otras. '
      'Snacks y Almuerzos son subcategorías; Transporte, Alimentación y Sin clasificar son categorías. '
      'Pasajes y movilidad son variantes de Transporte; refrigerios y bocadillos son variantes de Snacks. '
      'Si solo se menciona una subcategoría deja category=null, no infieras la categoría; '
      'hormiga significa small=true, no significa Snacks. Para promedio indica frecuencia. '
      'Para simulación porcentaje como texto numérico o cantidad en centavos. '
      'Las referencias opacas se asignan al campo con el mismo tipo: merchant, recipient, account, source o private_category. '
      'En anterior, los campos terminados en _ref designan filtros anteriores y se deben conservar solo en una continuación. '
      'other_filter=true si se pide un filtro no representado, incluido sender. '
      'continuation=true cuando la solicitud depende de la pregunta anterior; '
      'si la acción omite su objeto y hay contexto anterior, es una continuación '
      'y el objeto procede de anterior. Una pregunta que especifica otro tema es independiente. '
      'Cuando se pide una reducción o simulación sin categoría y anterior contiene una categoría o subcategoría, '
      'marca continuation=true y conserva esos filtros en el plan. '
      'Para cada campo no solicitado usa null, incluidos los filtros de entidades. '
      'Para una simulación por porcentaje, amount_cents=null y percentage contiene solo el número sin %; '
      'para un total no hay limit, order ni frequency. Un mes como período no indica frecuencia mensual. '
      'direction es descending salvo que se pida ascendente. '
      'No agregues ningún filtro que no aparezca en la solicitud o en un seguimiento explícito. '
      'Devuelve todos los campos requeridos y respeta exactamente los valores enumerados de este esquema: '
      + json.dumps(schema, ensure_ascii=False, separators=(',', ':')))
    def validate(plan):
        if not isinstance(plan,dict) or set(plan)!=set(properties): return 'invalid_schema'
        # A stray sort key on a scalar result has no mathematical effect. Only
        # normalize it when the request does not ask for ordering or ranking.
        if (baseline is not None and baseline.operation in ('sum','average','simulation')
                and baseline.order is None and plan.get('order') == 'amount'
                and not re.search(r'\b(?:orden\w*|mayor\w*|menor\w*|ranking|top|primer\w*|principales|altos?|bajos?)\b', _normalize(text))):
            plan['order'] = None
        if (baseline is not None and baseline.operation in ('sum','simulation','list')
                and baseline.frequency is None and plan.get('frequency') in ('day','week','month')
                and not re.search(r'\b(?:diari\w*|semanal\w*|mensual\w*|por dia|por semana|por mes|cada dia|cada semana|cada mes)\b', _normalize(text))):
            plan['frequency'] = None
        # Resolve explicit ellipsis only from the immediately preceding validated
        # contract, and only when the independent contract expects that filter.
        if plan.get('continuation') is True and isinstance(previous, dict) and baseline is not None:
            for field in ('category', 'subcategory','merchant','recipient','account','source','private_category'):
                if plan.get(field) is None and previous.get(field) and getattr(baseline, field) == previous[field]:
                    plan[field] = previous[field]
            if plan.get('small') is False and previous.get('small') is True and baseline.small:
                plan['small'] = True
        if plan['operation']=='unsupported' or plan['other_filter'] is not False: return 'unsupported'
        if plan['operation'] not in ('sum','average','simulation','list') or type(plan['small']) is not bool or type(plan['continuation']) is not bool: return 'invalid_plan'
        if plan['direction'] not in ('ascending','descending') or plan['frequency'] not in (None,'day','week','month') or plan['order'] not in (None,'amount','date'): return 'invalid_plan'
        if plan['limit'] is not None and (type(plan['limit']) is not int or not 1<=plan['limit']<=50): return 'invalid_plan'
        if plan['amount_cents'] is not None and (type(plan['amount_cents']) is not int or plan['amount_cents']<0): return 'invalid_plan'
        if plan['percentage'] is not None:
            if not isinstance(plan['percentage'],str) or not re.fullmatch(r'\d+(?:\.\d+)?',plan['percentage']) or not Decimal(0)<=Decimal(plan['percentage'])<=Decimal(100): return 'invalid_plan'
        if plan['operation']=='average' and plan['frequency'] is None: return 'missing_frequency'
        if plan['operation']=='simulation' and ((plan['percentage'] is None)==(plan['amount_cents'] is None)): return 'missing_simulation_parameter'
        if plan['operation']=='list' and (plan['limit'] is None or plan['order'] is None): return 'missing_list_parameter'
        if baseline is None: return 'unverified_request'
        if baseline.unsupported_filter: return 'unsupported'
        for field in ('operation','category','subcategory','merchant','recipient','account','source','private_category','frequency','order','direction','limit','percentage','amount_cents','small'):
            expected=getattr(baseline,field)
            actual=plan[field]
            if field in ('category','subcategory','merchant','recipient','account','source','private_category') and isinstance(actual,str) and isinstance(expected,str):
                if _normalize(actual)!=_normalize(expected): return 'constraint_mismatch:'+field
            elif actual!=expected: return 'constraint_mismatch:'+field
        return None

    error = None
    for attempt in range(2):
        payload={'solicitud':text,'anterior':previous or None}
        if error:
            payload['revision']={'error':error, 'instruccion':'Revisa la solicitud original y corrige el plan. No inventes filtros ni valores.'}
        try:
            response=provider.chat_decision(owner_id=owner,conversation_id=conversation,system_prompt=system,
                user_payload=payload,schema=schema,timeout_s=40)
            plan=loads_strict_json(response.content,max_bytes=8192)
            error=validate(plan)
        except PermissionError:
            return None, 'privacy_blocked'
        except Exception:
            error='local_model_error'
        if error is None:
            return baseline,'verified_deepseek'
    return None,error
