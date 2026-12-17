"""Local arithmetic for category, spending habits and savings explanations."""
import datetime as dt
import re
from agent.interpreter import _normalize
from agent.personal_agent import rolling_period
from agent.personal_narrative import money


def intent(text):
    n=_normalize(text)
    if re.search(r'\b(?:hormiga|pequenos gastos|gastos pequenos|snacks|bocadillos)\b',n): return 'small'
    if re.search(r'\b(?:almuerz\w*|comidas? del mediodia)\b',n): return 'lunch'
    if re.search(r'\b(?:semanalmente|por semana|promedio semanal|media semanal)\b',n) and re.search(r'\b(?:gasto|gastos|gaste|gastado)\b',n): return 'weekly'
    if re.search(r'\b(?:ahorrar|ahorro|recomendaciones? de ahorro)\b',n): return 'saving'
    if re.search(r'\b(?:alimentacion|alimentos|comidas?|comer)\b',n) and re.search(r'\b(?:gasto|gastos|gaste|gastado|cuanto|cuantos)\b',n): return 'food'
    if re.search(r'\b(?:transporte|transportes|pasajes?|movilidad)\b',n) and re.search(r'\b(?:gasto|gastos|gaste|gastado|cuanto|cuantos)\b',n): return 'transport'
    if re.search(r'\bapoyo familiar\b',n): return 'family'
    return None


def answer(engine,owner,which,period,today):
    start, requested_end=period or rolling_period(today)
    end=min(requested_end,today.isoformat())
    if start>end: return {'status':'NO_DATA','natural_reply':'Ese período aún no comienza.'}
    snap=engine.snapshot(owner,start,end)
    if snap['audit']['errors']: return {'status':'INCONSISTENT','natural_reply':'Encontré datos contradictorios y necesito revisarlos antes de calcular.'}
    rows=[r for r in snap['records'] if r['tx_type']=='EXPENSE']
    warnings=bool(snap['audit']['gaps'] or snap['audit']['provisional'] or snap['audit']['uncertain'])
    period_text=f'Del {start} al {end}'
    caveat=' Hay datos incompletos o movimientos pendientes, por lo que la cifra puede cambiar.' if warnings else ''
    if requested_end>end: caveat+=f' El período pedido termina el {requested_end}; aún no puedo observar días futuros.'
    if which in ('food','transport','lunch','family'):
        if which=='family': selected=[r for r in snap['records'] if r['tx_type']=='INCOME' and (_normalize(r['category'])=='apoyo familiar' or _normalize(r.get('subcategory') or '')=='apoyo familiar')]; label='apoyo familiar recibido'
        elif which=='lunch': selected=[r for r in rows if _normalize(r.get('subcategory') or '')=='almuerzos'];label='almuerzos identificados con tus reglas'
        else:
            wanted='alimentacion' if which=='food' else 'transporte';selected=[r for r in rows if _normalize(r['category'])==wanted];label='alimentación' if which=='food' else 'transporte'
        total=sum(r['amount_cents'] for r in selected)
        unit='movimiento' if len(selected)==1 else 'movimientos'
        text=f'{period_text}, encontré {money(total)} en {label}, en {len(selected)} {unit}.' if selected else f'{period_text}, no encontré movimientos identificados como {label}.'
        if which=='lunch' and selected: text+=' Los importes se clasifican como almuerzos según la regla que me indicaste; no prueban el contenido de cada compra.'
        detail=f'Suma local de {len(selected)} movimientos incluidos en {label}. No se modifican importes ni fechas.'
    elif which=='weekly':
        days=(dt.date.fromisoformat(end)-dt.date.fromisoformat(start)).days+1
        total=sum(r['amount_cents'] for r in rows); weekly=round(total*7/days)
        text=f'{period_text}, gastaste {money(total)} en {days} días. Eso equivale a un promedio de {money(weekly)} por semana.'
        detail=f'{money(total)} ÷ {days} días × 7; se incluyen los días sin movimientos. Es una media del intervalo, no una predicción.'
    else:
        small=[r for r in rows if 0<r['amount_cents']<500]
        total=sum(r['amount_cents'] for r in small);days=len({r['tx_date'] for r in small})
        if small:
            unit='gasto' if len(small)==1 else 'gastos'; day_unit='día' if days==1 else 'días'
            degree='menor' if len(small)==1 else 'menores'
            text=f'{period_text}, encontré {len(small)} {unit} {degree} de $5,00 en {days} {day_unit}: suman {money(total)}. Son pistas de gastos hormiga, no necesariamente gastos evitables.'
            from collections import Counter
            categories=Counter()
            for row in small: categories[row.get('category') or 'Sin clasificar']+=row['amount_cents']
            main_category,main_total=categories.most_common(1)[0]
            interval_days=(dt.date.fromisoformat(end)-dt.date.fromisoformat(start)).days+1
            frequency=f'{len(small)*7/interval_days:.1f}'.replace('.',',')
            text+=f' En promedio son {frequency} por semana; {money(main_total)} corresponde a {main_category.lower()}.'
            if which=='saving':
                avg=round(total/len(small));text+=f' Si uno de esos gastos fuera prescindible, omitir uno similar podría liberar alrededor de {money(avg)} por ocasión. Revisa primero cuáles quieres mantener.'
        else: text=f'{period_text}, no encontré gastos menores de $5,00 en los registros incluidos. Necesito más datos para recomendar una cantidad concreta.'
        detail='Suma de gastos incluidos de importe positivo menor de $5,00; se cuentan sus fechas. No se requiere hora de operación.'
        if which=='saving':
            from finance.habits import analyze
            recurring=analyze(rows)['habits']
            possible=[h for h in recurring if h['possible_subscription']]
            if possible:
                text+=f' También encontré {len(possible)} posibles suscripciones por cargos mensuales iguales; confirma con el comercio si siguen activas.'
            elif recurring:
                text+=f' Detecté {len(recurring)} patrones de pagos repetidos, pero no hay evidencia suficiente para llamarlos suscripciones.'
    return {'status':'PARTIAL' if warnings else 'VERIFIED','natural_reply':text+caveat,'calculation_details':detail,'period':{'start':start,'end':requested_end},'effective_period':{'start':start,'end':end}}
