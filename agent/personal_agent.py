"""FINEX Intelligence v1.0.1 — Real Local Ollama Personal Financial Agent.

- NO keyword routing: Ollama (amadeus-opencode:latest) selects tools via structured JSON.
- Verifiable SQLite + Horn closure tools only (zero arbitrary SQL, zero invented numbers).
- Conversational memory per (owner_id, conversation_id) for follow-up questions.
- Never returns VERIFIED for unsupported/out-of-scope questions.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import socket
import time
import urllib.request
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from contracts.types import loads_strict_json
from finance.personal_intelligence import DEFAULT_PERIOD_END, DEFAULT_PERIOD_START, PersonalFinancialIntelligence

MODEL_CONFIG = Path(__file__).resolve().parents[1] / "docs" / "academic" / "model_config.json"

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
    """Real Ollama-backed personal financial agent with conversational memory."""

    def __init__(self, db_path: str | Path, *, iterations: int = 5, seconds: int = 90) -> None:
        self.engine = PersonalFinancialIntelligence(db_path)
        cfg = json.loads(MODEL_CONFIG.read_text()) if MODEL_CONFIG.is_file() else {}
        self.model = cfg.get("model", "amadeus-opencode:latest")
        self.ctx = cfg.get("num_ctx", 4096)
        self.predict = max(320, int(cfg.get("num_predict", 220)))
        self.iterations = iterations
        self.seconds = seconds
        self._memory: dict[tuple[str, str], list[dict[str, Any]]] = {}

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

    def _infer(self, text: str, today: dt.date, history: list[dict[str, Any]], trace: list[dict[str, Any]], remaining: float) -> dict[str, Any]:
        catalog = {k: [d, list(p.keys())] for k, (d, p) in PERSONAL_TOOLS.items()}
        system = (
            "Eres FINEX Intelligence, asistente financiero personal local en español. "
            "NUNCA inventes cifras; SIEMPRE usa las herramientas del catálogo para consultar datos reales en SQLite. "
            "Protocolo JSON obligatorio: action (execute|continue|clarify|reject|finish), calls, refs, missing. "
            "Si el usuario pide algo fuera del alcance financiero personal (transferencias bancarias, clima, capitales, etc.), usa action='reject'. "
            "Si el usuario no especifica un período en consultas con inicio/fin, usa el período autorizado por defecto "
            f"{DEFAULT_PERIOD_START} a {DEFAULT_PERIOD_END}, o el mes/rango exacto que indique el usuario (o de memoria_datos en preguntas de seguimiento). "
            f"Fecha actual: {today.isoformat()} (America/Guayaquil). "
            "Tras observar resultados suficientes, usa action='finish' citando refs. "
            "Catálogo: " + json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
        )
        payload = {
            "solicitud": text,
            "memoria_datos": history[-3:],
            "observaciones": [{"ref": i, "herramienta": r["tool"], "argumentos": r.get("arguments", {}), "resultado": r.get("result", r.get("error"))} for i, r in enumerate(trace, 1)],
        }
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
            ],
            "stream": False,
            "think": False,
            "keep_alive": "10m",
            "format": _decision_schema(),
            "options": {"temperature": 0, "num_ctx": self.ctx, "num_predict": self.predict, "num_thread": 4},
        }
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=remaining) as resp:
            return loads_strict_json(resp.read(65537), max_bytes=65536)

    def run(self, owner_id: str, conversation_id: str, text: str, *, today: dt.date | None = None) -> dict[str, Any]:
        today = today or dt.datetime.now(ZoneInfo("America/Guayaquil")).date()
        mem_key = (owner_id, conversation_id)
        history = list(self._memory.get(mem_key, []))
        trace: list[dict[str, Any]] = []
        turns: list[dict[str, Any]] = []
        seen: set[str] = set()
        started = time.monotonic()
        status = "INCOMPLETE"
        answer = "No se pudo completar la consulta con evidencia verificable."

        for step in range(1, self.iterations + 1):
            remaining = self.seconds - (time.monotonic() - started)
            if remaining <= 0:
                status = "TIMEOUT"
                break
            try:
                raw = self._infer(text, today, history, trace, remaining)
                content = raw["message"]["content"]
                dec = loads_strict_json(content, max_bytes=4096)
                action = dec["action"]
                calls = dec.get("calls") or []
                turns.append({"iteration": step, "action": action, "calls": [c["name"] for c in calls]})
            except (socket.timeout, TimeoutError):
                status = "TIMEOUT"
                break
            except Exception:
                status = "MODEL_UNAVAILABLE"
                answer = "El modelo local de Ollama no está disponible en este momento."
                break

            if action == "reject":
                status = "OUT_OF_SCOPE"
                answer = "Esa solicitud queda fuera del alcance del asistente financiero personal de solo lectura."
                break
            if action == "clarify":
                missing = ", ".join(dec.get("missing") or ["más detalles"])
                status = "NEEDS_INFORMATION"
                answer = f"Indica: {missing}."
                break
            if action == "finish" and not calls:
                obtained = sorted(i for i, r in enumerate(trace, 1) if "result" in r)
                refs = [r for r in (dec.get("refs") or []) if r in obtained] or obtained
                if not refs:
                    status = "OUT_OF_SCOPE"
                    answer = "No dispongo de evidencia verificada para responder esa pregunta."
                else:
                    status = "VERIFIED"
                    answer = _render_personal_observations(trace, refs)
                break

            progressed = False
            for call in calls:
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
            if not progressed:
                obtained = sorted(i for i, r in enumerate(trace, 1) if "result" in r)
                if obtained:
                    status = "VERIFIED"
                    answer = _render_personal_observations(trace, obtained)
                break

        if status == "VERIFIED" and trace:
            self._memory.setdefault(mem_key, []).append({"solicitud": text, "herramientas": [{"tool": r["tool"], "arguments": r.get("arguments")} for r in trace if "result" in r]})
            self._memory[mem_key] = self._memory[mem_key][-5:]

        return {
            "status": status,
            "model": self.model,
            "natural_reply": answer,
            "trace": trace,
            "model_turns": turns,
            "wall_ms": round(1000 * (time.monotonic() - started)),
        }
