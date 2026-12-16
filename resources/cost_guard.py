"""Atomic API cost and budget controller for external LLM providers.

Official DeepSeek pricing verified 2026-12-15 (Peak USD per 1M tokens, conservative upper bound):
- deepseek-flash: input cache-miss $0.30, input cache-hit $0.006, output $1.20
- deepseek-v4-pro: input cache-miss $1.32, input cache-hit $0.044, output $3.96
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any

PRICING_DATE = "2026-12-15"
PRICING_PER_1M_USD: dict[str, dict[str, Decimal]] = {
    "deepseek-flash": {
        "input_miss": Decimal("0.30"),
        "input_hit": Decimal("0.006"),
        "output": Decimal("1.20"),
    },
    "deepseek-v4-pro": {
        "input_miss": Decimal("1.32"),
        "input_hit": Decimal("0.044"),
        "output": Decimal("3.96"),
    },
}


class BudgetExceededError(RuntimeError):
    """Raised when daily/monthly budget or emergency kill-switch blocks an external call."""


def estimate_cost_usd(model: str, input_miss: int, input_hit: int, output_tokens: int) -> Decimal:
    rates = PRICING_PER_1M_USD.get(model, PRICING_PER_1M_USD["deepseek-flash"])
    m = Decimal("1000000")
    cost = (
        Decimal(max(0, input_miss)) * rates["input_miss"] / m
        + Decimal(max(0, input_hit)) * rates["input_hit"] / m
        + Decimal(max(0, output_tokens)) * rates["output"] / m
    )
    return cost.quantize(Decimal("0.000001"))


class CostGuard:
    def __init__(
        self,
        db_path: str | Path,
        *,
        daily_budget_usd: Decimal = Decimal("0.50"),
        monthly_budget_usd: Decimal = Decimal("5.00"),
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.daily_budget_usd = Decimal(str(daily_budget_usd))
        self.monthly_budget_usd = Decimal(str(monthly_budget_usd))
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS api_usage_log(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    day TEXT NOT NULL,
                    month TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_miss_tokens INTEGER NOT NULL,
                    input_hit_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    estimated_cost_usd TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS api_control(
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

    def set_emergency_stop(self, enabled: bool) -> None:
        conn = self._connect()
        try:
            conn.execute("INSERT OR REPLACE INTO api_control(key, value) VALUES('emergency_stop', ?)", ("1" if enabled else "0",))
            conn.commit()
        finally:
            conn.close()

    def is_emergency_stopped(self) -> bool:
        conn = self._connect()
        try:
            row = conn.execute("SELECT value FROM api_control WHERE key='emergency_stop'").fetchone()
            return bool(row and row["value"] == "1")
        finally:
            conn.close()

    def usage_summary(self, now: dt.datetime | None = None) -> dict[str, Any]:
        ref = now or dt.datetime.now(dt.timezone.utc)
        day = ref.strftime("%Y-%m-%d")
        month = ref.strftime("%Y-%m")
        conn = self._connect()
        try:
            d_rows = conn.execute("SELECT estimated_cost_usd, input_miss_tokens, input_hit_tokens, output_tokens FROM api_usage_log WHERE day=?", (day,)).fetchall()
            m_rows = conn.execute("SELECT estimated_cost_usd FROM api_usage_log WHERE month=?", (month,)).fetchall()
        finally:
            conn.close()
        day_cost = sum((Decimal(r["estimated_cost_usd"]) for r in d_rows), Decimal("0"))
        month_cost = sum((Decimal(r["estimated_cost_usd"]) for r in m_rows), Decimal("0"))
        return {
            "pricing_date": PRICING_DATE,
            "daily_spent_usd": str(day_cost),
            "daily_budget_usd": str(self.daily_budget_usd),
            "monthly_spent_usd": str(month_cost),
            "monthly_budget_usd": str(self.monthly_budget_usd),
            "daily_calls": len(d_rows),
            "monthly_calls": len(m_rows),
            "emergency_stop": self.is_emergency_stopped(),
            "note": "Costos estimados según tarifas oficiales; no constituyen facturación del proveedor.",
        }

    def check_and_reserve(self, estimated_reserve_usd: Decimal = Decimal("0.005")) -> None:
        if self.is_emergency_stopped():
            raise BudgetExceededError("Interruptor de emergencia de API activado.")
        summary = self.usage_summary()
        if Decimal(summary["daily_spent_usd"]) + estimated_reserve_usd > self.daily_budget_usd:
            raise BudgetExceededError("Presupuesto diario de API excedido.")
        if Decimal(summary["monthly_spent_usd"]) + estimated_reserve_usd > self.monthly_budget_usd:
            raise BudgetExceededError("Presupuesto mensual de API excedido.")

    def record_usage(
        self,
        owner_id: str,
        conversation_id: str,
        provider: str,
        model: str,
        input_miss: int,
        input_hit: int,
        output_tokens: int,
    ) -> Decimal:
        cost = estimate_cost_usd(model, input_miss, input_hit, output_tokens) if provider != "ollama" else Decimal("0")
        now = dt.datetime.now(dt.timezone.utc)
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO api_usage_log(
                    ts_utc, day, month, owner_id, conversation_id, provider, model,
                    input_miss_tokens, input_hit_tokens, output_tokens, estimated_cost_usd
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    now.isoformat(), now.strftime("%Y-%m-%d"), now.strftime("%Y-%m"),
                    owner_id, conversation_id, provider, model,
                    input_miss, input_hit, output_tokens, str(cost),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return cost
