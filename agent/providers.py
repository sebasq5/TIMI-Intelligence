"""Pluggable LLM provider abstraction: DeepSeek API (OpenAI-compatible) + local Ollama fallback."""
from __future__ import annotations

import json
import os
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
        self.external_financial_data_allowed = external_financial_data_allowed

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
        if self.cost_guard is not None:
            self.cost_guard.check_and_reserve()
        egress = inspect_and_sanitize_egress(
            user_payload, external_financial_data_allowed=self.external_financial_data_allowed
        )
        if not egress.allowed:
            raise PermissionError(egress.reason)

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
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False, separators=(",", ":"))},
            ],
            "stream": False,
            "think": False,
            "keep_alive": "10m",
            "format": schema,
            "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": self.num_predict, "num_thread": 4},
        }
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout_s) as resp:
            raw = loads_strict_json(resp.read(65537), max_bytes=65536)
        content = str((raw.get("message") or {}).get("content") or "")
        return ProviderResponse(
            provider=self.name,
            model=self.model,
            content=content,
            tool_calls=(),
            input_miss_tokens=int(raw.get("prompt_eval_count", 0) or 0),
            input_hit_tokens=0,
            output_tokens=int(raw.get("eval_count", 0) or 0),
        )


class ProviderFactory:
    @staticmethod
    def build(cost_guard: CostGuard | None = None, env_file: Path = DEFAULT_ENV_FILE) -> tuple[LLMProvider, OllamaProvider]:
        cfg = load_provider_env(env_file)
        fallback = OllamaProvider()
        want = cfg.get("FINEX_LLM_PROVIDER", "ollama").lower()
        api_key = cfg.get("DEEPSEEK_API_KEY", "")
        if want == "deepseek" and api_key:
            primary: LLMProvider = DeepSeekProvider(
                api_key=api_key,
                model=cfg.get("DEEPSEEK_MODEL", "deepseek-flash"),
                base_url=cfg.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                cost_guard=cost_guard,
                external_financial_data_allowed=cfg.get("FINEX_EXTERNAL_FINANCIAL_DATA_ALLOWED", "false").lower() == "true",
            )
            return primary, fallback
        return fallback, fallback
