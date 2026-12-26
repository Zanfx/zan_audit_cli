"""Scorecard diagnostics over a normalized trade log.

Functions Included
------------------
* ``cost_stress(df, multipliers=(1, 1.5, 2, 3))``: Stress-tests execution cost
  multipliers ``m`` where ``stressed_pnl = pnl_net - (m - 1) * fees`` and
  ``stressed_r = stressed_pnl / risk_money``.
* ``breakeven_cost_multiplier(df)``: Computes the cost multiplier ``m`` at
  which expected trade return reaches zero.
* ``max_drawdown_r(df)``: Maximum peak-to-trough drawdown in R-multiple units
  starting from ``0.0``.
* ``symbol_concentration(df)``: Concentration share and applicability of the
  top symbol ranked by cumulative ``r_multiple``.
* ``period_stats(df, period)``: Aggregated trade count, mean R, and net PnL
  grouped by ``"year"``, ``"quarter"``, or ``"month"`` in UTC.
* ``edge_ci(df, draws=10000, seed=1, alpha=0.10)``: Monthly cluster-bootstrap
  confidence interval for mean R-multiple.

Accounting & Cost Semantics
---------------------------
* ``pnl_net`` is already fees-inclusive at the baseline multiplier ``m = 1``
  (any funding adjustments are handled upstream by the client/ingestor).
* ``fees`` is the baseline cost paid per trade; scaling costs by multiplier
  ``m`` shifts net PnL by ``-(m - 1) * fees`` relative to the baseline
  ``pnl_net``.
* ``risk_money`` is the planned risk per trade at entry and is held fixed
  under cost stress so stressed R is ``stressed_pnl / risk_money``.
"""
from __future__ import annotations

import math
from typing import Dict, Sequence, Tuple

import numpy as np
import pandas as pd

from audit_core.audit_metrics import _profit_factor

_VALID_PERIODS = frozenset({"year", "quarter", "month"})
_MONEY_COST_COLUMNS = ("fees", "slippage", "cost")
_R_COST_COLUMNS = ("cost_r", "slippage_r")


def cluster_bootstrap_ci(
    values: Sequence[float],
    clusters: Sequence[object],
    draws: int = 10000,
    seed: int = 1,
    alpha: float = 0.10,
) -> Tuple[float, float]:
    """Compute a percentile CI by resampling clusters with replacement."""
    if isinstance(draws, bool) or not isinstance(draws, (int, np.integer)):
        raise ValueError("draws must be a positive integer")
    draws = int(draws)
    if draws <= 0:
        raise ValueError("draws must be a positive integer")

    if isinstance(seed, bool) or not isinstance(seed, (int, np.integer)):
        raise ValueError("seed must be a non-negative integer")
    seed = int(seed)
    if seed < 0:
        raise ValueError("seed must be a non-negative integer")

    try:
        alpha_value = float(alpha)
    except (TypeError, ValueError) as exc:
        raise ValueError("alpha must be a finite number strictly between 0 and 1") from exc
    if not np.isfinite(alpha_value) or not 0.0 < alpha_value < 1.0:
        raise ValueError("alpha must be a finite number strictly between 0 and 1")

    try:
        value_array = np.asarray(values, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("values must contain only numeric values") from exc
    value_array = value_array.reshape(-1)
    cluster_array = list(clusters)

    if value_array.size == 0:
        raise ValueError("values must not be empty")
    if len(cluster_array) != value_array.size:
        raise ValueError("values and clusters must have the same length")
    if not np.isfinite(value_array).all():
        raise ValueError("values must contain only finite numbers")

    cluster_positions: Dict[object, list[int]] = {}
    for position, cluster in enumerate(cluster_array):
        try:
            cluster_positions.setdefault(cluster, []).append(position)
        except TypeError as exc:
            raise ValueError("cluster labels must be hashable") from exc

    cluster_keys = list(cluster_positions)
    position_groups = [cluster_positions[key] for key in cluster_keys]
    rng = np.random.default_rng(seed)

    boot_means = np.empty(draws, dtype=float)
    n_clusters = len(position_groups)
    for draw in range(draws):
        sampled_positions = rng.integers(0, n_clusters, size=n_clusters)
        resampled = np.concatenate([
            value_array[position_groups[cluster_index]]
            for cluster_index in sampled_positions
        ])
        boot_means[draw] = float(np.mean(resampled))

    lower_quantile = alpha_value / 2.0
    upper_quantile = 1.0 - lower_quantile
    lo, hi = np.quantile(
        boot_means,
        [lower_quantile, upper_quantile],
        method="linear",
    )
    return float(lo), float(hi)


def _require_non_empty(df: pd.DataFrame) -> None:
    if len(df) == 0:
        raise ValueError("trade log contains no trades (0 rows)")


def _require_fees(df: pd.DataFrame) -> None:
    if "fees" not in df.columns:
        raise ValueError("missing required 'fees' column for cost calculation")


def _require_finite_fees(df: pd.DataFrame) -> np.ndarray:
    fees = df["fees"].to_numpy(dtype=float)
    if not np.isfinite(fees).all():
        raise ValueError("fees column contains non-finite values")
    return fees


def _baseline_costs(df: pd.DataFrame) -> np.ndarray:
    if "risk_money" not in df.columns:
        raise ValueError("missing required 'risk_money' column for cost calculation")

    risk = pd.to_numeric(df["risk_money"], errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(risk).all() or (risk <= 0.0).any():
        raise ValueError("risk_money must contain only finite positive values")

    costs = np.zeros(len(df), dtype=float)
    for column in _MONEY_COST_COLUMNS + _R_COST_COLUMNS:
        if column not in df.columns:
            continue

        raw = df[column]
        numeric = pd.to_numeric(raw, errors="coerce")
        invalid = raw.notna() & numeric.isna()
        if invalid.any():
            raise ValueError(f"{column} column contains non-numeric values")

        values = numeric.fillna(0.0).to_numpy(dtype=float)
        if not np.isfinite(values).all():
            raise ValueError(f"{column} column contains non-finite values")
        if column in _R_COST_COLUMNS:
            values = values * risk
        costs += values

    return costs


def has_baseline_costs(df: pd.DataFrame) -> bool:
    """Return whether the trade log contains any non-zero baseline cost."""
    return bool(np.any(_baseline_costs(df) != 0.0))


def _validate_multipliers(raw_seq: list) -> list[float]:
    if len(raw_seq) == 0:
        raise ValueError("multipliers must not be empty")

    validated: list[float] = []
    for m in raw_seq:
        if isinstance(m, bool):
            raise ValueError(f"multipliers contains invalid boolean value {m!r}")
        try:
            val = float(m)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"multipliers contains non-numeric value {m!r}") from exc
        if not np.isfinite(val) or val < 0.0:
            raise ValueError(f"multipliers must be non-negative and finite; got {m!r}")
        validated.append(val)
    return validated


def cost_stress(
    df: pd.DataFrame,
    multipliers: Sequence[float] = (1, 1.5, 2, 3),
) -> pd.DataFrame:
    """Evaluate metrics after scaling baseline execution costs.

    Stressed PnL = baseline ``pnl_net`` - (multiplier - 1) * baseline costs.
    Money costs use their supplied units; ``cost_r`` and ``slippage_r`` are
    converted to money using ``risk_money``. Missing or blank cost fields are
    treated as zero.
    """
    _require_non_empty(df)
    costs = _baseline_costs(df)

    if multipliers is None or isinstance(multipliers, (str, bytes)):
        raise ValueError("multipliers must be a non-empty sequence of non-negative finite numbers")
    try:
        raw_list = list(multipliers)
    except TypeError as exc:
        raise ValueError("multipliers must be a non-empty sequence of non-negative finite numbers") from exc

    mults = _validate_multipliers(raw_list)

    work = df.copy(deep=True)
    pnl_base = work["pnl_net"].to_numpy(dtype=float)
    risk = work["risk_money"].to_numpy(dtype=float)

    rows = []
    for raw_m, m in zip(raw_list, mults):
        stressed_pnl = pnl_base - (m - 1.0) * costs
        stressed_r = stressed_pnl / risk

        gross_profit = float(stressed_pnl[stressed_pnl > 0.0].sum())
        gross_loss = float(-stressed_pnl[stressed_pnl < 0.0].sum())
        pf = _profit_factor(gross_profit, gross_loss)

        rows.append(
            {
                "multiplier": raw_m,
                "mean_r": float(np.mean(stressed_r)),
                "net_pnl": float(np.sum(stressed_pnl)),
                "profit_factor": float(pf),
            }
        )

    return pd.DataFrame(
        rows,
        columns=["multiplier", "mean_r", "net_pnl", "profit_factor"],
    )


def breakeven_cost_multiplier(df: pd.DataFrame) -> float:
    """Compute cost multiplier at which average trade return hits breakeven."""
    _require_non_empty(df)
    _require_fees(df)
    fees = _require_finite_fees(df)

    work = df.copy(deep=True)
    pnl = work["pnl_net"].to_numpy(dtype=float)
    risk = work["risk_money"].to_numpy(dtype=float)

    mean_r = float(np.mean(pnl / risk))
    if mean_r <= 0.0:
        return 0.0

    mean_fee_r = float(np.mean(fees / risk))
    if mean_fee_r <= 0.0:
        return math.inf

    return float(1.0 + mean_r / mean_fee_r)


def max_drawdown_r(df: pd.DataFrame) -> float:
    """Maximum peak-to-trough drawdown in R units starting from 0.0."""
    if len(df) == 0:
        return 0.0

    work = df.copy(deep=True)
    r_arr = work["r_multiple"].to_numpy(dtype=float)
    curve = np.concatenate(([0.0], np.cumsum(r_arr)))
    peak = np.maximum.accumulate(curve)
    return float(np.max(peak - curve))


def symbol_concentration(df: pd.DataFrame) -> Dict[str, object]:
    """Compute top symbol share of cumulative R-multiple."""
    _require_non_empty(df)

    work = df.copy(deep=True)
    grouped = work.groupby("symbol", sort=True)["r_multiple"].sum()
    n_symbols = int(len(grouped))
    applicable = bool(n_symbols >= 2)

    # Sort by (-sum_r, symbol) so highest R wins and ties break alphabetically.
    items: list[Tuple[str, float]] = [
        (str(sym), float(val)) for sym, val in grouped.items()
    ]
    items.sort(key=lambda kv: (-kv[1], kv[0]))
    top_symbol, top_sum = items[0]

    total_sum = float(sum(val for _, val in items))
    if total_sum > 0.0:
        top_share: float = float(top_sum / total_sum)
    else:
        top_share = float("nan")

    return {
        "top_symbol": top_symbol,
        "top_share": top_share,
        "n_symbols": n_symbols,
        "applicable": applicable,
    }


def _format_period_labels(exit_ts: pd.Series, period: str) -> pd.Series:
    ts_utc = pd.to_datetime(exit_ts, utc=True)
    if period == "year":
        return ts_utc.dt.strftime("%Y")
    if period == "month":
        return ts_utc.dt.strftime("%Y-%m")
    if period == "quarter":
        q = ts_utc.dt.quarter
        return ts_utc.dt.year.astype(str) + "-Q" + q.astype(str)
    raise ValueError(f"invalid period {period!r}; expected one of 'year', 'quarter', 'month'")


def period_stats(df: pd.DataFrame, period: str) -> pd.DataFrame:
    """Aggregate n_trades, mean_r, and net_pnl by UTC year, quarter, or month."""
    if period not in _VALID_PERIODS:
        raise ValueError(f"invalid period {period!r}; expected one of 'year', 'quarter', 'month'")

    cols = ["period", "n_trades", "mean_r", "net_pnl"]
    if len(df) == 0:
        return pd.DataFrame(columns=cols)

    work = df.copy(deep=True)
    labels = _format_period_labels(work["exit_time"], period)
    work["_period_label"] = labels

    rows = []
    for label, g in work.groupby("_period_label", sort=True):
        rows.append(
            {
                "period": str(label),
                "n_trades": int(len(g)),
                "mean_r": float(g["r_multiple"].mean()),
                "net_pnl": float(g["pnl_net"].sum()),
            }
        )

    out = pd.DataFrame(rows, columns=cols)
    out = out.sort_values("period", kind="mergesort").reset_index(drop=True)
    return out


def edge_ci(
    df: pd.DataFrame,
    draws: int = 10000,
    seed: int = 1,
    alpha: float = 0.10,
) -> Dict[str, object]:
    """Compute monthly cluster-bootstrap confidence interval for mean R."""
    _require_non_empty(df)

    work = df.copy(deep=True)
    ts_utc = pd.to_datetime(work["exit_time"], utc=True)
    month_keys = ts_utc.dt.strftime("%Y-%m").tolist()
    r_values = work["r_multiple"].to_numpy(dtype=float)

    n_months = int(len(set(month_keys)))
    reliable = bool(n_months >= 6)

    lo, hi = cluster_bootstrap_ci(
        r_values,
        month_keys,
        draws=draws,
        seed=seed,
        alpha=alpha,
    )

    return {
        "lo": float(lo),
        "hi": float(hi),
        "n_months": n_months,
        "reliable": reliable,
    }