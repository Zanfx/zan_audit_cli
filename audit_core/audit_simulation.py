"""Monte Carlo drawdown simulation over historical trade R-multiples.

Model Assumptions & Disclaimer
------------------------------
* Trades are sorted deterministically by ``exit_time`` (tie-broken by
  ``entry_time``) on a copy of the input DataFrame without mutating the
  caller's data.
* Simulated paths sample from historical ``r_multiple`` values either
  independently (``block_size == 1``) or via circular blocks of length
  ``block_size`` with modulo wrap-around across the trade sequence.
* Equity starts at ``1.0`` and compounds multiplicatively via
  ``1.0 + risk_fraction * r`` per simulated trade step.
* If equity hits or drops below ``0.0`` at any step in a path, that path is
  marked ruined with ``max_dd = 1.0`` and ``final_equity = 0.0`` (even if
  subsequent steps would mathematically rebound).
* Simulation historical R-multiples ko dobara sample karta hai; yeh future ki
  guarantee nahi hai.
"""
from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd


def _is_strict_int(val: object) -> bool:
    return isinstance(val, (int, np.integer)) and not isinstance(val, bool)


def _validate_inputs(
    df: pd.DataFrame,
    risk_fraction: float,
    n_paths: int,
    horizon: Optional[int],
    block_size: int,
    thresholds_raw: list,
) -> tuple[float, int, int, int, list[float]]:
    if len(df) == 0:
        raise ValueError("trade log contains no trades (0 rows)")

    if "exit_time" not in df.columns:
        raise ValueError("missing required 'exit_time' column")

    if isinstance(risk_fraction, bool):
        raise ValueError("risk_fraction must be a finite number in (0, 1]")
    try:
        rf = float(risk_fraction)
    except (TypeError, ValueError) as exc:
        raise ValueError("risk_fraction must be a finite number in (0, 1]") from exc
    if not np.isfinite(rf) or not (0.0 < rf <= 1.0):
        raise ValueError("risk_fraction must be a finite number in (0, 1]")

    if not _is_strict_int(n_paths) or int(n_paths) < 1:
        raise ValueError("n_paths must be an integer >= 1")
    n_p = int(n_paths)

    if horizon is None:
        h = int(len(df))
    else:
        if not _is_strict_int(horizon) or int(horizon) < 1:
            raise ValueError("horizon must be None or an integer >= 1")
        h = int(horizon)

    if not _is_strict_int(block_size) or int(block_size) < 1:
        raise ValueError("block_size must be an integer >= 1")
    b = int(block_size)

    if len(thresholds_raw) == 0:
        raise ValueError("thresholds must not be empty")

    thresh_vals: list[float] = []
    seen_keys: set[str] = set()
    for t in thresholds_raw:
        if isinstance(t, bool):
            raise ValueError(f"thresholds contains invalid boolean value {t!r}")
        try:
            tf = float(t)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"thresholds contains non-numeric value {t!r}") from exc
        if not np.isfinite(tf) or not (0.0 < tf < 1.0):
            raise ValueError(f"thresholds values must be finite and in (0, 1); got {t!r}")
        key = f"{tf:.2f}"
        if key in seen_keys:
            raise ValueError(
                f"thresholds produce duplicate keys after rounding to 2 decimals: {key!r}"
            )
        seen_keys.add(key)
        thresh_vals.append(tf)

    if "r_multiple" not in df.columns:
        raise ValueError("missing required 'r_multiple' column")

    r_arr = df["r_multiple"].to_numpy(dtype=float)
    if len(r_arr) == 0 or not np.isfinite(r_arr).all():
        raise ValueError("r_multiple column contains non-finite values")

    return rf, n_p, h, b, thresh_vals


def _sample_indices(
    rng: np.random.Generator,
    n_trades: int,
    chunk_size: int,
    horizon: int,
    block_size: int,
) -> np.ndarray:
    if block_size == 1:
        return rng.integers(0, n_trades, size=(chunk_size, horizon))

    n_blocks = math.ceil(horizon / block_size)
    starts = rng.integers(0, n_trades, size=(chunk_size, n_blocks))
    offsets = np.arange(block_size, dtype=np.int64)[None, None, :]
    block_idx = (starts[:, :, None] + offsets) % n_trades
    return block_idx.reshape(chunk_size, n_blocks * block_size)[:, :horizon]


def drawdown_simulation(
    df: pd.DataFrame,
    risk_fraction: float = 0.01,
    n_paths: int = 10000,
    horizon: Optional[int] = None,
    block_size: int = 1,
    seed: int = 1,
    thresholds: Sequence[float] = (0.10, 0.20, 0.30),
) -> Dict[str, object]:
    """Simulate pathwise drawdowns and terminal equity via bootstrap resampling."""
    if thresholds is None or isinstance(thresholds, (str, bytes)):
        raise ValueError("thresholds must be a non-empty sequence of floats in (0, 1)")
    try:
        thresholds_list = list(thresholds)
    except TypeError as exc:
        raise ValueError("thresholds must be a non-empty sequence of floats in (0, 1)") from exc

    rf, n_p, h, b, thresh_vals = _validate_inputs(
        df=df,
        risk_fraction=risk_fraction,
        n_paths=n_paths,
        horizon=horizon,
        block_size=block_size,
        thresholds_raw=thresholds_list,
    )

    work = df.copy(deep=True)
    if "entry_time" in work.columns:
        work = work.sort_values(["exit_time", "entry_time"], kind="mergesort")
    else:
        work = work.sort_values(["exit_time"], kind="mergesort")
    work = work.reset_index(drop=True)

    r_vec = work["r_multiple"].to_numpy(dtype=np.float64)
    n_trades = int(len(r_vec))

    rng = np.random.default_rng(seed)

    all_dd = np.empty(n_p, dtype=np.float64)
    all_final = np.empty(n_p, dtype=np.float64)

    chunk_limit = max(1, min(1000, 2_000_000 // h))
    offset = 0
    with np.errstate(over="ignore", invalid="ignore"):
        while offset < n_p:
            cur_chunk = min(chunk_limit, n_p - offset)
            idx = _sample_indices(
                rng=rng,
                n_trades=n_trades,
                chunk_size=cur_chunk,
                horizon=h,
                block_size=b,
            )
            step_factors = 1.0 + rf * r_vec[idx]
            cum_steps = np.cumprod(step_factors, axis=1)
            ones = np.ones((cur_chunk, 1), dtype=np.float64)
            equity = np.concatenate((ones, cum_steps), axis=1)

            peak = np.maximum.accumulate(equity, axis=1)
            dd = np.max((peak - equity) / peak, axis=1)

            ruined = (equity <= 0.0).any(axis=1)
            final_eq = equity[:, -1].copy()

            if np.any(ruined):
                dd = np.where(ruined, 1.0, dd)
                final_eq = np.where(ruined, 0.0, final_eq)

            all_dd[offset : offset + cur_chunk] = dd
            all_final[offset : offset + cur_chunk] = final_eq
            offset += cur_chunk

    if not (np.isfinite(all_dd).all() and np.isfinite(all_final).all()):
        raise ValueError(
            "simulation overflow: non-finite equity; reduce risk_fraction or horizon"
        )

    prob_exceed: Dict[str, float] = {}
    for tf in thresh_vals:
        key = f"{tf:.2f}"
        prob_exceed[key] = float(np.mean(all_dd > tf))

    return {
        "risk_fraction": float(rf),
        "n_paths": int(n_p),
        "horizon": int(h),
        "block_size": int(b),
        "median_max_dd": float(np.median(all_dd)),
        "p90_max_dd": float(np.quantile(all_dd, 0.9)),
        "prob_exceed": prob_exceed,
        "prob_end_below_start": float(np.mean(all_final < 1.0)),
        "median_final_equity": float(np.median(all_final)),
    }