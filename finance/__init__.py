"""Exact integer-cent financial engine and synthetic dataset for FINEX Research 08.3.1."""
from .dataset import build_synthetic_dataset, default_horn_rules
from .engine import FinanceResult, evaluate_financial_query

__all__ = [
    "FinanceResult",
    "build_synthetic_dataset",
    "default_horn_rules",
    "evaluate_financial_query",
]
