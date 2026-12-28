from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from audit_core.latency_audit import audit_latency_csv


def main() -> int:
    fixture = ROOT / "samples" / "latency_cases_synthetic.csv"
    try:
        results = audit_latency_csv(fixture)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    print("id  actual             expected")
    print("--  -----------------  -----------------")
    mismatches = 0
    for result in results:
        expected = result.expected or "(not provided)"
        print(f"{result.case_id:<3} {result.actual:<18} {expected}")
        if result.actual != result.expected:
            mismatches += 1

    if mismatches:
        print(f"Latency audit failed: {mismatches} mismatch(es)", file=sys.stderr)
        return 1
    print(f"Latency audit passed: {len(results)} case(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
