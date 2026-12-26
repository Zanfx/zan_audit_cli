"""Audit metrics over a normalized trade log (see csv_ingestor).

All functions are pure, side-effect free, and pandas/numpy only.

Win / Breakeven / Loss Rules
----------------------------
* ``win_rate`` is defined as ``wins / total_trades`` across all trades in the
  frame (including breakeven trades).
* A breakeven trade (``pnl_net == 0``) is NOT a win and breaks both winning
  and losing streaks.
"""
from __future__ import annotations

import math
from typing import Dict

import numpy as np
import pandas as pd


def _profit_factor(gross_profit: float, gross_loss: float) -> float:
    """Compute profit factor from non-negative gross profit and gross loss."""
    if gross_loss > 0.0:
        return float(gross_profit / gross_loss)
    if gross_profit > 0.0:
        return math.inf
    return float("nan")


def _validate_starting_equity(starting_equity: float) -> float:
    if isinstance(starting_equity, bool):
        raise ValueError("starting_equity must be a positive finite number")
    try:
        val = float(starting_equity)
    except (TypeError, ValueError) as exc:
        raise ValueError("starting_equity must be a positive finite number") from exc
    if not np.isfinite(val) or val <= 0.0:
        raise ValueError("starting_equity must be a positive finite number")
    return val


# --------------------------------------------------------------------------- #
# Summary
# --------------------------------------------------------------------------- #
def summarize(df: pd.DataFrame) -> Dict[str, float]:
    """Headline stats for the whole book.

    Keys: n_trades, net_pnl, gross_profit, gross_loss,
          profit_factor, win_rate, avg_win, avg_loss,
          expectancy, avg_r, total_risk.
    """
    n = int(len(df))
    if n == 0:
        return {
            "n_trades": 0,
            "net_pnl": 0.0,
            "gross_profit": 0.0,
            "gross_loss": 0.0,
            "profit_factor": 0.0,
            "win_rate": 0.0,
            "avg_win": 0.0,
            "avg_loss": 0.0,
            "expectancy": 0.0,
            "avg_r": 0.0,
            "total_risk": 0.0,
        }

    pnl = df["pnl_net"]
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]

    gross_profit = float(wins.sum())
    gross_loss = float(-losses.sum())  # positive magnitude
    profit_factor = _profit_factor(gross_profit, gross_loss)

    r_series = df["r_multiple"].dropna()
    avg_r = float(r_series.mean()) if len(r_series) else 0.0

    return {
        "n_trades": n,
        "net_pnl": float(pnl.sum()),
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "profit_factor": float(profit_factor),
        "win_rate": float(len(wins) / n),
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "expectancy": float(pnl.mean()),
        "avg_r": avg_r,
        "total_risk": float(df["risk_money"].sum()),
    }


# --------------------------------------------------------------------------- #
# Equity / drawdown
# --------------------------------------------------------------------------- #
def equity_curve(df: pd.DataFrame) -> pd.Series:
    """Cumulative net PnL in trade-close order (index preserved)."""
    return df["pnl_net"].cumsum()


def max_drawdown(df: pd.DataFrame, starting_equity: float = 0.0) -> float:
    """Maximum peak-to-trough drop on equity curve starting from starting_equity."""
    if len(df) == 0:
        return 0.0
    start = float(starting_equity)
    pnl_arr = df["pnl_net"].to_numpy(dtype=float)
    curve = np.concatenate(([start], start + np.cumsum(pnl_arr)))
    peak = np.maximum.accumulate(curve)
    return float(np.max(peak - curve))


def max_drawdown_pct(df: pd.DataFrame, starting_equity: float) -> float:
    """Max drawdown as a fraction of running peak starting from starting_equity."""
    start = _validate_starting_equity(starting_equity)
    if len(df) == 0:
        return 0.0
    pnl_arr = df["pnl_net"].to_numpy(dtype=float)
    curve = np.concatenate(([start], start + np.cumsum(pnl_arr)))
    if np.any(curve <= 0.0):
        return 1.0
    peak = np.maximum.accumulate(curve)
    dd_pct = (peak - curve) / peak
    val = float(np.max(dd_pct))
    return val if np.isfinite(val) else 0.0


# --------------------------------------------------------------------------- #
# Group / distribution stats
# --------------------------------------------------------------------------- #
def per_symbol_stats(df: pd.DataFrame) -> pd.DataFrame:
    """One row per symbol with n_trades, net_pnl, win_rate, profit_factor, avg_r."""
    if len(df) == 0:
        return pd.DataFrame(
            columns=[
                "symbol",
                "n_trades",
                "net_pnl",
                "win_rate",
                "profit_factor",
                "avg_r",
            ]
        )

    rows = []
    for sym, g in df.groupby("symbol", sort=True):
        n = len(g)
        pnl = g["pnl_net"]
        gw = float(pnl[pnl > 0].sum())
        gl = float(-pnl[pnl < 0].sum())
        pf = _profit_factor(gw, gl)
        rows.append(
            {
                "symbol": sym,
                "n_trades": n,
                "net_pnl": float(pnl.sum()),
                "win_rate": float((pnl > 0).sum() / n),
                "profit_factor": float(pf),
                "avg_r": float(g["r_multiple"].mean()),
            }
        )
    return pd.DataFrame(rows)


def r_multiple_stats(df: pd.DataFrame) -> Dict[str, float]:
    """Distribution of R-multiples across the book (NaNs dropped)."""
    r = df["r_multiple"].dropna()
    n = len(r)
    if n == 0:
        return {
            "n": 0,
            "mean": 0.0,
            "std": 0.0,
            "min": 0.0,
            "max": 0.0,
            "median": 0.0,
            "positive_ratio": 0.0,
            "expectancy_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
        }
    wins = r[r > 0]
    losses = r[r < 0]
    return {
        "n": n,
        "mean": float(r.mean()),
        "std": float(r.std(ddof=1)) if n > 1 else 0.0,
        "min": float(r.min()),
        "max": float(r.max()),
        "median": float(r.median()),
        "positive_ratio": float((r > 0).sum() / n),
        "expectancy_r": float(r.mean()),
        "avg_win_r": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss_r": float(losses.mean()) if len(losses) else 0.0,
    }


def streaks(df: pd.DataFrame) -> Dict[str, int]:
    """Longest consecutive win / loss streaks on net PnL (zero breaks streak)."""
    max_win = max_loss = 0
    cur_win = cur_loss = 0
    for p in df["pnl_net"].to_numpy():
        if p > 0:
            cur_win += 1
            cur_loss = 0
            max_win = max(max_win, cur_win)
        elif p < 0:
            cur_loss += 1
            cur_win = 0
            max_loss = max(max_loss, cur_loss)
        else:  # zero PnL breaks both streaks
            cur_win = cur_loss = 0
    return {"max_win_streak": int(max_win), "max_loss_streak": int(max_loss)}


def r_mean_over_std(df: pd.DataFrame) -> float:
    """Per-trade R-multiple mean / sample std (ddof=1)."""
    r = df["r_multiple"].dropna()
    if len(r) < 2:
        return 0.0
    sd = float(r.std(ddof=1))
    if sd == 0.0 or not np.isfinite(sd):
        return 0.0
    return float(r.mean() / sd)