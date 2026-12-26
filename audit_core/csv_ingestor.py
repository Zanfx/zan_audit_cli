"""Strict, deterministic CSV ingestion for trade logs.

Accounting & Policy Contract
----------------------------
* ``pnl_net`` is FEES-INCLUSIVE (any funding adjustments are declared by the
  client; the ingestor does not infer or add funding).
* ``risk_money`` is the planned risk at entry (strictly positive finite number)
  and does NOT include execution fees.
* Timezone policy for ``load_trade_csv(path, source_tz=None)``:
  - Inspect string/raw values first without silently forcing ``utc=True``.
  - A value is timezone-aware if it ends with ``Z``/``z`` or a ``+HH:MM`` /
    ``-HH:MM`` offset (or is already tz-aware).
  - Mixing naive and aware timestamps across ``entry_time`` and ``exit_time``
    raises ``ValueError`` (matching ``"mixed"``), checked before ``source_tz``.
  - If all timestamps are aware, convert to UTC and ignore ``source_tz``.
  - If all timestamps are naive and ``source_tz`` is ``None``, raise
    ``ValueError`` (matching ``"source_tz"``).
  - If all timestamps are naive and ``source_tz`` is provided, localize in
    ``ZoneInfo(source_tz)`` and convert to UTC; ambiguous or nonexistent DST
    timestamps raise ``ValueError``.

Contract
--------
``load_trade_csv(path, source_tz=None)`` returns a tidy DataFrame with at
minimum:
  * symbol      : str (stripped, uppercased)
  * side        : str ("LONG" | "SHORT")
  * entry_time  : datetime64[ns, UTC]
  * exit_time   : datetime64[ns, UTC]
  * pnl_net     : float (finite)
  * risk_money  : float (finite, > 0)
  * r_multiple  : float (provided, or derived as pnl_net / risk_money)

Extra client columns are preserved. Rows are sorted stably by
``(exit_time, entry_time)`` and indexed ``0..n-1``.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Optional, Union
import warnings
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = (
    "symbol",
    "side",
    "entry_time",
    "exit_time",
    "pnl_net",
    "risk_money",
)
VALID_SIDES = frozenset({"LONG", "SHORT"})
_OFFSET_RE = re.compile(r"(?:[Zz]|[+-]\d{2}:?\d{2})$")

PathLike = Union[str, Path]


class _TimezoneDefaultSentinel:
    def __repr__(self) -> str:
        return '"UTC"'


TZ_DEFAULT_SENTINEL = _TimezoneDefaultSentinel()


def _require_columns(df: pd.DataFrame, path: Path) -> None:
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(
            f"{path}: missing required column(s) {missing}; "
            f"found {list(df.columns)}"
        )


def _require_non_empty_rows(df: pd.DataFrame) -> None:
    if len(df) == 0:
        raise ValueError("trade CSV contains no trades (0 rows)")


def _normalize_symbols(df: pd.DataFrame) -> None:
    s = df["symbol"]
    if s.isna().any():
        raise ValueError("symbol column contains empty/NaN values")
    norm = s.astype(str).str.strip().str.upper()
    if (norm == "").any() or norm.isin({"NAN", "NONE"}).any():
        raise ValueError("symbol column contains empty/NaN values")
    df["symbol"] = norm


def _normalize_sides(df: pd.DataFrame) -> None:
    s = df["side"]
    norm = s.where(s.isna(), s.astype(str).str.strip().str.upper())
    bad_mask = norm.isna() | (~norm.isin(VALID_SIDES))
    if bad_mask.any():
        bad = sorted(norm.loc[bad_mask].dropna().unique().tolist())
        raise ValueError(
            f"side must be one of {sorted(VALID_SIDES)}; got {bad}"
        )
    df["side"] = norm


def _classify_tz_awareness(series: pd.Series) -> list[str]:
    """Classify each entry as 'aware' or 'naive' before UTC conversion."""
    states: list[str] = []
    for val in series.tolist():
        if val is None or (isinstance(val, float) and np.isnan(val)) or pd.isna(val):
            raise ValueError(f"{series.name}: missing timestamp value")
        if isinstance(val, pd.Timestamp):
            states.append("aware" if val.tzinfo is not None else "naive")
            continue
        text = str(val).strip()
        if not text:
            raise ValueError(f"{series.name}: empty timestamp value")
        if _OFFSET_RE.search(text):
            states.append("aware")
        else:
            states.append("naive")
    return states


def _parse_single_ts_series(
    series: pd.Series,
    is_aware: list[bool],
    source_tz: Optional[str],
) -> pd.Series:
    """Parse a homogeneous (all-aware or all-naive) timestamp column to UTC."""
    all_aware = all(is_aware)
    parsed_items: list[pd.Timestamp] = []

    if all_aware:
        for val in series.tolist():
            try:
                ts = pd.Timestamp(val)
                if ts.tzinfo is None:
                    ts = ts.tz_localize("UTC")
                else:
                    ts = ts.tz_convert("UTC")
            except Exception as exc:
                raise ValueError(f"{series.name}: unparseable timestamp {val!r}") from exc
            if pd.isna(ts):
                raise ValueError(f"{series.name}: unparseable timestamp {val!r}")
            parsed_items.append(ts)
        return pd.Series(parsed_items, index=series.index, dtype="datetime64[ns, UTC]")

    if source_tz is None:
        raise ValueError(f"{series.name}: naive timestamp requires source_tz")

    try:
        tz = ZoneInfo(source_tz)
    except Exception as exc:
        raise ValueError(f"invalid source_tz {source_tz!r}: {exc}") from exc

    for val in series.tolist():
        try:
            ts = pd.Timestamp(val)
        except Exception as exc:
            raise ValueError(f"{series.name}: unparseable timestamp {val!r}") from exc
        if pd.isna(ts):
            raise ValueError(f"{series.name}: unparseable timestamp {val!r}")
        if ts.tzinfo is not None:
            raise ValueError(f"{series.name}: unexpected timezone on {val!r}")
        try:
            localized = ts.tz_localize(tz, ambiguous="raise", nonexistent="raise")
        except Exception as exc:
            raise ValueError(
                f"{series.name}: ambiguous or nonexistent local time {val!r} in {source_tz}; export in UTC or fixed offset: {exc}"
            ) from exc
        parsed_items.append(localized.tz_convert("UTC"))

    return pd.Series(parsed_items, index=series.index, dtype="datetime64[ns, UTC]")


def _parse_timestamps(df: pd.DataFrame, source_tz: Optional[str] = None) -> None:
    entry_states = _classify_tz_awareness(df["entry_time"])
    exit_states = _classify_tz_awareness(df["exit_time"])
    combined_states = set(entry_states) | set(exit_states)

    if "naive" in combined_states and "aware" in combined_states:
        raise ValueError(
            "entry_time/exit_time contain mixed naive and timezone-aware timestamps"
        )

    df["entry_time"] = _parse_single_ts_series(
        df["entry_time"],
        [s == "aware" for s in entry_states],
        source_tz,
    )
    df["exit_time"] = _parse_single_ts_series(
        df["exit_time"],
        [s == "aware" for s in exit_states],
        source_tz,
    )

    bad_order = df["exit_time"] < df["entry_time"]
    if bad_order.any():
        n_bad = int(bad_order.sum())
        raise ValueError(f"{n_bad} row(s) have exit_time < entry_time")


def _parse_numeric_column(df: pd.DataFrame, col: str) -> pd.Series:
    raw = df[col]
    values: list[float] = []
    for item in raw.tolist():
        if item is None or (isinstance(item, float) and np.isnan(item)) or pd.isna(item):
            raise ValueError(f"{col}: missing or non-numeric value")
        if isinstance(item, bool):
            raise ValueError(f"{col}: boolean is not numeric")
        if isinstance(item, (int, float, np.number)):
            num = float(item)
        else:
            text = str(item).strip()
            if not text:
                raise ValueError(f"{col}: empty value in {col}")
            try:
                num = float(text)
            except ValueError as exc:
                raise ValueError(f"{col}: non-numeric value {item!r}") from exc

        if np.isnan(num):
            raise ValueError(f"{col}: NaN value")
        if not np.isfinite(num):
            raise ValueError(f"{col}: non-finite value {num!r}")
        values.append(num)

    return pd.Series(values, index=df.index, dtype="float64")


def _parse_numbers(df: pd.DataFrame) -> None:
    df["pnl_net"] = _parse_numeric_column(df, "pnl_net")
    df["risk_money"] = _parse_numeric_column(df, "risk_money")

    if (df["risk_money"] <= 0).any():
        raise ValueError("risk_money must be strictly positive")


def _ensure_r_multiple(df: pd.DataFrame) -> None:
    derived = df["pnl_net"] / df["risk_money"]
    if "r_multiple" not in df.columns:
        df["r_multiple"] = derived.astype("float64")
        return

    raw_r = df["r_multiple"]
    final_r: list[float] = []
    mismatch_count = 0

    for idx in range(len(df)):
        item = raw_r.iloc[idx]
        exp_val = float(derived.iloc[idx])

        is_blank = (
            item is None
            or pd.isna(item)
            or (isinstance(item, str) and item.strip() == "")
        )
        if is_blank:
            final_r.append(exp_val)
            continue

        try:
            client_val = float(str(item).strip()) if isinstance(item, str) else float(item)
        except Exception as exc:
            raise ValueError(f"r_multiple: invalid value {item!r}") from exc

        if not np.isfinite(client_val):
            raise ValueError(f"r_multiple: non-finite value {item!r}")

        if not np.isclose(client_val, exp_val, rtol=1e-6, atol=1e-9):
            mismatch_count += 1
        final_r.append(client_val)

    df["r_multiple"] = pd.Series(final_r, index=df.index, dtype="float64")
    if mismatch_count > 0:
        warnings.warn(
            f"r_multiple mismatch detected in {mismatch_count} row(s); keeping client values",
            UserWarning,
            stacklevel=2,
        )


def _warn_duplicates(df: pd.DataFrame) -> None:
    dup_mask = df.duplicated(subset=list(REQUIRED_COLUMNS), keep="first")
    n_dups = int(dup_mask.sum())
    if n_dups > 0:
        warnings.warn(
            f"duplicate trade rows detected ({n_dups} duplicate row(s)); keeping all rows",
            UserWarning,
            stacklevel=2,
        )


def load_trade_csv(
    path: PathLike,
    source_tz: Optional[str] = None,
    tz_default: Optional[str] = TZ_DEFAULT_SENTINEL,
) -> pd.DataFrame:
    """Load and validate a trade CSV.

    ``tz_default`` is the backward-compatible alias for specifying the timezone
    used for naive timestamps.  ``source_tz`` remains supported and takes
    precedence when both arguments are supplied.
    """
    effective_tz = source_tz if source_tz is not None else (
        None if tz_default is TZ_DEFAULT_SENTINEL else tz_default
    )

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(p)

    with p.open("r", encoding="utf-8-sig", newline="") as fh:
        df = pd.read_csv(fh)

    df.columns = [str(c).strip().lower() for c in df.columns]
    _require_columns(df, p)
    _require_non_empty_rows(df)
    _normalize_symbols(df)
    _normalize_sides(df)
    _parse_timestamps(df, source_tz=effective_tz)
    _parse_numbers(df)
    _ensure_r_multiple(df)
    _warn_duplicates(df)

    df = (
        df.sort_values(["exit_time", "entry_time"], kind="mergesort")
        .reset_index(drop=True)
    )
    return df