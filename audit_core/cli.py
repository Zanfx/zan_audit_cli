"""Command-line interface for generating strategy audit reports."""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path
import re
import sys
import warnings
from typing import List, Optional, Sequence

from audit_core.audit_card import build_scorecard, json_safe, verdict
from audit_core.csv_ingestor import load_trade_csv
from audit_core.report_generator import render_report, write_report

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_FUNDING_MAP = {
    "yes": True,
    "no": False,
    "unknown": None,
}


def _reconfigure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError):
                pass


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="make_report.py",
        description="Generate a standalone HTML (and optional JSON) audit report from a trade CSV.",
    )
    parser.add_argument("csv", help="Path to input trade log CSV")
    parser.add_argument("--out", dest="out", default=None, help="Output .html report path")
    parser.add_argument("--label", dest="label", default=None, help="Client or strategy label")
    parser.add_argument(
        "--funding",
        dest="funding",
        choices=("yes", "no", "unknown"),
        default="unknown",
        help="Whether funding PnL is included (default: unknown)",
    )
    parser.add_argument("--tz", dest="tz", default=None, help="Source timezone for naive timestamps")
    parser.add_argument(
        "--risk",
        dest="risk",
        type=float,
        default=0.01,
        help="Risk fraction per trade for simulation (default: 0.01)",
    )
    parser.add_argument(
        "--paths",
        dest="paths",
        type=int,
        default=10000,
        help="Number of Monte Carlo simulation paths (default: 10000)",
    )
    parser.add_argument(
        "--seed",
        dest="seed",
        type=int,
        default=1,
        help="Random seed for simulation (default: 1)",
    )
    parser.add_argument(
        "--date",
        dest="date",
        default=None,
        help="Report date in YYYY-MM-DD format (default: today's local date)",
    )
    parser.add_argument(
        "--title",
        dest="title",
        default="Strategy Audit Report",
        help="Report title (default: Strategy Audit Report)",
    )
    parser.add_argument(
        "--json",
        dest="json_sidecar",
        action="store_true",
        default=False,
        help="Also write a JSON sidecar next to the HTML report",
    )
    return parser


def _resolve_out_path(csv_arg: str, out_arg: Optional[str]) -> Path:
    if out_arg is not None:
        out_path = Path(out_arg)
    else:
        raw_stem = Path(csv_arg).stem
        safe_stem = _SAFE_STEM_RE.sub("_", raw_stem)
        if not safe_stem:
            safe_stem = "report"
        out_path = Path("audit_reports") / f"{safe_stem}.html"

    if out_path.suffix.lower() != ".html":
        raise ValueError(f"output path must end with .html (got {out_path})")

    return out_path


def _validate_date(date_arg: Optional[str]) -> str:
    if date_arg is None:
        return datetime.date.today().isoformat()
    if not _DATE_RE.match(date_arg):
        raise ValueError("--date must be a valid date in YYYY-MM-DD format")
    try:
        parsed = datetime.date.fromisoformat(date_arg)
    except ValueError as exc:
        raise ValueError("--date must be a valid date in YYYY-MM-DD format") from exc
    return parsed.isoformat()


def _normalize_label(label_arg: Optional[str]) -> Optional[str]:
    if label_arg is None:
        return None
    stripped = label_arg.strip()
    return stripped if stripped else None


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the audit CLI and return exit code (0=ok, 1=unexpected error, 2=user/data error)."""
    _reconfigure_streams()

    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        out_path = _resolve_out_path(args.csv, args.out)
        report_date = _validate_date(args.date)
        clean_label = _normalize_label(args.label)
        funding_val = _FUNDING_MAP[args.funding]

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            df = load_trade_csv(args.csv, source_tz=args.tz)
            card = build_scorecard(
                df,
                risk_fraction=args.risk,
                n_paths=args.paths,
                seed=args.seed,
                funding_included=funding_val,
            )
            vr = verdict(card)

        # Build JSON text before writing any output files so errors leave no partial artifacts.
        json_text: Optional[str] = None
        json_path: Optional[Path] = None
        if args.json_sidecar:
            payload = {
                "scorecard": json_safe(card),
                "verdict": json_safe(vr),
            }
            json_text = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)
            json_path = out_path.with_suffix(".json")

        # Validate rendering works prior to writing files.
        _ = render_report(
            card,
            vr,
            title=args.title,
            client_label=clean_label,
            generated_on=report_date,
        )
        write_report(
            out_path,
            card,
            vr,
            title=args.title,
            client_label=clean_label,
            generated_on=report_date,
        )

        if json_path is not None and json_text is not None:
            json_path.parent.mkdir(parents=True, exist_ok=True)
            json_path.write_text(json_text, encoding="utf-8")

    except FileNotFoundError:
        print(f"Error: file not found: {args.csv}", file=sys.stderr)
        return 2
    except ValueError as exc:
        msg = str(exc)
        print(f"Error: {msg}", file=sys.stderr)
        if "requires source_tz" in msg:
            print(
                "Hint: your timestamps have no timezone. Pass --tz <zone>, e.g. --tz UTC or --tz America/New_York.",
                file=sys.stderr,
            )
        return 2
    except Exception as exc:
        print(f"Unexpected error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    seen_warnings: List[str] = []
    for item in caught:
        if issubclass(item.category, UserWarning):
            w_msg = str(item.message)
            if w_msg not in seen_warnings:
                seen_warnings.append(w_msg)
                print(f"Warning: {w_msg}", file=sys.stderr)

    counts = vr["counts"]
    print(f"Report written: {out_path}")
    print(
        f"Verdict: {vr['headline']} "
        f"({counts['green']} pass, {counts['yellow']} caution, {counts['red']} fail, {counts['na']} n/a)"
    )
    if json_path is not None:
        print(f"JSON written: {json_path}")

    return 0