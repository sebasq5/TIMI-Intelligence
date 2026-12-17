"""Fail-closed abstraction of personal prompts for the external planner.

Only an enumerated vocabulary is transmitted. Unknown words and numerical values
are not guesses: callers must request clarification instead of sending them.
"""
import re
import unicodedata
import datetime
from decimal import Decimal, InvalidOperation

_ALLOWED = set('''hola timi que como cuanto cuantos cuanta cuantas cual cuales mi mis me yo he le les a al de del el la los las un una unos unas en por para con sin y o este esta estos estas anterior pasado pasada ultimos ultimas durante desde hasta hoy ayer semana semanas mes meses dia dias ano fecha indicado indicada diario diaria diarios diarias semanal semanalmente mensual mensualmente gastos gasto gaste gastado egresos ingreso ingresos recibi recibido saldo flujo neto ahorro ahorrar ahorre simula simular simulacion reducir reduccion calcular calcula calculo calculos consulta consultar muestra muestrame mostrar lista listar listame principales mayor mayores menor menores altos alto bajos bajo orden ordena ordenados ranking top promedio media total suma suman compara comparacion compara comparar ver revisa revisar analiza analizar resumen habitos recurrentes suscripciones suscripcion oportunidad oportunidades recomendaciones recomendacion dinero transporte transportes movilidad pasaje pasajes alimentacion alimento alimentos comida comidas almuerzo almuerzos snacks snack refrigerios refrigerio bocadillos bocadillo categoria categorias subcategoria subcategorias clasificar clasificados identificados identificadas cuenta cuentas fuente fuentes comercio comercios destinatario destinatarios beneficiario beneficiarios quien quienes enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre explicame explicalo facil mas facil detalles ayuda necesito quiero saber finanzas presupuesto presupuestos ambos todas todo'''.split())
_ALLOWED.update('es fue son han tengo tengo quiero mis al del vez bien necesito revisar saber ciento porcentaje importe importes movimiento movimientos operacion operaciones uno una dos tres cuatro cinco diez veinte referencia'.split())
_ALLOWED.update('contable resume verifica excedi agrega luego despues determina mediante alerta registra registrar define definir consultalo presupuesto pequeno pequena mismo misma otro otra si lo dame'.split())


def abstract_personal_request(payload):
    if type(payload) is not dict or not set(payload) <= {'solicitud', 'contexto', 'anterior', 'revision', 'observaciones'}:
        raise PermissionError('No puedo enviar esa consulta sin exponer información privada. Reformúlala con términos generales.')
    text = payload.get('solicitud')
    if type(text) is not str or len(text) > 1500:
        raise PermissionError('No puedo abstraer esa consulta de forma segura.')
    normalized = ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(c))
    if 'referenciamarcador' in normalized:
        raise PermissionError('Marcador reservado.')
    local = {}
    markers = {}
    from security.entity_spans import mentions
    try:
        entities = mentions(normalized)
    except ValueError as exc:
        raise PermissionError(str(exc)) from exc
    if entities:
        chunks = []
        cursor = 0
        for start, end, kind, value in entities:
            if len(markers) >= 12:
                raise PermissionError('Demasiadas referencias para abstraer.')
            marker = 'referenciamarcador' + chr(ord('a') + len(markers))
            markers[marker] = (kind, value)
            chunks.extend((normalized[cursor:start], 'referencia ' + marker))
            cursor = end
        chunks.append(normalized[cursor:])
        normalized = ''.join(chunks)
    if '"' in normalized:
        raise PermissionError('No puedo identificar con seguridad el texto entre comillas.')
    percentages = list(re.finditer(r'(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(?:%|por\s+ciento\b)', normalized))
    if len(percentages) > 1:
        raise PermissionError('No puedo abstraer varios porcentajes de forma segura.')
    if percentages:
        try:
            value = Decimal(percentages[0].group(1).replace(',', '.'))
            if not 0 <= value <= 100: raise InvalidOperation
        except InvalidOperation:
            raise PermissionError('Porcentaje inválido.') from None
        local['percentage'] = str(value)
        normalized = normalized[:percentages[0].start()] + '25 por ciento' + normalized[percentages[0].end():]
    # Replace complete dates and months with request-local opaque references.
    # The markers are replaced with random IDs only after residual validation.
    def capture_amount(match):
        raw = (match.group(1) or match.group(2)).replace(',', '.')
        try:
            value = Decimal(raw)
            if not 0 < value <= Decimal('1000000') or value.as_tuple().exponent < -2:
                raise InvalidOperation
        except InvalidOperation:
            raise PermissionError('Importe inválido.') from None
        if len(markers) >= 12:
            raise PermissionError('Demasiados valores para abstraer.')
        marker = 'referenciamarcador' + chr(ord('a') + len(markers))
        markers[marker] = ('amount', format(value, '.2f'))
        return 'importe ' + marker
    normalized = re.sub(r'(?:\busd\s*|\$\s*)(\d+(?:[.,]\d{1,2})?)\b|(?<![\d.,])(\d+(?:[.,]\d{1,2})?)\s*(?:usd|dolares?)\b', capture_amount, normalized)
    def capture_date(match):
        value = match.group(0)
        kind = 'date' if len(value) == 10 else 'month'
        try:
            datetime.date.fromisoformat(value if kind == 'date' else value + '-01')
        except ValueError:
            raise PermissionError('Fecha inválida.') from None
        if len(markers) >= 12:
            raise PermissionError('Demasiadas fechas para abstraer.')
        marker = 'referenciamarcador' + chr(ord('a') + len(markers))
        markers[marker] = (kind, value)
        return 'fecha ' + marker
    # Only markers generated by the extraction above are permitted.
    if any(word.startswith('referenciamarcador') and word not in markers for word in re.findall(r'[a-z]+', normalized)):
        raise PermissionError('Marcador reservado.')
    normalized = re.sub(r'\b20\d{2}-\d{2}(?:-\d{2})?\b', capture_date, normalized)
    if markers:
        local['references'] = markers
    normalized = re.sub(r'\b20\d{2}\b', 'ano indicado', normalized)
    # The constant below is a synthetic placeholder, never a user amount.
    normalized = normalized.replace('25 por ciento', 'porcentaje indicado') if percentages else normalized
    if re.search(r'\d|[%@$#_<>/\\]', normalized):
        raise PermissionError('No puedo enviar importes, fechas numéricas o identificadores a un proveedor externo.')
    words = re.findall(r'[a-z]+', normalized)
    if not words or any(word not in _ALLOWED and word not in markers for word in words):
        raise PermissionError('La consulta puede contener nombres o datos privados. No la envié al proveedor externo.')
    # Spelled-out numbers are only safe as requested result limits; otherwise
    # they might disclose a monetary amount.
    number_words = {'uno','dos','tres','cuatro','cinco','diez','veinte'}
    if any(word in number_words and (index + 1 >= len(words) or words[index+1] not in {'gastos','movimientos','operaciones'}) for index,word in enumerate(words)):
        raise PermissionError('No puedo abstraer una cantidad de forma segura.')
    if any(word in {'cuenta','cuentas','fuente','fuentes','comercio','comercios','destinatario','destinatarios','beneficiario','beneficiarios'} for word in words):
        raise PermissionError('No puedo abstraer una fuente o identidad sin riesgo de revelar datos privados.')
    safe = {'solicitud': ' '.join(words)}
    if percentages:
        safe['solicitud'] = safe['solicitud'].replace('porcentaje indicado', '25 por ciento')
    previous = payload.get('anterior')
    if previous is not None:
        keys = {'operation','movement_type','category','subcategory','frequency','order','direction','limit','percentage','amount_cents','small','unsupported_filter'}
        entity_keys = {'merchant','recipient','account','source','private_category'}
        if type(previous) is not dict or not keys <= set(previous) or not set(previous) <= keys | entity_keys:
            raise PermissionError('No puedo abstraer el contexto anterior de forma segura.')
        enums = {'operation':{'sum','average','simulation','list'}, 'movement_type':{'EXPENSE','INCOME'},
            'category':{None,'Transporte','Alimentación','Sin clasificar'}, 'subcategory':{None,'Snacks','Almuerzos','Transporte'},
            'frequency':{None,'day','week','month'}, 'order':{None,'amount','date'}, 'direction':{'ascending','descending'}}
        if any(previous.get(k) not in values for k,values in enums.items()) or type(previous['small']) is not bool or type(previous['unsupported_filter']) is not bool:
            raise PermissionError('No puedo abstraer los filtros anteriores de forma segura.')
        if previous['amount_cents'] is not None or (previous['limit'] is not None and (type(previous['limit']) is not int or not 1 <= previous['limit'] <= 50)):
            raise PermissionError('No puedo abstraer el contexto anterior de forma segura.')
        previous = dict(previous)
        for field,kind in (('merchant','merchant'),('recipient','recipient'),('account','account'),('source','source'),('private_category','category')):
            value = previous.get(field)
            if value is not None:
                if not isinstance(value,str) or not value.strip() or len(value)>120 or any(ord(c)<32 for c in value) or len(markers)>=12:
                    raise PermissionError('No puedo abstraer la entidad anterior de forma segura.')
                marker = 'referenciamarcador' + chr(ord('a') + len(markers))
                markers[marker] = (kind, value)
                previous[field + '_ref'] = marker
            previous.pop(field, None)
        if markers:
            local['references'] = markers
        if previous['percentage'] is not None:
            if not isinstance(previous['percentage'],str) or not re.fullmatch(r'\d+(?:\.\d+)?', previous['percentage']) or not 0 <= Decimal(previous['percentage']) <= 100:
                raise PermissionError('No puedo abstraer el porcentaje anterior de forma segura.')
            local.setdefault('percentage', previous['percentage'])
            previous['percentage'] = '25'
        safe['anterior'] = previous
    if 'observaciones' in payload:
        observations = payload['observaciones']
        tools = {'registrar_movimiento','consultar_saldo','resumen_por_categoria','definir_presupuesto','consultar_presupuesto','alerta_de_exceso'}
        if type(observations) is not list or len(observations) > 12:
            raise PermissionError('Observaciones no seguras.')
        for index, item in enumerate(observations, 1):
            if type(item) is not dict or set(item) != {'ref','herramienta','estado'} or item['ref'] != index or item['herramienta'] not in tools or item['estado'] not in ('disponible','error'):
                raise PermissionError('Observaciones no seguras.')
        safe['observaciones'] = observations
    if 'contexto' in payload:
        if type(payload['contexto']) is not bool: raise PermissionError('Contexto no seguro.')
        safe['contexto'] = payload['contexto']
    revision = payload.get('revision')
    if revision is not None:
        if type(revision) is not dict or revision.get('error') not in {'invalid_schema','invalid_plan','unsupported','missing_frequency','missing_simulation_parameter','missing_list_parameter','unverified_request','constraint_mismatch:operation','constraint_mismatch:category','constraint_mismatch:subcategory','constraint_mismatch:frequency','constraint_mismatch:order','constraint_mismatch:direction','constraint_mismatch:limit','constraint_mismatch:percentage','constraint_mismatch:amount_cents','constraint_mismatch:small'}:
            raise PermissionError('No puedo abstraer la revisión de forma segura.')
        safe['revision'] = {'error': revision['error']}
    return safe, local


def abstract_personal_payload(payload):
    return abstract_personal_request(payload)[0]
