"""Deterministic natural-Spanish formatter with inclusive human dates & clean labels."""
from __future__ import annotations

import datetime as _dt
from typing import Any, Mapping

_MONTH_NAMES = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril", 5: "mayo", 6: "junio",
    7: "julio", 8: "agosto", 9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}


def fmt_usd(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    abs_c = abs(cents)
    return f"{sign}${abs_c / 100:,.2f} USD"


def fmt_human_period(p_start: str | None, p_end: str | None) -> str:
    """Convert half-open [start, end) into an inclusive, human-friendly Spanish phrase."""
    if not p_start or not p_end:
        return "en el período consultado"
    try:
        s = _dt.date.fromisoformat(p_start)
        e_incl = _dt.date.fromisoformat(p_end) - _dt.timedelta(days=1)
    except ValueError:
        return f"del {p_start} al {p_end}"

    if s == e_incl:
        return f"el {s.day} de {_MONTH_NAMES[s.month]} de {s.year}"
    # Full calendar month
    next_m = _dt.date(s.year + 1, 1, 1) if s.month == 12 else _dt.date(s.year, s.month + 1, 1)
    if s.day == 1 and _dt.date.fromisoformat(p_end) == next_m:
        return f"en {_MONTH_NAMES[s.month]} de {s.year}"
    if s.year == e_incl.year and s.month == e_incl.month:
        return f"entre el {s.day} y el {e_incl.day} de {_MONTH_NAMES[s.month]} de {s.year}"
    return f"del {s.day} de {_MONTH_NAMES[s.month]} al {e_incl.day} de {_MONTH_NAMES[e_incl.month]} de {e_incl.year}"


def human_status_label(status: str) -> str:
    return {
        "VERIFIED": "Cálculo comprobado",
        "AMBIGUOUS": "Hay dos resultados posibles",
        "MODEL_INCONSISTENT": "Información contradictoria",
        "CLARIFICATION_REQUIRED": "Necesito un dato",
        "OUT_OF_SCOPE": "Fuera de alcance",
        "DENIED": "Solicitud bloqueada",
        "INFO": "Información",
        "STALE": "Datos actualizados",
        "RESOURCE_EXHAUSTED": "Tiempo agotado",
    }.get(status, status)


def format_natural_spanish(payload: Mapping[str, Any]) -> str:
    """Render a certified or abstention payload into clear Spanish (no ms or technical clutter)."""
    status = str(payload.get("status", "UNKNOWN"))
    intent = payload.get("intent")
    p_start = payload.get("period_start")
    p_end = payload.get("period_end")
    cat = payload.get("category")
    note = str(payload.get("note", ""))

    if intent == "GREETING":
        return (
            "¡Hola! Soy FINEX, tu asistente financiero con datos de ejemplo. "
            "Puedes preguntarme cuánto recibes, cuánto gastas, cómo va tu presupuesto "
            "o revisar si hay un gasto repetido."
        )
    if intent == "THANKS":
        return "¡Con gusto! Si necesitas revisar otro período o presupuesto, aquí estoy."
    if intent in ("TOP_CATEGORY", "SAVING_TIPS"):
        return note

    if status == "DENIED":
        return "No puedo realizar esta solicitud porque infringe las reglas de seguridad y privacidad de tu cuenta."

    if status == "OUT_OF_SCOPE":
        return f"Esta consulta está fuera de lo que puedo responder. {note}"

    if status == "CLARIFICATION_REQUIRED":
        return f"Necesito un dato adicional antes de calcular: {note}"

    if status == "MODEL_INCONSISTENT":
        return (
            "No puedo calcularlo todavía: hay información contradictoria sobre un gasto repetido. "
            "Ve a 'Revisar movimientos' para resolver el conflicto."
        )

    if status == "STALE":
        return "Tus datos cambiaron mientras procesaba la consulta. Por favor, intenta de nuevo."

    if status == "RESOURCE_EXHAUSTED":
        return "La consulta tardó demasiado y se detuvo de forma segura. Intenta con una pregunta más directa."

    period_txt = fmt_human_period(p_start, p_end)
    cat_txt = f" en {cat}" if cat else ""
    exact = payload.get("exact_amount_cents")
    possible = payload.get("possible_amounts_cents") or []

    if intent == "TOTAL_EXPENSES":
        if status == "VERIFIED" and type(exact) is int:
            if exact == 0:
                return f"{period_txt.capitalize()} no hay gastos registrados{cat_txt} en estos datos de ejemplo ({fmt_usd(0)})."
            return f"Tus gastos{cat_txt} {period_txt} suman {fmt_usd(exact)}."
        if status == "AMBIGUOUS" and possible:
            vals = " o ".join(fmt_usd(v) for v in possible)
            return (
                f"Tus gastos{cat_txt} {period_txt} pueden ser {vals}, porque hay un pago que podría estar repetido. "
                "Puedes confirmarlo en 'Revisar movimientos'."
            )

    if intent == "TOTAL_INCOME":
        if status == "VERIFIED" and type(exact) is int:
            return f"Tus ingresos{cat_txt} {period_txt} suman {fmt_usd(exact)} (las transferencias internas no se cuentan como ingreso)."

    if intent == "BALANCE_FLOW":
        if status == "VERIFIED" and type(exact) is int:
            return f"Tu flujo neto {period_txt} (ingresos menos gastos; no es tu saldo bancario) es de {fmt_usd(exact)}."
        if status == "AMBIGUOUS" and possible:
            vals = " o ".join(fmt_usd(v) for v in possible)
            return f"Tu flujo neto {period_txt} (ingresos menos gastos; no es saldo bancario) puede ser {vals} por un posible gasto repetido."

    if intent == "BUDGET_STATUS":
        lim = payload.get("budget_limit_cents")
        exc = payload.get("budget_exceeded_states") or []
        lim_txt = fmt_usd(lim) if type(lim) is int else "N/D"
        if status == "VERIFIED" and type(exact) is int and type(lim) is int:
            rem = lim - exact
            if rem >= 0:
                return f"En tu presupuesto de {cat or 'esta categoría'} {period_txt} llevas {fmt_usd(exact)} gastados de {lim_txt}. Te quedan {fmt_usd(rem)}."
            return f"En tu presupuesto de {cat or 'esta categoría'} {period_txt} llevas {fmt_usd(exact)} gastados de {lim_txt} (excedido por {fmt_usd(-rem)})."
        if status == "AMBIGUOUS" and possible:
            vals = " o ".join(fmt_usd(v) for v in possible)
            return (
                f"Tu presupuesto de {cat or 'esta categoría'} {period_txt} tiene un límite de {lim_txt}. "
                f"Tu gasto puede ser {vals} debido a un posible gasto repetido."
            )

    if intent in ("KNOWLEDGE_STATUS", "EXPLAIN"):
        states = payload.get("support_states") or {}
        if not states:
            return "No hay evidencia activa registrada sobre gastos repetidos."
        return "Resumen del estado de evidencia registrado en FINEX (puedes ver el detalle técnico abajo)."

    return note or f"Estado: {human_status_label(status)}."
