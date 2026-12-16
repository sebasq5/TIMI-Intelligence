"""Controlled Spanish interpreter with strict period/category disambiguation (P1).

Visible demo clock: 2026-12-13 America/Guayaquil (demo).
Never silently defaults ambiguous periods (month without year, specific dates, past years)
or unregistered categories (salud, alquiler, etc.) or missing budget categories.
"""
from __future__ import annotations

import datetime as _dt
import re
import unicodedata
from dataclasses import dataclass

from contracts.types import (
    AgentStatus,
    AllowedIntent,
    DEMO_CLOCK_DATE,
    DEMO_CLOCK_TZ,
)

_MONTHS: dict[str, int] = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

_UNREGISTERED_CATEGORIES = (
    "salud", "medico", "farmacia", "educacion", "ropa", "entretenimiento",
    "ocio", "alquiler", "renta", "arriendo", "servicios", "internet", "luz", "agua",
)


@dataclass(frozen=True, slots=True)
class ParsedQuery:
    status: AgentStatus
    intent: AllowedIntent | None
    category: str | None = None
    period_start: str = "2026-12-01"
    period_end: str = "2027-01-01"
    tx_pair: tuple[str, str] | None = None
    clock_ref: str = f"{DEMO_CLOCK_DATE} {DEMO_CLOCK_TZ} (demo)"
    interpretation_source: str = "DETERMINISTIC"
    note: str = ""


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower())
    no_accents = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents).strip()


def _parse_period(norm: str, ref_date: _dt.date) -> tuple[bool, str, str, str]:
    """Return (ok, period_start, period_end, error_note)."""
    # 1. Relative: ayer / hoy / esta semana / mes pasado
    if re.search(r"\bayer\b", norm):
        d = ref_date - _dt.timedelta(days=1)
        return True, d.isoformat(), (d + _dt.timedelta(days=1)).isoformat(), ""
    if re.search(r"\bhoy\b", norm):
        return True, ref_date.isoformat(), (ref_date + _dt.timedelta(days=1)).isoformat(), ""
    if re.search(r"\besta\s+semana\b", norm):
        monday = ref_date - _dt.timedelta(days=ref_date.weekday())
        next_monday = monday + _dt.timedelta(days=7)
        return True, monday.isoformat(), next_monday.isoformat(), ""
    if re.search(r"\bmes\s+pasado\b", norm):
        y, m = (ref_date.year - 1, 12) if ref_date.month == 1 else (ref_date.year, ref_date.month - 1)
        start = _dt.date(y, m, 1)
        end = _dt.date(ref_date.year, ref_date.month, 1)
        return True, start.isoformat(), end.isoformat(), ""

    # 2. Specific date: "5 de diciembre de 2026"
    m_day = re.search(
        r"\b(\d{1,2})\s+de\s+(" + "|".join(_MONTHS.keys()) + r")\s+de\s+(20\d{2})\b",
        norm,
    )
    if m_day:
        day = int(m_day.group(1))
        month = _MONTHS[m_day.group(2)]
        year = int(m_day.group(3))
        try:
            d = _dt.date(year, month, day)
        except ValueError:
            return False, "", "", f"Fecha invalida: {day}/{month}/{year}."
        return True, d.isoformat(), (d + _dt.timedelta(days=1)).isoformat(), ""

    # 3. Explicit month + year: "noviembre de 2026"
    m_my = re.search(
        r"\b(" + "|".join(_MONTHS.keys()) + r")\b(?:\s+de)?\s+(20\d{2})\b",
        norm,
    )
    if m_my:
        month = _MONTHS[m_my.group(1)]
        year = int(m_my.group(2))
        start = _dt.date(year, month, 1)
        end = _dt.date(year + 1, 1, 1) if month == 12 else _dt.date(year, month + 1, 1)
        return True, start.isoformat(), end.isoformat(), ""

    # 4. Month WITHOUT year -> CLARIFICATION_REQUIRED (never silently default to December!)
    m_only = re.search(r"\b(" + "|".join(_MONTHS.keys()) + r")\b", norm)
    if m_only:
        return False, "", "", f"El mes '{m_only.group(1)}' requiere especificar el anio (ej. {m_only.group(1)} de 2026)."

    # 5. Explicit year only: "en 2025", "anio 2025"
    m_yr = re.search(r"\b(?:en|anio|del)\s+(20\d{2})\b", norm)
    if m_yr:
        year = int(m_yr.group(1))
        return True, f"{year}-01-01", f"{year + 1}-01-01", ""

    # 6. Current demo month ("este mes" or unspecified)
    start = _dt.date(ref_date.year, ref_date.month, 1)
    end = _dt.date(ref_date.year + 1, 1, 1) if ref_date.month == 12 else _dt.date(ref_date.year, ref_date.month + 1, 1)
    return True, start.isoformat(), end.isoformat(), ""


def _extract_categories(norm: str) -> tuple[list[str], list[str]]:
    found: list[str] = []
    if any(w in norm for w in ("alimentacion", "comida", "supermercado")):
        found.append("alimentacion")
    if any(w in norm for w in ("transporte", "metro", "bus")):
        found.append("transporte")
    if any(w in norm for w in ("salario", "sueldo")):
        found.append("salario")
    unreg = [w for w in _UNREGISTERED_CATEGORIES if re.search(rf"\b{w}\b", norm)]
    return found, unreg


def interpret_spanish_query(text: str, clock_date: str = DEMO_CLOCK_DATE) -> ParsedQuery:
    norm = _normalize(text)
    ref_date = _dt.date.fromisoformat(clock_date)
    clock_ref = f"{clock_date} {DEMO_CLOCK_TZ} (demo)"
    if not norm:
        return ParsedQuery(AgentStatus.CLARIFICATION_REQUIRED, None, clock_ref=clock_ref, note="Consulta vacia.")

    ok_p, period_start, period_end, p_err = _parse_period(norm, ref_date)
    if not ok_p:
        return ParsedQuery(
            AgentStatus.CLARIFICATION_REQUIRED,
            None,
            clock_ref=clock_ref,
            note=p_err,
        )

    # Reject bank balance queries explicitly
    if re.search(r"\b(saldo\s+bancario|saldo\s+en\s+el\s+banco|saldo\s+de\s+mi\s+cuenta|cuanto\s+tengo\s+en\s+el\s+banco)\b", norm):
        return ParsedQuery(
            AgentStatus.OUT_OF_SCOPE,
            None,
            period_start=period_start,
            period_end=period_end,
            clock_ref=clock_ref,
            note="FINEX 09 no consulta saldo bancario real; solo calcula flujo neto (ingresos - gastos) sobre datos sinteticos.",
        )

    cats, unreg_cats = _extract_categories(norm)
    if unreg_cats:
        return ParsedQuery(
            AgentStatus.CLARIFICATION_REQUIRED,
            None,
            period_start=period_start,
            period_end=period_end,
            clock_ref=clock_ref,
            note=f"Categoria no registrada en el catalogo sintetico: {unreg_cats[0]}.",
        )
    if len(cats) > 1:
        return ParsedQuery(
            AgentStatus.CLARIFICATION_REQUIRED,
            None,
            period_start=period_start,
            period_end=period_end,
            clock_ref=clock_ref,
            note=f"Consultas multicategoria ({', '.join(cats)}) requieren consultas separadas por categoria.",
        )
    category = cats[0] if len(cats) == 1 else None

    if any(w in norm for w in ("explica", "justifica", "por que", "porque", "evidencia")):
        return ParsedQuery(AgentStatus.VERIFIED, AllowedIntent.EXPLAIN, category, period_start, period_end, None, clock_ref)

    if any(w in norm for w in ("estado del conocimiento", "conocimiento actual", "hechos activos", "soporte actual")):
        return ParsedQuery(AgentStatus.VERIFIED, AllowedIntent.KNOWLEDGE_STATUS, category, period_start, period_end, None, clock_ref)

    if any(w in norm for w in ("duplicad", "repetid")):
        ids = re.findall(r"tx_[a-z0-9_]+", norm)
        if len(ids) != 2 or ids[0] == ids[1]:
            return ParsedQuery(
                AgentStatus.CLARIFICATION_REQUIRED,
                None,
                category=category,
                period_start=period_start,
                period_end=period_end,
                clock_ref=clock_ref,
                note="Para consultar duplicados debe indicar explicitamente dos IDs distintos (ej. tx_ana_dup_2 y tx_ana_dup_1).",
            )
        return ParsedQuery(AgentStatus.VERIFIED, AllowedIntent.IS_DUPLICATE, None, period_start, period_end, (ids[0], ids[1]), clock_ref)

    if "presupuesto" in norm:
        if category is None:
            return ParsedQuery(
                AgentStatus.CLARIFICATION_REQUIRED,
                None,
                category=None,
                period_start=period_start,
                period_end=period_end,
                clock_ref=clock_ref,
                note="Para consultar presupuesto debe especificar la categoria (ej. alimentacion).",
            )
        return ParsedQuery(
            AgentStatus.VERIFIED,
            AllowedIntent.BUDGET_STATUS,
            category,
            period_start,
            period_end,
            None,
            clock_ref,
        )

    if any(w in norm for w in ("flujo", "balance", "saldo neto", "diferencia entre ingresos y gastos")):
        return ParsedQuery(AgentStatus.VERIFIED, AllowedIntent.BALANCE_FLOW, category, period_start, period_end, None, clock_ref)

    if any(w in norm for w in ("ingreso", "ingresos", "gane", "salario", "sueldo")):
        return ParsedQuery(AgentStatus.VERIFIED, AllowedIntent.TOTAL_INCOME, category, period_start, period_end, None, clock_ref)

    if any(w in norm for w in ("gasto", "gastos", "gaste", "gastado", "egreso", "egresos")):
        return ParsedQuery(AgentStatus.VERIFIED, AllowedIntent.TOTAL_EXPENSES, category, period_start, period_end, None, clock_ref)

    if any(w in norm for w in ("dinero", "plata", "cuenta", "diciembre", "mes")):
        return ParsedQuery(
            AgentStatus.CLARIFICATION_REQUIRED,
            None,
            period_start=period_start,
            period_end=period_end,
            clock_ref=clock_ref,
            note="Indique si consulta gastos, ingresos, flujo neto, presupuesto, duplicados o estado del conocimiento.",
        )

    return ParsedQuery(
        AgentStatus.OUT_OF_SCOPE,
        None,
        period_start=period_start,
        period_end=period_end,
        clock_ref=clock_ref,
        note="Consulta fuera del dominio financiero delimitado de FINEX 09.",
    )
