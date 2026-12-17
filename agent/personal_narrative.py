"""Local rendering only. No model-generated financial figures or advice."""

from datetime import date, timedelta


def money(cents):
    return (
        "−" if cents < 0 else ""
    ) + f"${abs(cents) // 100:,}.{abs(cents) % 100:02d}".translate(
        str.maketrans(".,", ",.")
    )


def render_groups(result, requested, effective, audit):
    labels = {'recipient':'destinatario descrito', 'merchant':'comercio descrito',
              'category':'categoría', 'subcategory':'subcategoría', 'account':'cuenta'}
    dimension = result['dimension']
    lines = [f"Para el período solicitado del {requested['start']} al {requested['end']}, revisé movimientos hasta {effective['end']}. La cobertura de los datos puede ser incompleta."]
    if not result['groups']:
        lines.append('No encontré gastos incluidos para ese período y filtro. Puede faltar información.')
    else:
        lines.append(f"Gastos agrupados por {labels[dimension]} · total incluido {money(result['total_cents'])}:")
        for item in result['groups']:
            pct = f"{item['percentage']:.1f}".replace('.', ',')
            operations = 'operación' if item['count'] == 1 else 'operaciones'
            lines.append(f"- **{item['name']}**: {money(item['amount_cents'])} · {item['count']} {operations} · {pct} % del gasto incluido")
        if result['limit'] and result['group_count'] > result['limit']:
            lines.append(f"Muestro {result['limit']} de {result['group_count']} grupos; el porcentaje usa todos los gastos incluidos.")
    if dimension in ('recipient', 'merchant'):
        lines.append('Agrupo descripciones exactas por entidad; una descripción no demuestra la identidad de una persona y los nombres distintos no se unen.')
    if dimension == 'account':
        lines.append('La cuenta no está disponible de forma fiable para todos los movimientos; no la deduzco.')
    if audit['gaps'] or audit['provisional'] or audit['uncertain']:
        lines.append('Hay información incompleta o movimientos por revisar; quedan fuera de este cálculo.')
    return '\n\n'.join(lines)


def render(snap, tools, explain=False):
    f = snap["facts"]
    u = snap["provisional_and_uncertainty"]
    start, end = snap["period"]["start"], snap["period"]["end"]
    if snap["audit"]["errors"]:
        return "Hay registros contradictorios. Suspendí el cálculo. Los identificadores están en los detalles técnicos."
    lines = [f"Del {start} al {end}, ambos incluidos."]
    if explain:
        lines.append(
            "Para calcular el flujo resté los egresos de los ingresos. Aparté las coincidencias dudosas y las transferencias internas."
        )
        if f["expense_count"] and f["largest"] * 3 >= f["total_expense_cents"]:
            lines.append(
                f"Un solo cargo de {money(f['largest'])} representa al menos un tercio del gasto. Por eso conviene distinguirlo de los cargos que se repiten antes de estimar un presupuesto habitual."
            )
    if "resumen_financiero" in tools:
        if not snap["records"]:
            lines.append("No hay movimientos suficientes para calcular el flujo.")
        else:
            lines.append(
                f"En los registros incluidos hay {money(f['total_income_cents'])} de ingresos y {money(f['total_expense_cents'])} de egresos. El flujo neto es {money(f['net_flow_cents'])}. No equivale al saldo ni al ahorro disponible."
            )
        if u["statement_gaps"] and snap["records"]:
            pdf, gmail = snap["provenance"]["pdf"], snap["provenance"]["gmail"]
            lines.append(
                f"Los extractos aportan {money(pdf['INCOME'])} de ingresos y {money(pdf['EXPENSE'])} de egresos desglosados. Gmail aporta {money(gmail['INCOME'])} y {money(gmail['EXPENSE'])}, respectivamente."
            )
        if snap["audit"]["provisional"]:

            def interval(key):
                return " a ".join(map(money, u[key + "_interval_cents"]))

            lines.append(
                f"Si se incluyen los candidatos pendientes con importe y tipo conocidos, los ingresos van de {interval('income')} y los egresos de {interval('expense')}. El flujo iría de {interval('net')}. Estos rangos solo cubren las filas cuantificables."
            )
    if "gastos_por_rubro" in tools or "gastos_recurrentes" in tools:
        n, total = f["expense_count"], f["total_expense_cents"]
        if not total:
            lines.append(
                "No encontré egresos cuantificables en este conjunto. Esto no prueba que no hayas gastado."
            )
        else:
            days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
            lines.append(
                f"Registraste {n} gastos en {f['active_days']} de {days} días. El mayor fue de {money(f['largest'])} y concentra el {100 * f['largest'] / total:.1f}% de los egresos."
            )
            cats = f["top_expense_categories"]
            lines.append(
                " · ".join(
                    f"{r['description']} {money(r['amount_cents'])}" for r in cats
                )
                + "."
            )
            unknown = sum(
                r["amount_cents"] for r in cats if r["description"] == "Sin clasificar"
            )
            if unknown:
                lines.append(
                    f"Falta clasificar el {100 * unknown / total:.1f}% del importe. Revisa primero esos cargos antes de concluir qué categoría domina."
                )
            else:
                lines.append(f"El mayor rubro registrado es {cats[0]['description']}.")
            if "gastos_recurrentes" in tools:
                recurring = f["recurring_expenses"]
                if recurring:
                    lines.append(
                        "Nombres repetidos en días distintos: "
                        + ", ".join(
                            f"{r['description']} ({r['count']} cargos por {money(r['total_cents'])} en total)"
                            for r in recurring
                        )
                        + "."
                    )
                else:
                    lines.append(
                        "No hay suficientes nombres repetidos en días distintos para establecer un patrón."
                    )
                subs = [r["description"] for r in recurring if r["monthly"]]
                if subs:
                    lines.append(
                        "Posible suscripción en "
                        + ", ".join(subs)
                        + ". Hay al menos tres cobros iguales separados por 25 a 35 días. Comprueba si sigues usando el servicio antes de considerar un recorte."
                    )
                elif recurring:
                    lines.append(
                        "Revisa los cargos repetidos para detectar servicios que ya no uses. La repetición por sí sola no demuestra una suscripción."
                    )
                if f["threshold"] is not None:
                    lines.append(
                        f"{f['unusual_expenses_count']} gastos superan tres veces la mediana del período. Revisa si fueron excepcionales antes de usarlos para estimar tu gasto habitual."
                    )
    if "evolucion_mensual" in tools:
        full = []
        for ym, m in f["by_month"].items():
            first = date.fromisoformat(ym + "-01")
            last = (first.replace(day=28) + timedelta(days=4)).replace(
                day=1
            ) - timedelta(days=1)
            partial = first.isoformat() < start or last.isoformat() > end
            lines.append(
                f"{ym}"
                + (" (parcial)" if partial else "")
                + f" · ingresos {money(m['income_cents'])} · egresos {money(m['expense_cents'])}."
            )
            if not partial:
                full.append((ym, m["expense_cents"]))
        if len(full) > 1:
            (a, x), (b, y) = full[-2:]
            lines.append(
                f"Entre {a} y {b} los egresos registrados "
                + (
                    f"{'subieron' if y > x else 'bajaron'} {money(abs(y - x))}."
                    if x != y
                    else "se mantuvieron iguales."
                )
            )
    if "transferencias_internas" in tools:
        lines.append(
            f"Transferencias internas excluidas del flujo: {money(f['internal_transfer_cents'])}."
        )
    if "saldos_historicos_verificados" in tools:
        balances = f["latest_verified_historical_balances"]
        lines.append(
            "Saldos documentales, no actuales: "
            + (
                ", ".join(
                    f"{b['account']} ({b['cutoff_date']}): {money(b['closing_balance_cents'])}"
                    for b in balances
                )
                or "sin extractos aplicables"
            )
            + "."
        )
    if u["zero_rows"]:
        lines.append(
            f"Excluí {u['zero_rows']} filas documentales con importe cero del recuento de gastos."
        )
    if u["statement_gaps"]:
        lines.append(
            f"Datos parciales. En {u['statement_gaps']} comparaciones los importes de cabecera no coinciden con las filas extraídas. El desglose puede omitir operaciones. No sumé las cabeceras porque podrían duplicar correos."
        )
    if (
        "calidad_y_pendientes" in tools
        or u["incomplete_count"]
        or u["pending_review_count"]
    ):
        lines.append(
            f"En el período hay {u['pending_review_count']} pendientes, {u['incomplete_count']} incompletos. Posibles duplicados: {u['duplicate_candidates_count']}."
        )
    if u["unquantified"] > 0:
        lines.append(
            f"Quedaron fuera de los intervalos {u['unquantified']} registros sin importe o sin tipo de ingreso o egreso definido."
        )
    if u["uncertain_dates"]:
        lines.append(
            f"Aparte, {u['uncertain_dates']} registros sin fecha fiable no se asignaron a ningún mes."
        )
    return "\n\n".join(lines)


def render_personal(snap, tools, level="simple"):
    """Render verified facts in everyday language while preserving uncertainty."""
    if level == "technical":
        return render(snap, tools, explain=True)
    if snap["audit"]["errors"]:
        return "Encontré información contradictoria y todavía no puedo calcular un total fiable."
    facts = snap["facts"]
    u = snap["provisional_and_uncertainty"]
    start, end = snap["period"]["start"], snap["period"]["end"]
    lines = []
    if level == "easier":
        if not snap["records"]:
            return "Aún no tengo suficientes movimientos para explicarlo. Revisa tus cuentas y vuelve a preguntarme."
        income, expense = facts["total_income_cents"], facts["total_expense_cents"]
        if "resumen_financiero" in tools:
            lines.append(f"Piensa en dos montones: recibiste {money(income)} y gastaste {money(expense)} entre {start} y {end}.")
            difference = income - expense
            lines.append((f"Te entraron {money(difference)} más de lo que salió." if difference > 0 else f"Salieron {money(-difference)} más de lo que entró." if difference < 0 else "Entró y salió la misma cantidad.") + " Esa diferencia no es tu saldo bancario ni dinero ahorrado necesariamente.")
        elif "gastos_por_rubro" in tools or "gastos_recurrentes" in tools:
            cats = facts["top_expense_categories"]
            lines.append("Entre " + start + " y " + end + " encontré estos gastos: " + (", ".join(c["description"] + " " + money(c["amount_cents"]) for c in cats) if cats else "ninguno con importe disponible") + ".")
            if any(c["description"] == "Sin clasificar" for c in cats):
                lines.append("Parte de los gastos no tiene categoría. Por eso no sé con seguridad en qué gastas más.")
        else:
            lines.append("Consulté tus movimientos del " + start + " al " + end + ". Los detalles muestran lo que pude comprobar.")
        if u["statement_gaps"] or snap["audit"]["provisional"] or u["uncertain_dates"]:
            lines.append("Todavía faltan datos o movimientos por revisar, así que la imagen puede cambiar.")
        return "\n\n".join(lines)
    if "resumen_financiero" in tools:
        if not snap["records"]:
            lines.append("Todavía me faltan movimientos para decirte cómo va tu dinero.")
        else:
            net = facts["net_flow_cents"]
            comparison = (f"Has recibido {money(net)} más de lo que gastaste." if net > 0 else
                          f"Has gastado {money(-net)} más de lo que recibiste." if net < 0 else
                          "Lo que recibiste y gastaste suma lo mismo.")
            lines.append(f"Del {start} al {end}, recibiste {money(facts['total_income_cents'])} y gastaste {money(facts['total_expense_cents'])}. {comparison}")
            lines.append("Esta diferencia no es tu saldo bancario ni necesariamente dinero ahorrado.")
    if "gastos_por_rubro" in tools or "gastos_recurrentes" in tools:
        cats = facts["top_expense_categories"]
        if cats:
            lines.append("Tus gastos registrados por categoría incluyen " + ", ".join(f"{c['description']}: {money(c['amount_cents'])}" for c in cats) + ".")
            if any(c['description'] == 'Sin clasificar' for c in cats):
                lines.append("Hay movimientos sin categoría, así que todavía no puedo saber con seguridad dónde gastas más.")
        else:
            lines.append("No encontré gastos suficientes para identificar categorías.")
        if "gastos_recurrentes" in tools:
            rec = facts["recurring_expenses"]
            lines.append("He visto pagos repetidos en " + ", ".join(r["description"] for r in rec[:3]) + ". Su repetición no confirma una suscripción." if rec else "Aún no veo suficientes pagos repetidos para identificar un patrón.")
    if any(t in tools for t in ("evolucion_mensual", "transferencias_internas", "saldos_historicos_verificados", "calidad_y_pendientes")):
        # Keep existing verified detail for tools whose full result has no simple renderer yet.
        lines.append(render(snap, [t for t in tools if t in ("evolucion_mensual", "transferencias_internas", "saldos_historicos_verificados", "calidad_y_pendientes")]).replace("egresos", "dinero gastado").replace("Saldos documentales, no actuales", "Saldos de extractos anteriores, no actuales"))
    if u["statement_gaps"]:
        lines.append("La información está incompleta: algunos extractos no coinciden con sus movimientos detallados, así que estos totales pueden omitir operaciones.")
    if u["pending_review_count"] or u["duplicate_candidates_count"] or u["incomplete_count"] or u["uncertain_dates"] or snap["audit"]["provisional"]:
        lines.append("También hay movimientos que necesitan revisión o no tienen datos suficientes. No los he sumado al total confirmado.")
    if level == "detailed":
        lines.append("Puedes abrir los detalles del cálculo para consultar las fuentes y las cifras pendientes.")
    return "\n\n".join(lines) or "Todavía me falta información para responder con seguridad."


def present_deterministic(answer):
    """Adapt deterministic replies without changing the underlying calculation."""
    answer = dict(answer)
    intent = answer.get("intent")
    if intent == "GREETING":
        answer["natural_reply"] = "¡Hola! Soy Timi. ¿Qué pista de tu dinero investigamos hoy?"
    elif answer.get("status") == "INCONSISTENT":
        answer["natural_reply"] = "Encontré datos contradictorios. Necesito revisarlos antes de darte un total fiable."
    elif answer.get("status") == "NO_DATA" and intent in ("TOTAL_EXPENSES", "TOTAL_INCOME"):
        original = answer.get("natural_reply", "")
        from finance.canonical import category as canonical_category
        subject = (" en " + canonical_category(answer["category"]).lower()) if answer.get("category") else ""
        label = "dinero recibido" if intent == "TOTAL_INCOME" else "gastos"
        answer["natural_reply"] = f"No encontré {label}{subject} para ese período. Puede que falten movimientos."
        answer["calculation_details"] = original
    elif answer.get("status") in ("VERIFIED", "PARTIAL") and type(answer.get("exact_amount_cents")) is int:
        answer["calculation_details"] = answer.get("natural_reply", "")
        start, end = answer.get("period_start"), answer.get("period_end")
        if not start or not end:
            return answer
        end = (date.fromisoformat(end) - timedelta(days=1)).isoformat()
        category = answer.get("category")
        merchant = answer.get("merchant")
        subject = ("en " + merchant) if merchant else ("en " + str(category)) if category else ""
        action = "recibiste" if intent == "TOTAL_INCOME" else "gastaste"
        result = f"Del {start} al {end}, {action} {money(answer['exact_amount_cents'])} {subject}.".replace(" .", ".")
        warnings = []
        if answer.get("status") == "PARTIAL": warnings.append("datos incompletos")
        if answer.get("pending_count") or answer.get("audit", {}).get("provisional"): warnings.append("movimientos pendientes")
        if answer.get("audit", {}).get("uncertain"): warnings.append("movimientos sin fecha fiable")
        if warnings:
            result += " Hay " + ", ".join(warnings) + "; el total podría cambiar."
        answer["natural_reply"] = result
    return answer


def render_habits(result):
    """Only locally computed observations are rendered, never model arithmetic."""
    lines = []
    habits = [h for h in result.get("habits", []) if h.get("status") != "rejected" or h.get("resurface")]
    if habits:
        for h in habits[:3]:
            line = f"Encontré {h['count']} pagos a {h['merchant']} en {h['days']} días, por {money(h['total_cents'])} en total."
            if h['possible_subscription']:
                line += " Por su frecuencia e importe podría ser una suscripción; conviene comprobarlo."
            elif h['small']:
                line += " Son pagos pequeños frente a tus gastos habituales. Juntos suman más de lo que parece."
            if h.get('cluster_start') is not None:
                start = h['cluster_start']
                line += f" En {h['cluster_count']} pagos con hora conocida veo una concentración entre las {start:02}:00 y las {(start + 3) % 24:02}:00."
                if 10 <= start <= 14:
                    line += " Podría coincidir con el almuerzo, pero solo tú puedes confirmarlo."
            if h['status'] == 'confirmed' and h.get('category'):
                line += f" Me indicaste que este patrón corresponde a {h['category']}."
            lines.append(line)
    else:
        lines.append("Todavía no encuentro pagos repetidos suficientes para hablar de un hábito.")
    if result.get('university_break'):
        u = result['university_break']
        lines.append(f"Veo {u['count']} pagos por {money(u['total_cents'])} que coinciden con el horario de descansos que me compartiste, en {u['days']} días. La coincidencia no me dice qué compraste ni por qué.")
    if not result.get('time_count'):
        lines.append("Me falta la hora real de los pagos para descubrir patrones de horario o gastos nocturnos.")
    else:
        lines.append(f"Tengo la hora de {result['time_count']} gastos. En la franja de 21:00 a 06:00 aparecen {result['night_count']} por {money(result['night_cents'])}.")
        if result['time_unavailable']:
            lines.append(f"Otros {result['time_unavailable']} gastos no tienen una hora fiable y quedan fuera de ese cálculo.")
    return "\n\n".join(lines)
