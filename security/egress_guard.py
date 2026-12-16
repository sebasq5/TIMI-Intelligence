"""Privacy egress guard for external LLM providers (LOPDP-aligned data minimization)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bya29\.[A-Za-z0-9._-]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}\b", re.I),
    re.compile(r"%PDF-1\.\d"),
)
_ACCOUNT_OR_ID_RE = re.compile(r"\b\d{8,16}\b")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


@dataclass(frozen=True, slots=True)
class EgressDecision:
    allowed: bool
    reason: str
    sanitized_payload: Any


def inspect_and_sanitize_egress(
    payload: Any,
    *,
    external_financial_data_allowed: bool = False,
) -> EgressDecision:
    """Inspect outbound data before transmitting to an external LLM provider.

    Always blocks credentials, OAuth tokens, and raw PDFs.
    When external_financial_data_allowed is False, redacts emails, 8-16 digit account/ID numbers,
    and strips private raw tool observations (sending only abstract observation summaries).
    """
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    for pat in _SECRET_PATTERNS:
        if pat.search(serialized):
            return EgressDecision(False, "Bloqueado por egress_guard: credencial, token o PDF detectado.", None)

    if external_financial_data_allowed:
        return EgressDecision(True, "OK", payload)

    def _clean(obj: Any) -> Any:
        if isinstance(obj, str):
            s = _EMAIL_RE.sub("[EMAIL_REDACTADO]", obj)
            s = _ACCOUNT_OR_ID_RE.sub("[NUM_REDACTADO]", s)
            return s
        if isinstance(obj, list):
            return [_clean(x) for x in obj]
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k in ("body_text", "raw_html", "pdf_bytes", "merchant", "beneficiario", "access_token", "refresh_token"):
                    out[k] = "[DATO_PRIVADO_LOCAL]"
                elif k == "resultado" and isinstance(v, dict):
                    # Send only abstract metadata (keys + status) to external LLM; final numbers rendered locally!
                    out[k] = {"estado": "observacion_verificada_local", "campos": sorted(v.keys())}
                else:
                    out[k] = _clean(v)
            return out
        return obj

    return EgressDecision(True, "Minimizado para proveedor externo", _clean(payload))
