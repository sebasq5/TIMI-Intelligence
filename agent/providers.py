"""DeepSeek provider abstraction with fail-closed external egress."""
from __future__ import annotations

import json
import os
import re
import secrets
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from contracts.types import loads_strict_json
from resources.cost_guard import CostGuard
from security.egress_guard import inspect_and_sanitize_egress

DEFAULT_ENV_FILE = Path.home() / ".config" / "finex" / "deepseek.env"


def load_provider_env(env_file: Path = DEFAULT_ENV_FILE) -> dict[str, str]:
    cfg: dict[str, str] = {}
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    for k in (
        "FINEX_LLM_PROVIDER", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL",
        "FINEX_DAILY_BUDGET_USD", "FINEX_MONTHLY_BUDGET_USD",
        "FINEX_MAX_AGENT_STEPS", "FINEX_MAX_TOOL_CALLS",
        "FINEX_EXTERNAL_FINANCIAL_DATA_ALLOWED",
    ):
        if k in os.environ and os.environ[k]:
            cfg[k] = os.environ[k]
    return cfg


@dataclass(frozen=True, slots=True)
class ProviderResponse:
    provider: str
    model: str
    content: str
    tool_calls: tuple[dict[str, Any], ...]
    input_miss_tokens: int
    input_hit_tokens: int
    output_tokens: int


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    def chat_decision(
        self,
        *,
        owner_id: str,
        conversation_id: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        schema: dict[str, Any],
        timeout_s: float,
    ) -> ProviderResponse:
        raise NotImplementedError


class DeepSeekProvider(LLMProvider):
    name = "deepseek"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "deepseek-flash",
        base_url: str = "https://api.deepseek.com",
        cost_guard: CostGuard | None = None,
        external_financial_data_allowed: bool = False,
    ) -> None:
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY no configurada")
        self._api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.cost_guard = cost_guard
        # Personal financial records must never leave this machine.
        self.external_financial_data_allowed = False

    def chat_decision(
        self,
        *,
        owner_id: str,
        conversation_id: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        schema: dict[str, Any],
        timeout_s: float,
    ) -> ProviderResponse:
        from security.strict_egress import abstract_personal_request
        # Inspect the original payload for secrets even when those values would
        # subsequently be replaced by opaque references.
        original_check = inspect_and_sanitize_egress(user_payload, external_financial_data_allowed=False)
        if not original_check.allowed:
            raise PermissionError(original_check.reason)
        user_payload, local_placeholders = abstract_personal_request(user_payload)
        # System context may include a caller-supplied reference date. Keep
        # calendar values local even when they occur outside the user payload.
        system_prompt = re.sub(r'\b20\d{2}-\d{2}(?:-\d{2})?\b', '[FECHA_LOCAL]', system_prompt)
        from security.opaque_refs import OpaqueReferences
        request_id = secrets.token_hex(16)
        references = OpaqueReferences(owner_id, request_id, ttl=max(120.0, timeout_s + 10.0))
        typed_refs = {}
        for marker, (kind, value) in local_placeholders.get('references', {}).items():
            token = references.issue(owner_id, request_id, kind, value)
            user_payload['solicitud'] = user_payload['solicitud'].replace(marker, token)
            if isinstance(user_payload.get('anterior'), dict):
                for key, prior_value in user_payload['anterior'].items():
                    if prior_value == marker:
                        user_payload['anterior'][key] = token
            typed_refs[token] = kind
        percentage_ref = None
        if 'percentage' in local_placeholders:
            percentage_ref = references.issue(owner_id, request_id, 'percentage', local_placeholders['percentage'])
            user_payload['solicitud'] = user_payload['solicitud'].replace('25 por ciento', 'porcentaje ' + percentage_ref)
            if user_payload.get('anterior', {}).get('percentage') == '25':
                user_payload['anterior']['percentage'] = percentage_ref
        if typed_refs or percentage_ref:
            user_payload['referencias'] = references.metadata(owner_id, request_id)
            system_prompt += (' Las referencias opacas representan datos privados; no inventes ni alteres referencias. '
                              'Para fechas usa la referencia exacta en fecha, inicio o fin; para meses en mes; '
                              'Para un importe usa la referencia exacta en importe_usd o amount_cents; '
                              'Para filtros usa cada referencia en su campo: merchant, recipient, account, source, sender o private_category. '
                              'para porcentaje devuelve exactamente la referencia proporcionada en percentage. '
                              'No deduzcas ni escribas sus valores; se restauran localmente.')
        egress = inspect_and_sanitize_egress(
            user_payload, external_financial_data_allowed=self.external_financial_data_allowed
        )
        if not egress.allowed:
            raise PermissionError(egress.reason)
        if self.cost_guard is not None:
            self.cost_guard.check_and_reserve()

        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(egress.sanitized_payload, ensure_ascii=False, separators=(",", ":"))},
            ],
            "temperature": 0,
            "max_tokens": 350,
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout_s) as resp:
            raw = loads_strict_json(resp.read(131073), max_bytes=131072)

        choice = (raw.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        content = str(msg.get("content") or "")
        usage = raw.get("usage") or {}
        hit = int(usage.get("prompt_cache_hit_tokens", 0) or 0)
        total_in = int(usage.get("prompt_tokens", 0) or 0)
        miss = max(0, total_in - hit)
        out = int(usage.get("completion_tokens", 0) or 0)
        if self.cost_guard is not None:
            self.cost_guard.record_usage(owner_id, conversation_id, self.name, self.model, miss, hit, out)
        if percentage_ref or typed_refs:
            parsed = loads_strict_json(content, max_bytes=8192)
            if not isinstance(parsed, dict) or (percentage_ref and parsed.get('percentage') != percentage_ref):
                raise PermissionError('El modelo no conservó la referencia de porcentaje.')
            # A category token has a single unambiguous type. Normalize the
            # equivalent public field to the private-category field locally.
            if parsed.get('private_category') is None and typed_refs.get(parsed.get('category')) == 'category':
                parsed['private_category'] = parsed['category']
                parsed['category'] = None
            entity_fields = {'merchant':'merchant','recipient':'recipient','account':'account','source':'source','category':'private_category'}
            for token, kind in typed_refs.items():
                if kind in entity_fields and parsed.get(entity_fields[kind]) != token:
                    raise PermissionError('El modelo no conservó el filtro de entidad.')
            ordered_dates = [ref for ref,kind in typed_refs.items() if kind == 'date']
            ordered_months = [ref for ref,kind in typed_refs.items() if kind == 'month']
            ordered_amounts = [ref for ref,kind in typed_refs.items() if kind == 'amount']
            def restore_typed(value, field=None):
                if isinstance(value, dict):
                    if 'inicio' in value or 'fin' in value:
                        if ordered_dates and (len(ordered_dates) != 2 or value.get('inicio') != ordered_dates[0] or value.get('fin') != ordered_dates[1]):
                            raise PermissionError('El intervalo temporal no coincide con la solicitud.')
                    if 'fecha' in value and ordered_dates and (len(ordered_dates) != 1 or value['fecha'] != ordered_dates[0]):
                        raise PermissionError('La fecha solicitada es ambigua o fue alterada.')
                    if 'mes' in value and ordered_months and (len(ordered_months) != 1 or value['mes'] != ordered_months[0]):
                        raise PermissionError('El mes solicitado es ambiguo o fue alterado.')
                    for amount_field in ('importe_usd','amount_cents'):
                        if amount_field in value and value[amount_field] is not None and ordered_amounts and (len(ordered_amounts) != 1 or value[amount_field] != ordered_amounts[0]):
                            raise PermissionError('El importe solicitado es ambiguo o fue alterado.')
                    return {k:restore_typed(v,k) for k,v in value.items()}
                if isinstance(value, list): return [restore_typed(v,field) for v in value]
                if isinstance(value, str) and 'REF_' in value.upper():
                    expected = {'percentage':'percentage','fecha':'date','inicio':'date','fin':'date','mes':'month','importe_usd':'amount','amount_cents':'amount','merchant':'merchant','recipient':'recipient','account':'account','source':'source','sender':'sender','private_category':'category'}.get(field)
                    if not expected or not value.startswith('REF_'):
                        raise PermissionError('El modelo devolvió una referencia fuera del campo autorizado.')
                    restored = references.resolve(owner_id, request_id, value, expected)
                    if field == 'amount_cents':
                        from decimal import Decimal
                        return int(Decimal(restored) * 100)
                    return restored
                if isinstance(value, str) and any(k in ('date','month') for k in typed_refs.values()) and field in ('fecha','inicio','fin','mes'):
                    raise PermissionError('El modelo no conservó la referencia temporal.')
                if field in ('importe_usd','amount_cents') and any(k == 'amount' for k in typed_refs.values()) and value is not None:
                    raise PermissionError('El modelo no conservó la referencia de importe.')
                return value
            parsed = restore_typed(parsed)
            content = json.dumps(parsed, ensure_ascii=False, separators=(',', ':'))
        elif 'REF_' in content.upper():
            raise PermissionError('El modelo devolvió una referencia no autorizada.')
        return ProviderResponse(
            provider=self.name,
            model=self.model,
            content=content,
            tool_calls=tuple(msg.get("tool_calls") or ()),
            input_miss_tokens=miss,
            input_hit_tokens=hit,
            output_tokens=out,
        )


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, *, model: str = "amadeus-opencode:latest", num_ctx: int = 4096, num_predict: int = 320) -> None:
        self.model = model
        self.num_ctx = num_ctx
        self.num_predict = num_predict

    def chat_decision(
        self,
        *,
        owner_id: str,
        conversation_id: str,
        system_prompt: str,
        user_payload: dict[str, Any],
        schema: dict[str, Any],
        timeout_s: float,
    ) -> ProviderResponse:
        raise RuntimeError("Ollama está desactivado: el proveedor configurado es DeepSeek.")

class UnavailableDeepSeekProvider(LLMProvider):
    """Fail closed when the existing DeepSeek configuration is unavailable."""
    name = "deepseek"
    external_financial_data_allowed = False

    def __init__(self, model: str = "deepseek-flash") -> None:
        self.model = model

    def chat_decision(self, **kwargs):
        raise RuntimeError("DeepSeek no está configurado o no está disponible.")


class ProviderFactory:
    @staticmethod
    def build(cost_guard: CostGuard | None = None, env_file: Path = DEFAULT_ENV_FILE) -> tuple[LLMProvider, LLMProvider]:
        cfg = load_provider_env(env_file)
        api_key = cfg.get("DEEPSEEK_API_KEY", "")
        if api_key:
            primary: LLMProvider = DeepSeekProvider(
                api_key=api_key,
                model=cfg.get("DEEPSEEK_MODEL", "deepseek-flash"),
                base_url=cfg.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                cost_guard=cost_guard,
                external_financial_data_allowed=False,
            )
        else:
            primary = UnavailableDeepSeekProvider(cfg.get("DEEPSEEK_MODEL", "deepseek-flash"))
        # Retain the tuple interface for existing callers; both references are
        # the same provider and no local fallback is constructed.
        return primary, primary
