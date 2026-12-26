"""Offline CSV Trade-Log Auditor — pure pandas/numpy, zero network."""
from __future__ import annotations

from .csv_ingestor import load_trade_csv
from .audit_metrics import (
    summarize,
    equity_curve,
    max_drawdown,
    max_drawdown_pct,
    per_symbol_stats,
    r_multiple_stats,
    streaks,
    r_mean_over_std,
)

__all__ = [
    "load_trade_csv",
    "summarize",
    "equity_curve",
    "max_drawdown",
    "max_drawdown_pct",
    "per_symbol_stats",
    "r_multiple_stats",
    "streaks",
    "r_mean_over_std",
]