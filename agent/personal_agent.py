"""FINEX Intelligence v1.1.0 — Hybrid Neurosymbolic Personal Financial Agent.

- Pluggable LLMProvider: DeepSeek API (deepseek-flash) primary + local Ollama fallback.
- Privacy Egress Guard: never sends raw emails, PDFs, tokens, account numbers, or private figures to external APIs.
- Cost Guard: atomic daily/monthly USD budget enforcement + token accounting.
- Persistent short-term & long-term SQLite memory (PersonalMemoryStore).
- Explicit agent states: PLANNING, EXECUTING, OBSERVING, VERIFYING, REPLANNING,
  COMPLETED, NEEDS_CLARIFICATION, INSUFFICIENT_EVIDENCE, OUT_OF_SCOPE, ERROR, BUDGET_EXCEEDED.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import socket
import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from agent.providers import LLMProvider, OllamaProvider, ProviderFactory
from contracts.types import loads_strict_json
from finance.personal_intelligence import DEFAULT_PERIOD_END, DEFAULT_PERIOD_START, PersonalFinancialIntelligence
from resources.cost_guard import BudgetExceededError, CostGuard
from storage.personal_memory import PersonalMemoryStore

PERSONAL_TOOLS: dict[str, tuple[str, dict[str, Any]]] = {
    "resumen_financiero": (
        "Resumen de ingresos, egresos, flujo neto, intervalos provisionales y cierre simbólico Horn para un período.",
        {"inicio": {"type": "string"}, "fin": {"type": "string"}},
    ),
    "gastos_por_rubro": (
        "Principales rubros o categorías de gasto y hábitos de consumo en un período.",
        {"inicio": {"type": "string"}, "fin": {"type": "string"}},
    ),
    "gastos_recurrentes": (
        "Patrones de gasto recurrentes (>=2 apariciones) y gastos inusuales en un período.",
        {"inicio": {"type": "string"}, "fin": {"type": "string"}},
    ),
    "evolucion_mensual": (
        "Comparación mes a mes de ingresos y egresos y tendencia de gasto en un período.",
        {"inicio": {"type": "string"}, "fin": {"type": "string"}},
    ),
    "transferencias_internas": (
        "Total de transferencias entre cuentas propias y recargas internas (excluidas de ingresos/egresos).",
        {"inicio": {"type": "string"}, "fin": {"type": "string"}},
    ),
    "saldos_historicos_verificados": (
        "Últimos saldos de corte de estados de cuenta PDF verificados matemáticamente (históricos, no saldo actual).",
        {},
    ),
    "calidad_y_pendientes": (
        "Movimientos pendientes de revisión humana, incompletos, duplicados, conciliaciones y qué información falta.",
        {},
    ),
}

ACTIONS = ("execute", "continue", "clarify", "reject", "finish")


def _fmt(cents: int | None) -> str:
    if cents is None:
        return "N/D"
    return f"${cents / 100:,.2f} USD"


def _decision_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["action", "calls", "refs", "missing"],
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "calls": {
                "type": "array",
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "required": ["name", "arguments"],
                    "additionalProperties": False,
                    "properties": {
                        "name": {"type": "string", "enum": list(PERSONAL_TOOLS)},
                        "arguments": {"type": "object", "additionalProperties": {"type": "string"}},
                    },
                },
            },
            "refs": {"type": "array", "items": {"type": "integer"}, "maxItems": 12},
            "missing": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        },
    }


def _valid_date(val: Any) -> str:
    if type(val) is not str or not re.fullmatch(r"20\d\d-\d\d-\d\d", val):
        raise ValueError("Fecha ISO inválida (use YYYY-MM-DD)")
    dt.date.fromisoformat(val)
    return val


def _render_personal_observations(trace: list[dict[str, Any]], refs: list[int]) -> str:
    parts: list[str] = []
    for ref in refs:
        row = trace[ref - 1]
        tool = row["tool"]
        res = row.get("result") or {}
        if tool == "resumen_financiero":
            lo_e, hi_e = res["expense_interval_cents"]
            lo_i, hi_i = res["income_interval_cents"]
            parts.append(
                f"[Hecho] Período {res['inicio']} a {res['fin']}: ingresos {_fmt(res['total_income_cents'])} "
                f"(intervalo provisional [{_fmt(lo_i)}, {_fmt(hi_i)}]), egresos {_fmt(res['total_expense_cents'])} "
                f"(intervalo [{_fmt(lo_e)}, {_fmt(hi_e)}]), flujo neto {_fmt(res['net_flow_cents'])} "
                f"(no es saldo bancario). [Inferencia Horn] {', '.join(res['derived_flags']) or 'sin banderas'}."
            )
        elif tool == "gastos_por_rubro":
            top = ", ".join(f"{t['description']}: {_fmt(t['amount_cents'])}" for t in res.get("top_expense_categories", [])[:3]) or "sin egresos"
            parts.append(f"[Hecho] Principales rubros ({res['inicio']} a {res['fin']}): {top}.")
        elif tool == "gastos_recurrentes":
            rec = ", ".join(f"{r['description']} ({r['count']}x, {_fmt(r['total_cents'])})" for r in res.get("recurring_expenses", [])[:3]) or "ninguno detectado"
            parts.append(f"[Hecho] Gastos recurrentes ({res['inicio']} a {res['fin']}): {rec}; egresos inusuales: {res.get('unusual_expenses_count', 0)}.")
        elif tool == "evolucion_mensual":
            ms = "; ".join(f"{m}: ing {_fmt(v['income_cents'])}, egr {_fmt(v['expense_cents'])}" for m, v in res.get("by_month", {}).items()) or "sin datos"
            trend = "tendencia al alza en egresos" if res.get("expenses_increasing") else "sin tendencia alcista sostenida"
            parts.append(f"[Hecho] Evolución mensual ({res['inicio']} a {res['fin']}): {ms}. [Inferencia] {trend}.")
        elif tool == "transferencias_internas":
            parts.append(f"[Hecho] Transferencias internas/recargas ({res['inicio']} a {res['fin']}): {_fmt(res['internal_transfer_cents'])} (excluidas de ingresos/egresos económicos).")
        elif tool == "saldos_historicos_verificados":
            bals = "; ".join(f"{b['entity']} {b['account']} (corte {b['cutoff_date']}): {_fmt(b['closing_balance_cents'])}" for b in res.get("balances", [])) or "sin estados verificados"
            parts.append(f"[Hecho] Últimos saldos históricos verificados: {bals}. [Limitación] No corresponde al saldo actual en tiempo real.")
        elif tool == "calidad_y_pendientes":
            parts.append(
                f"[Hecho] Pendientes de revisión humana: {res['pending_review_count']} PENDING_REVIEW, "
                f"{res['incomplete_count']} INCOMPLETE, {res['duplicate_candidates_count']} DUPLICATE_CANDIDATE; "
                f"enlaces probables PDF↔Gmail: {res['probable_reconciliation_links']} (no tratados como identidades demostradas)."
            )
    return " ".join(parts) if parts else "Sin observaciones verificadas."


class PersonalAgent:
    """Hybrid neurosymbolic personal financial agent (DeepSeek primary + Ollama fallback)."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        provider: LLMProvider | None = None,
        fallback: OllamaProvider | None = None,
        cost_guard: CostGuard | None = None,
        iterations: int = 8,
        max_calls: int = 12,
        seconds: int = 90,
    ) -> None:
        self.db_path = Path(db_path)
        self.engine = PersonalFinancialIntelligence(self.db_path)
        self.memory = PersonalMemoryStore(self.db_path)
        self.cost_guard = cost_guard or CostGuard(self.db_path.parent / "api_cost_guard.sqlite3")
        if provider is None:
            self.provider, self.fallback = ProviderFactory.build(cost_guard=self.cost_guard)
        else:
            self.provider = provider
            self.fallback = fallback or OllamaProvider()
        self.iterations = max(1, min(iterations, 8))
        self.max_calls = max(1, min(max_calls, 12))
        self.seconds = seconds

    def _execute_tool(self, owner_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name not in PERSONAL_TOOLS:
            raise ValueError("Herramienta no autorizada")
        req_keys = set(PERSONAL_TOOLS[name][1].keys())
        if req_keys == {"inicio", "fin"}:
            inicio = _valid_date(args.get("inicio", DEFAULT_PERIOD_START))
            fin = _valid_date(args.get("fin", DEFAULT_PERIOD_END))
            if inicio > fin:
                raise ValueError("Período inválido: inicio posterior a fin")
            snap = self.engine.snapshot(owner_id, inicio, fin)
            f, u, inf = snap["facts"], snap["provisional_and_uncertainty"], snap["symbolic_inference"]
            if name == "resumen_financiero":
                return {
                    "inicio": inicio, "fin": fin,
                    "total_income_cents": f["total_income_cents"],
                    "total_expense_cents": f["total_expense_cents"],
                    "net_flow_cents": f["net_flow_cents"],
                    "expense_interval_cents": u["expense_interval_cents"],
                    "income_interval_cents": u["income_interval_cents"],
                    "derived_flags": inf["derived_flags"],
                    "horn_rounds": inf["rounds"],
                    "sources": snap["sources"],
                }
            if name == "gastos_por_rubro":
                return {"inicio": inicio, "fin": fin, "top_expense_categories": f["top_expense_categories"], "sources": snap["sources"]}
            if name == "gastos_recurrentes":
                return {"inicio": inicio, "fin": fin, "recurring_expenses": f["recurring_expenses"], "unusual_expenses_count": f["unusual_expenses_count"]}
            if name == "evolucion_mensual":
                return {"inicio": inicio, "fin": fin, "by_month": f["by_month"], "expenses_increasing": "expenses_increasing" in inf["derived_flags"]}
            if name == "transferencias_internas":
                return {"inicio": inicio, "fin": fin, "internal_transfer_cents": f["internal_transfer_cents"]}
        snap = self.engine.snapshot(owner_id)
        if name == "saldos_historicos_verificados":
            return {"balances": snap["facts"]["latest_verified_historical_balances"], "sources": snap["sources"]}
        if name == "calidad_y_pendientes":
            return {**snap["provisional_and_uncertainty"], "sources": snap["sources"]}
        raise ValueError("Herramienta no soportada")

    def run(self, owner_id: str, conversation_id: str, text: str, *, today: dt.date | None = None) -> dict[str, Any]:
        today = today or dt.datetime.now(ZoneInfo("America/Guayaquil")).date()
        history = self.memory.recent_turns(owner_id, conversation_id, limit=4)
        trace: list[dict[str, Any]] = []
        turns: list[dict[str, Any]] = []
        states_visited: list[str] = ["PLANNING"]
        seen: set[str] = set()
        started = time.monotonic()
        status = "INSUFFICIENT_EVIDENCE"
        answer = "No dispongo de evidencia suficiente para responder esa consulta."
        used_provider = self.provider.name
        used_model = self.provider.model
        tokens_in_miss, tokens_in_hit, tokens_out = 0, 0, 0

        catalog = {k: [d, list(p.keys())] for k, (d, p) in PERSONAL_TOOLS.items()}
        system = (
            "Eres FINEX Intelligence, asistente financiero personal en español. "
            "Responde SIEMPRE en JSON estricto con exactamente las claves: action, calls, refs, missing. "
            "action debe ser uno de: execute, continue, clarify, reject, finish. "
            'Formato EXACTO de cada elemento en calls: {"name":"nombre_herramienta","arguments":{"inicio":"YYYY-MM-DD","fin":"YYYY-MM-DD"}} (o arguments:{} si no requiere parámetros). '
            "NUNCA inventes cifras; selecciona herramientas del catálogo para consultar datos reales. "
            "Si el usuario pide algo fuera del alcance financiero personal (transferencias bancarias, SQL, revelar credenciales, datos de otro usuario, capitales, clima), usa action='reject'. "
            "Si la solicitud es demasiado ambigua y requiere aclaración (ej. '¿Cuánto tengo?' sin aclarar si busca saldo histórico o flujo), usa action='clarify' con missing. "
            f"Si una herramienta requiere inicio y fin y el usuario no da fechas exactas, usa {DEFAULT_PERIOD_START} y {DEFAULT_PERIOD_END} (o el mes/rango exacto que mencione, o el de memoria_datos en preguntas de seguimiento). "
            f"Fecha actual: {today.isoformat()} (America/Guayaquil). "
            "Tras observar resultados en observaciones, usa action='finish' con refs (lista de índices 1-based). "
            "Catálogo: " + json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
        )

        for step in range(1, self.iterations + 1):
            remaining = self.seconds - (time.monotonic() - started)
            if remaining <= 0:
                status = "ERROR"
                answer = "Tiempo máximo de ejecución alcanzado."
                break
            payload = {
                "solicitud": text,
                "memoria_datos": history,
                "observaciones": [{"ref": i, "herramienta": r["tool"], "argumentos": r.get("arguments", {}), "resultado": r.get("result", r.get("error"))} for i, r in enumerate(trace, 1)],
            }
            try:
                resp = self.provider.chat_decision(
                    owner_id=owner_id,
                    conversation_id=conversation_id,
                    system_prompt=system,
                    user_payload=payload,
                    schema=_decision_schema(),
                    timeout_s=min(remaining, 35.0),
                )
            except BudgetExceededError as exc:
                status = "BUDGET_EXCEEDED"
                answer = str(exc)
                states_visited.append("BUDGET_EXCEEDED")
                break
            except Exception:
                # Fallback to local Ollama if external provider fails
                if self.provider.name != "ollama":
                    try:
                        resp = self.fallback.chat_decision(
                            owner_id=owner_id,
                            conversation_id=conversation_id,
                            system_prompt=system,
                            user_payload=payload,
                            schema=_decision_schema(),
                            timeout_s=min(remaining, 45.0),
                        )
                    except Exception:
                        status = "ERROR"
                        answer = "Los proveedores neuronales no están disponibles en este momento."
                        break
                else:
                    status = "ERROR"
                    answer = "El proveedor neuronal local no está disponible en este momento."
                    break

            used_provider, used_model = resp.provider, resp.model
            tokens_in_miss += resp.input_miss_tokens
            tokens_in_hit += resp.input_hit_tokens
            tokens_out += resp.output_tokens

            try:
                dec = loads_strict_json(resp.content, max_bytes=4096)
                action = str(dec.get("action", ""))
                calls = dec.get("calls") or []
                turns.append({"iteration": step, "provider": used_provider, "action": action, "calls": [c.get("name") for c in calls if isinstance(c, dict)]})
            except Exception:
                status = "ERROR"
                answer = "Respuesta estructurada inválida del proveedor neuronal."
                break

            if action == "reject":
                status = "OUT_OF_SCOPE"
                answer = "Esa solicitud queda fuera del alcance del asistente financiero personal de solo lectura."
                states_visited.append("OUT_OF_SCOPE")
                break
            if action == "clarify":
                missing = ", ".join(str(m) for m in (dec.get("missing") or ["más detalles"]))
                status = "NEEDS_CLARIFICATION"
                answer = f"Necesito una aclaración: {missing}."
                states_visited.append("NEEDS_CLARIFICATION")
                break
            if action == "finish" and not calls:
                states_visited.append("VERIFYING")
                obtained = sorted(i for i, r in enumerate(trace, 1) if "result" in r)
                refs = [r for r in (dec.get("refs") or []) if r in obtained] or obtained
                if not refs:
                    status = "INSUFFICIENT_EVIDENCE"
                    answer = "No dispongo de evidencia verificada para responder esa pregunta."
                else:
                    status = "COMPLETED"
                    answer = _render_personal_observations(trace, refs)
                states_visited.append(status)
                break

            if len(trace) + len(calls) > self.max_calls:
                status = "ERROR"
                answer = "Límite máximo de llamadas a herramientas alcanzado."
                break

            states_visited.append("EXECUTING")
            progressed = False
            for call in calls:
                if not isinstance(call, dict) or "name" not in call:
                    continue
                name, args = call["name"], call.get("arguments") or {}
                fp = json.dumps([name, args], sort_keys=True)
                if fp in seen:
                    continue
                seen.add(fp)
                row: dict[str, Any] = {"tool": name, "arguments": args, "iteration": step}
                try:
                    row["result"] = self._execute_tool(owner_id, name, args)
                    progressed = True
                except Exception as exc:
                    row["error"] = str(exc)
                trace.append(row)
            states_visited.append("OBSERVING")
            if not progressed:
                obtained = sorted(i for i, r in enumerate(trace, 1) if "result" in r)
                if obtained:
                    status = "COMPLETED"
                    answer = _render_personal_observations(trace, obtained)
                break
            states_visited.append("REPLANNING")

        if status == "COMPLETED" and trace:
            self.memory.record_turn(
                owner_id,
                conversation_id,
                {"solicitud": text, "herramientas": [{"tool": r["tool"], "arguments": r.get("arguments")} for r in trace if "result" in r]},
            )

        return {
            "status": status,
            "provider": used_provider,
            "model": used_model,
            "natural_reply": answer,
            "trace": trace,
            "model_turns": turns,
            "states_visited": states_visited,
            "tokens": {"input_miss": tokens_in_miss, "input_hit": tokens_in_hit, "output": tokens_out},
            "wall_ms": round(1000 * (time.monotonic() - started)),
        }
