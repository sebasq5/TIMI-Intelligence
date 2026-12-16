"""Local rendering only. No model-generated financial figures or advice."""

from datetime import date, timedelta


def money(cents):
    return (
        "−" if cents < 0 else ""
    ) + f"${abs(cents) // 100:,}.{abs(cents) % 100:02d}".translate(
        str.maketrans(".,", ",.")
    )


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
