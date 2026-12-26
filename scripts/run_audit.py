from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Optional, Sequence

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from audit_core.audit_metrics import summarize
from audit_core.audit_scorecard import (
    cost_stress,
    edge_ci,
    has_baseline_costs,
    period_stats,
    symbol_concentration,
)
from audit_core.csv_ingestor import load_trade_csv
from audit_core.report_generator import build_markdown_report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a Markdown audit report from an offline trade CSV.",
    )
    parser.add_argument("--csv", required=True, help="Path to input trade CSV")
    parser.add_argument("--out", default=None, help="Output Markdown report path")
    parser.add_argument("--tz", default="UTC", help="Timezone for naive timestamps (default: UTC)")
    parser.add_argument(
        "--extra-cost-r",
        dest="extra_cost_r",
        type=float,
        default=0.0,
        help="Additional cost per trade in R units (default: 0.0)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not math.isfinite(args.extra_cost_r) or args.extra_cost_r < 0.0:
        print("Error: --extra-cost-r must be finite and non-negative", file=sys.stderr)
        return 2

    try:
        df = load_trade_csv(args.csv, tz_default=args.tz)
        work = df.copy(deep=True)

        if args.extra_cost_r > 0.0:
            work["pnl_net"] = work["pnl_net"] - args.extra_cost_r * work["risk_money"]
            work["r_multiple"] = work["pnl_net"] / work["risk_money"]

            existing_fees = (
                pd.to_numeric(work["fees"], errors="coerce")
                if "fees" in work.columns
                else pd.Series(0.0, index=work.index)
            )
            if "fees" in work.columns:
                invalid_fees = work["fees"].notna() & existing_fees.isna()
                if invalid_fees.any():
                    raise ValueError("fees column contains non-numeric values")
            work["fees"] = (
                existing_fees.fillna(0.0)
                + args.extra_cost_r * work["risk_money"]
            )

        stress = cost_stress(work) if has_baseline_costs(work) else None

        bundle = {
            "summary": summarize(work),
            "concentration": symbol_concentration(work),
            "quarterly_consistency": period_stats(work, "quarter"),
            "cost_stress": stress,
            "bootstrap_ci": edge_ci(work),
        }

        csv_path = Path(args.csv)
        out_path = Path(args.out) if args.out else Path("audit_reports") / f"{csv_path.stem}_audit.md"
        if out_path.suffix.lower() != ".md":
            raise ValueError("--out must be a Markdown .md path")

        report = build_markdown_report(work, bundle)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report, encoding="utf-8")
        print(f"Report written: {out_path}")
        return 0
    except FileNotFoundError as exc:
        print(f"Error: file not found: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Unexpected error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
