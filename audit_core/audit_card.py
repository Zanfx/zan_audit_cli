"""Audit scorecard assembly, verdict evaluation, and JSON serialization helpers.

Provides ``verdict(card)``, ``build_scorecard(...)``, and ``json_safe(obj)``
over normalized trade logs without mutating caller inputs.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from audit_core.audit_metrics import streaks, summarize
from audit_core.audit_scorecard import (
    breakeven_cost_multiplier,
    cost_stress,
    edge_ci,
    max_drawdown_r,
    period_stats,
    symbol_concentration,
)
from audit_core.audit_simulation import drawdown_simulation

FEE_GREEN_MIN = 3.0
FEE_YELLOW_MIN = 1.5

CONC_GREEN_MAX = 0.5
CONC_YELLOW_MAX = 0.7

STAB_MIN_YEAR_TRADES = 10
STAB_MIN_YEARS = 2

DD_GREEN_MAX = 0.25
DD_YELLOW_MAX = 0.40

DQ_GREEN_MIN_TRADES = 100
DQ_RED_BELOW_TRADES = 30


def _is_nan(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        f = float(val)
    except (TypeError, ValueError):
        return False
    return math.isnan(f)


def _check_edge(card: Dict[str, Any]) -> Dict[str, str]:
    mean_r = float(card["mean_r"])
    edge = card.get("edge") or {}
    lo = float(edge["lo"])
    reliable = edge.get("reliable") is True

    if mean_r <= 0.0:
        return {
            "name": "edge",
            "status": "red",
            "message": f"Mean R {mean_r:+.3f} is not positive (90% CI lo {lo:+.3f}).",
        }
    if lo > 0.0 and reliable:
        return {
            "name": "edge",
            "status": "green",
            "message": f"Mean R {mean_r:+.3f}, 90% CI lower bound {lo:+.3f} (reliable).",
        }
    return {
        "name": "edge",
        "status": "yellow",
        "message": f"Mean R {mean_r:+.3f}, 90% CI lo {lo:+.3f}, reliable={reliable}.",
    }


def _check_fee_robustness(card: Dict[str, Any]) -> Dict[str, str]:
    be = card.get("breakeven_multiplier")
    if be is None or _is_nan(be):
        return {
            "name": "fee_robustness",
            "status": "na",
            "message": "Breakeven cost multiplier unavailable (n/a).",
        }

    val = float(be)
    if math.isinf(val) and val > 0.0:
        return {
            "name": "fee_robustness",
            "status": "green",
            "message": f"Breakeven cost multiplier inf (>= {FEE_GREEN_MIN:.1f}x).",
        }
    if val >= FEE_GREEN_MIN:
        return {
            "name": "fee_robustness",
            "status": "green",
            "message": f"Breakeven cost multiplier {val:.2f}x (>= {FEE_GREEN_MIN:.1f}x).",
        }
    if val >= FEE_YELLOW_MIN:
        return {
            "name": "fee_robustness",
            "status": "yellow",
            "message": f"Breakeven cost multiplier {val:.2f}x (>= {FEE_YELLOW_MIN:.1f}x).",
        }
    return {
        "name": "fee_robustness",
        "status": "red",
        "message": f"Breakeven cost multiplier {val:.2f}x (< {FEE_YELLOW_MIN:.1f}x).",
    }


def _check_concentration(card: Dict[str, Any]) -> Dict[str, str]:
    conc = card.get("concentration") or {}
    applicable = conc.get("applicable") is True
    if not applicable:
        return {
            "name": "concentration",
            "status": "na",
            "message": "Symbol concentration not applicable (< 2 symbols).",
        }

    top_share = conc.get("top_share")
    if top_share is None or _is_nan(top_share):
        return {
            "name": "concentration",
            "status": "red",
            "message": "Top symbol share is NaN (non-positive total R).",
        }

    share = float(top_share)
    if share <= CONC_GREEN_MAX:
        return {
            "name": "concentration",
            "status": "green",
            "message": f"Top symbol share {share:.3f} (<= {CONC_GREEN_MAX:.2f}).",
        }
    if share <= CONC_YELLOW_MAX:
        return {
            "name": "concentration",
            "status": "yellow",
            "message": f"Top symbol share {share:.3f} (<= {CONC_YELLOW_MAX:.2f}).",
        }
    return {
        "name": "concentration",
        "status": "red",
        "message": f"Top symbol share {share:.3f} (> {CONC_YELLOW_MAX:.2f}).",
    }


def _check_stability(card: Dict[str, Any]) -> Dict[str, str]:
    yearly = card.get("yearly") or []
    eligible = [
        y for y in yearly
        if int(y.get("n_trades", 0)) >= STAB_MIN_YEAR_TRADES
    ]
    n = len(eligible)
    if n < STAB_MIN_YEARS:
        return {
            "name": "stability",
            "status": "na",
            "message": f"Only {n} eligible years with >= {STAB_MIN_YEAR_TRADES} trades (< {STAB_MIN_YEARS}).",
        }

    pos = sum(1 for y in eligible if float(y.get("mean_r", 0.0)) > 0.0)
    if 5 * pos >= 4 * n:
        status = "green"
    elif 2 * pos >= n:
        status = "yellow"
    else:
        status = "red"

    return {
        "name": "stability",
        "status": status,
        "message": f"Positive years {pos}/{n} across years with >= {STAB_MIN_YEAR_TRADES} trades.",
    }


def _check_drawdown_risk(card: Dict[str, Any]) -> Dict[str, str]:
    sim = card.get("simulation_clustered") or {}
    p90 = float(sim["p90_max_dd"])

    if p90 <= DD_GREEN_MAX:
        status = "green"
    elif p90 <= DD_YELLOW_MAX:
        status = "yellow"
    else:
        status = "red"

    return {
        "name": "drawdown_risk",
        "status": status,
        "message": f"Clustered p90 max DD {p90:.3f} (green <= {DD_GREEN_MAX:.2f}, yellow <= {DD_YELLOW_MAX:.2f}).",
    }


def _check_data_quality(card: Dict[str, Any]) -> Dict[str, str]:
    n_trades = int(card["n_trades"])
    funding_ok = card.get("funding_included") is True
    has_fees = card.get("has_fees") is True

    if n_trades < DQ_RED_BELOW_TRADES:
        return {
            "name": "data_quality",
            "status": "red",
            "message": f"Only {n_trades} trades (< {DQ_RED_BELOW_TRADES} minimum).",
        }

    issues: List[str] = []
    if n_trades < DQ_GREEN_MIN_TRADES:
        issues.append(f"low trade count ({n_trades} < {DQ_GREEN_MIN_TRADES})")
    if not funding_ok:
        issues.append("funding unverified")
    if not has_fees:
        issues.append("fees column missing or incomplete")

    if issues:
        return {
            "name": "data_quality",
            "status": "yellow",
            "message": f"Caveats ({n_trades} trades): " + ", ".join(issues) + ".",
        }

    return {
        "name": "data_quality",
        "status": "green",
        "message": f"Data quality solid: {n_trades} trades, fees and funding verified.",
    }


def verdict(card: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate a scorecard dict and return headline, counts, and ordered checks."""
    checks = [
        _check_edge(card),
        _check_fee_robustness(card),
        _check_concentration(card),
        _check_stability(card),
        _check_drawdown_risk(card),
        _check_data_quality(card),
    ]

    counts = {"green": 0, "yellow": 0, "red": 0, "na": 0}
    for chk in checks:
        counts[chk["status"]] += 1

    edge_status = checks[0]["status"]
    has_red = counts["red"] > 0
    has_yellow = counts["yellow"] > 0

    if has_red and edge_status == "red":
        headline = "NO_EDGE"
    elif has_red:
        headline = "NEEDS_ATTENTION"
    elif has_yellow:
        headline = "CAVEATS"
    else:
        headline = "PASS"

    return {
        "headline": headline,
        "counts": counts,
        "checks": checks,
    }


def build_scorecard(
    df: pd.DataFrame,
    risk_fraction: float = 0.01,
    n_paths: int = 10000,
    seed: int = 1,
    block_size: int = 20,
    funding_included: Optional[bool] = None,
) -> Dict[str, Any]:
    """Build a structured audit scorecard from a trade DataFrame."""
    if len(df) == 0:
        raise ValueError("trade log contains no trades (0 rows)")

    if funding_included is not None and not isinstance(funding_included, bool):
        raise ValueError("funding_included must be True, False, or None")

    work = df.copy(deep=True)
    ts_utc = pd.to_datetime(work["exit_time"], utc=True)
    first_exit = str(ts_utc.min().strftime("%Y-%m-%d"))
    last_exit = str(ts_utc.max().strftime("%Y-%m-%d"))

    n_trades = int(len(work))
    mean_r = float(work["r_multiple"].mean())
    summary_data = summarize(work)
    edge_data = edge_ci(work)

    has_fees = False
    if "fees" in work.columns:
        fees_num = pd.to_numeric(work["fees"], errors="coerce")
        try:
            fees_arr = fees_num.to_numpy(dtype=float)
            if bool(np.isfinite(fees_arr).all()):
                work["fees"] = fees_num.astype(float)
                has_fees = True
        except (TypeError, ValueError):
            has_fees = False

    if has_fees:
        stress_df = cost_stress(work)
        fee_stress: Optional[List[Dict[str, Any]]] = [
            {
                "multiplier": float(row["multiplier"]),
                "mean_r": float(row["mean_r"]),
                "net_pnl": float(row["net_pnl"]),
                "profit_factor": float(row["profit_factor"]),
            }
            for _, row in stress_df.iterrows()
        ]
        be_mult: Optional[float] = float(breakeven_cost_multiplier(work))
    else:
        fee_stress = None
        be_mult = None

    conc_data = symbol_concentration(work)
    yearly_df = period_stats(work, "year")
    yearly_rows: List[Dict[str, Any]] = [
        {
            "period": str(row["period"]),
            "n_trades": int(row["n_trades"]),
            "mean_r": float(row["mean_r"]),
            "net_pnl": float(row["net_pnl"]),
        }
        for _, row in yearly_df.iterrows()
    ]

    max_dd_r_val = float(max_drawdown_r(work))
    streaks_data = streaks(work)

    sim_shuffled = drawdown_simulation(
        work,
        risk_fraction=risk_fraction,
        n_paths=n_paths,
        block_size=1,
        seed=seed,
    )
    sim_clustered = drawdown_simulation(
        work,
        risk_fraction=risk_fraction,
        n_paths=n_paths,
        block_size=block_size,
        seed=seed,
    )

    params = {
        "risk_fraction": risk_fraction,
        "n_paths": n_paths,
        "seed": seed,
        "block_size": block_size,
    }

    return {
        "n_trades": n_trades,
        "first_exit": first_exit,
        "last_exit": last_exit,
        "mean_r": mean_r,
        "summary": summary_data,
        "edge": edge_data,
        "fee_stress": fee_stress,
        "breakeven_multiplier": be_mult,
        "concentration": conc_data,
        "yearly": yearly_rows,
        "max_dd_r": max_dd_r_val,
        "streaks": streaks_data,
        "simulation_shuffled": sim_shuffled,
        "simulation_clustered": sim_clustered,
        "funding_included": funding_included,
        "has_fees": has_fees,
        "params": params,
    }


def json_safe(obj: Any) -> Any:
    """Recursively convert an object into strict JSON-serializable primitives."""
    if obj is None or isinstance(obj, str):
        return obj

    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)

    if isinstance(obj, (int, np.integer)):
        return int(obj)

    if isinstance(obj, (float, np.floating)):
        val = float(obj)
        if math.isnan(val):
            return None
        if math.isinf(val):
            return "inf" if val > 0.0 else "-inf"
        return val

    if obj is pd.NaT:
        return None

    if isinstance(obj, pd.Timestamp):
        if pd.isna(obj):
            return None
        return obj.isoformat()

    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}

    if isinstance(obj, (list, tuple, np.ndarray)):
        return [json_safe(item) for item in obj]

    raise TypeError(f"json_safe: unsupported type {type(obj).__name__}")