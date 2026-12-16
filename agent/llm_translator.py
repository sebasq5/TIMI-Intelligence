"""Untrusted local LLM JSON proposal translator (P0 — Ollama qwen2.5-coder:3b).

- Fixed local URL (http://127.0.0.1:11434/api/generate), NO redirects, NO env proxies.
- Incremental bounded HTTP response read (max 32 KiB).
- Strict closed schema validation: NO defaults via `or`, NO missing keys,
  distinct tx_pair mandatory for IS_DUPLICATE, category mandatory for BUDGET_STATUS,
  explicit `{intent, reason}` schema for OUT_OF_SCOPE / CLARIFICATION_REQUIRED.
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from typing import Any

from contracts.types import (
    AllowedIntent,
    ContractError,
    DEMO_CLOCK_DATE,
    REGISTERED_CATEGORIES,
    loads_strict_json,
    validate_date_range,
    validate_id,
    validate_positive_finite_float,
    validate_text,
)

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_MODEL_TAG = "qwen2.5-coder:3b"
MAX_HTTP_RESPONSE_BYTES = 32768

_SYSTEM_PROMPT = (
    "Eres un traductor estricto de consultas financieras en español a JSON. "
    f"Fecha demo actual: {DEMO_CLOCK_DATE}. Mes actual: period_start='2026-12-01', period_end='2027-01-01'. "
    "Si es una consulta financiera válida, devuelve EXACTAMENTE estas 5 claves: "
    '{"intent":"TOTAL_EXPENSES|TOTAL_INCOME|BALANCE_FLOW|BUDGET_STATUS|IS_DUPLICATE|KNOWLEDGE_STATUS|EXPLAIN",'
    '"category":"alimentacion"|"transporte"|"salario"|null,'
    '"period_start":"YYYY-MM-DD","period_end":"YYYY-MM-DD","tx_pair":null}. '
    "IMPORTANTE: usa null de JSON (sin comillas) cuando category o tx_pair no apliquen. "
    "Si está fuera de alcance o falta información, devuelve EXACTAMENTE 2 claves: "
    '{"intent":"OUT_OF_SCOPE"|"CLARIFICATION_REQUIRED","reason":"explicacion breve"}. '
    "Nunca agregues otras claves."
)

_QUERY_KEYS = frozenset({"intent", "category", "period_start", "period_end", "tx_pair"})
_ABSTAIN_KEYS = frozenset({"intent", "reason"})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise ContractError(f"HTTP redirect blocked: {code}")


@dataclass(frozen=True, slots=True)
class LLMProposalResult:
    ok: bool
    model_tag: str
    latency_ms: float
    raw_text: str
    validated_proposal: dict[str, Any] | None
    rejection_reason: str | None


def validate_llm_proposal(raw_text: str) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Strictly validate untrusted LLM JSON proposal with exact required keys and zero defaults."""
    try:
        obj = loads_strict_json(raw_text, max_bytes=4096)
        if type(obj) is not dict:
            raise ContractError("LLM proposal must be a JSON object")

        intent_raw = obj.get("intent")
        if type(intent_raw) is not str:
            raise ContractError("LLM proposal 'intent' must be a strict string")

        # Abstention schema: exact keys {"intent", "reason"}
        if intent_raw in ("OUT_OF_SCOPE", "CLARIFICATION_REQUIRED"):
            if set(obj.keys()) != _ABSTAIN_KEYS:
                raise ContractError(f"Abstention proposal must have exact keys {sorted(_ABSTAIN_KEYS)}, got {sorted(obj.keys())}")
            reason = validate_text(obj["reason"], "reason", max_bytes=512).strip()
            if not reason:
                raise ContractError("Abstention proposal 'reason' must be non-empty")
            return True, {"intent": intent_raw, "reason": reason}, None

        # Query schema: exact keys {"intent", "category", "period_start", "period_end", "tx_pair"}
        if set(obj.keys()) != _QUERY_KEYS:
            raise ContractError(f"Query proposal must have exact keys {sorted(_QUERY_KEYS)}, got {sorted(obj.keys())}")

        intent = AllowedIntent(intent_raw)

        # Strict date validation (no `or` defaults; rejects False/0/None/non-ISO)
        p_start = obj["period_start"]
        p_end = obj["period_end"]
        if type(p_start) is not str or type(p_end) is not str:
            raise ContractError("period_start and period_end must be strict ISO date strings")
        validate_date_range(p_start, p_end)

        # Strict category validation (None or registered str; rejects "null")
        cat = obj["category"]
        if cat is not None:
            if type(cat) is not str or cat not in REGISTERED_CATEGORIES:
                raise ContractError(f"Invalid or unregistered category: {cat!r}")
        if intent == AllowedIntent.BUDGET_STATUS and cat is None:
            raise ContractError("BUDGET_STATUS requires a registered category (not null)")

        # Strict tx_pair validation
        tx_pair_raw = obj["tx_pair"]
        tx_pair: tuple[str, str] | None = None
        if intent == AllowedIntent.IS_DUPLICATE:
            if type(tx_pair_raw) is not list or len(tx_pair_raw) != 2:
                raise ContractError("IS_DUPLICATE requires tx_pair as a 2-element list of distinct IDs")
            a = validate_id(tx_pair_raw[0], "tx_pair[0]")
            b = validate_id(tx_pair_raw[1], "tx_pair[1]")
            if a == b:
                raise ContractError("IS_DUPLICATE requires two distinct transaction IDs")
            tx_pair = (a, b)
        else:
            if tx_pair_raw is not None:
                raise ContractError(f"Intent {intent.value} must have tx_pair=null")

        return True, {
            "intent": intent.value,
            "category": cat,
            "period_start": p_start,
            "period_end": p_end,
            "tx_pair": tx_pair,
        }, None
    except Exception as exc:
        return False, None, f"LLM_PROPOSAL_REJECTED: {exc}"


def check_proposal_alignment(user_query: str, proposal: dict[str, Any]) -> tuple[bool, str | None]:
    """Verify the LLM proposal does not materially contradict deterministic constraints (intent, category, both period ends, tx_pair)."""
    from agent.interpreter import interpret_spanish_query
    from contracts.types import AgentStatus

    ref = interpret_spanish_query(user_query)
    intent = proposal.get("intent")
    cat = proposal.get("category")
    p_start = proposal.get("period_start")
    p_end = proposal.get("period_end")
    tx_pair = proposal.get("tx_pair")

    if ref.status == AgentStatus.VERIFIED and ref.intent is not None:
        if intent != ref.intent.value:
            return False, f"INTENT_ALIGNMENT_MISMATCH: expected {ref.intent.value}, got {intent}"
        if cat != ref.category:
            return False, f"INTENT_ALIGNMENT_MISMATCH: expected category={ref.category!r}, got {cat!r}"
        if p_start != ref.period_start or p_end != ref.period_end:
            return False, f"INTENT_ALIGNMENT_MISMATCH: expected period [{ref.period_start},{ref.period_end}), got [{p_start},{p_end})"
        if tx_pair != ref.tx_pair:
            return False, f"INTENT_ALIGNMENT_MISMATCH: expected tx_pair={ref.tx_pair!r}, got {tx_pair!r}"
        return True, None

    # Fallback keyword checks if deterministic interpreter abstained
    import unicodedata
    norm = "".join(
        ch for ch in unicodedata.normalize("NFKD", user_query.lower())
        if not unicodedata.combining(ch)
    )
    if any(w in norm for w in ("transporte", "metro", "bus")) and cat != "transporte":
        return False, "INTENT_ALIGNMENT_MISMATCH: user asked about transporte"
    if any(w in norm for w in ("alimentacion", "comida", "supermercado")) and cat != "alimentacion":
        return False, "INTENT_ALIGNMENT_MISMATCH: user asked about alimentacion"
    if any(w in norm for w in ("gasto", "gaste", "gastado", "egreso")) and intent == "TOTAL_INCOME":
        return False, "INTENT_ALIGNMENT_MISMATCH: user asked about expenses, got TOTAL_INCOME"
    if any(w in norm for w in ("ingreso", "ingresos", "salario", "sueldo")) and intent == "TOTAL_EXPENSES":
        return False, "INTENT_ALIGNMENT_MISMATCH: user asked about income, got TOTAL_EXPENSES"
    return True, None


def propose_with_local_ollama(
    user_query: str,
    model_tag: str = DEFAULT_MODEL_TAG,
    timeout_s: float = 12.0,
) -> LLMProposalResult:
    """Call fixed local Ollama endpoint with no redirects, no proxies, and bounded read."""
    timeout_s = validate_positive_finite_float(timeout_s, "timeout_s")
    payload = json.dumps({
        "model": model_tag,
        "system": _SYSTEM_PROMPT,
        "prompt": user_query,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "num_predict": 160},
    }).encode("utf-8")

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirectHandler(),
    )
    req = urllib.request.Request(
        DEFAULT_OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.monotonic()
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            raw_bytes = resp.read(MAX_HTTP_RESPONSE_BYTES + 1)
            if len(raw_bytes) > MAX_HTTP_RESPONSE_BYTES:
                raise ContractError(f"Ollama HTTP response exceeded {MAX_HTTP_RESPONSE_BYTES} bytes")
        latency_ms = (time.monotonic() - t0) * 1000.0
        body = json.loads(raw_bytes.decode("utf-8"))
        raw_text = str(body.get("response", ""))
        ok, validated, reason = validate_llm_proposal(raw_text)
        return LLMProposalResult(ok, model_tag, latency_ms, raw_text, validated, reason)
    except Exception as exc:
        latency_ms = (time.monotonic() - t0) * 1000.0
        return LLMProposalResult(False, model_tag, latency_ms, "", None, f"OLLAMA_ERROR: {exc}")
