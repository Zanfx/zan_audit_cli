"""Standalone timestamp-causality checks for event feeds."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping, Optional

_REQUIRED_COLUMNS = ("id", "event_time", "received_time", "decision_time")
_LATE_THRESHOLD = timedelta(milliseconds=500)


@dataclass(frozen=True)
class LatencyAuditResult:
    case_id: str
    actual: str
    expected: Optional[str]


def _parse_utc_timestamp(value: str, *, row_id: str, column: str) -> datetime:
    text = value.strip()
    if not text:
        raise ValueError(f"row {row_id}: {column} must not be blank")

    try:
        timestamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            timestamp = datetime.strptime(text, "%H:%M:%S.%f")
        except ValueError:
            try:
                timestamp = datetime.strptime(text, "%H:%M:%S")
            except ValueError as exc:
                raise ValueError(
                    f"row {row_id}: invalid {column} timestamp {text!r}"
                ) from exc

    if timestamp.tzinfo is not None:
        timestamp = timestamp.astimezone(timezone.utc).replace(tzinfo=None)
    return timestamp


def audit_latency_rows(
    rows: Iterable[Mapping[str, str]],
) -> list[LatencyAuditResult]:
    """Classify rows in input order; naive timestamps and time-only values are UTC."""
    results = []
    latest_causal_event: Optional[datetime] = None

    for row_number, row in enumerate(rows, start=2):
        case_id = (row.get("id") or "").strip() or str(row_number)
        received_text = (row.get("received_time") or "").strip()
        decision_text = (row.get("decision_time") or "").strip()
        expected = (row.get("expected") or "").strip() or None

        if not received_text:
            actual = "UNVERIFIABLE"
        else:
            event_time = _parse_utc_timestamp(
                row.get("event_time") or "", row_id=case_id, column="event_time"
            )
            received_time = _parse_utc_timestamp(
                received_text, row_id=case_id, column="received_time"
            )
            if received_time < event_time:
                actual = "CLOCK_MISMATCH"
            elif not decision_text:
                actual = "UNVERIFIABLE"
            else:
                decision_time = _parse_utc_timestamp(
                    decision_text,
                    row_id=case_id,
                    column="decision_time",
                )
                if decision_time < received_time:
                    actual = "LOOKAHEAD"
                elif (
                    latest_causal_event is not None
                    and event_time < latest_causal_event
                ):
                    actual = "OUT_OF_ORDER"
                elif received_time - event_time > _LATE_THRESHOLD:
                    actual = "LATE_BUT_CAUSAL"
                else:
                    actual = "PASS"

                if latest_causal_event is None or event_time > latest_causal_event:
                    latest_causal_event = event_time

        results.append(
            LatencyAuditResult(case_id=case_id, actual=actual, expected=expected)
        )

    return results


def audit_latency_csv(path: str | Path) -> list[LatencyAuditResult]:
    """Read and classify a CSV containing event, receipt, and decision timestamps."""
    with Path(path).open("r", encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.DictReader(csv_file)
        fieldnames = reader.fieldnames or []
        missing = [column for column in _REQUIRED_COLUMNS if column not in fieldnames]
        if missing:
            raise ValueError(f"CSV is missing required columns: {', '.join(missing)}")
        return audit_latency_rows(reader)
