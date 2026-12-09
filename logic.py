"""Core business logic for P3: Late Delivery Report."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, Set

import pandas as pd

BASE_DIR = Path(__file__).parent
SHIPMENTS_FILENAME = "p3_shipments.csv"
HOLIDAYS_FILENAME = "p3_holidays.txt"
DEFAULT_REPORT_DATE = date(2026, 12, 8)

TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y",
)


def parse_timestamp(value: object) -> pd.Timestamp:
    """Parse mixed-format timestamp strings into pandas Timestamp (or NaT)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return pd.NaT
    text = str(value).strip()
    if not text:
        return pd.NaT
    for fmt in TIMESTAMP_FORMATS:
        try:
            return pd.Timestamp(datetime.strptime(text, fmt))
        except ValueError:
            continue
    raise ValueError(f"Unrecognized timestamp format: {text!r}")


def load_holidays(path: Path) -> Dict[str, Set[date]]:
    """Load per-hub holiday dates from a whitespace-delimited text file."""
    holidays: Dict[str, Set[date]] = {}
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            hub, date_str = parts[0], parts[1]
            holiday_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            holidays.setdefault(hub, set()).add(holiday_date)
    return holidays


def load_shipments(path: Path) -> pd.DataFrame:
    """Load shipments CSV and parse all timestamp columns."""
    df = pd.read_csv(path, dtype={"shipment_id": str, "hub": str})
    for col in ("created_at", "promised_by", "delivered_at"):
        df[col] = df[col].apply(parse_timestamp)
    return df


def adjust_for_holidays(
    promised_ts: pd.Timestamp,
    hub_holidays: Set[date],
) -> pd.Timestamp:
    """Roll promised_by forward to the next non-holiday date if it lands on a hub holiday."""
    if pd.isna(promised_ts) or not hub_holidays:
        return promised_ts
    adjusted = promised_ts
    while adjusted.date() in hub_holidays:
        adjusted = adjusted + timedelta(days=1)
    return adjusted


def evaluate_shipments(
    shipments_df: pd.DataFrame,
    holidays: Dict[str, Set[date]],
    report_date: date = DEFAULT_REPORT_DATE,
) -> pd.DataFrame:
    """Compute effective deadlines, due status, and SLA breach status per shipment."""
    df = shipments_df.copy()

    df["effective_promised_by"] = df.apply(
        lambda row: adjust_for_holidays(
            row["promised_by"],
            holidays.get(row["hub"], set()),
        ),
        axis=1,
    )

    df["is_due"] = df["effective_promised_by"].dt.date <= report_date

    def _classify_status(row: pd.Series) -> str:
        if not row["is_due"]:
            return "Not Yet Due"
        delivered = row["delivered_at"]
        if pd.isna(delivered):
            return "Breached"
        if delivered <= row["effective_promised_by"]:
            return "On Time"
        return "Breached"

    df["status"] = df.apply(_classify_status, axis=1)
    df["is_on_time"] = df["status"] == "On Time"
    df["is_breached"] = df["status"] == "Breached"
    return df


def summarize_by_hub(evaluated_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate shipment metrics per hub for all due shipments."""
    due_df = evaluated_df[evaluated_df["is_due"]]
    if due_df.empty:
        return pd.DataFrame(
            columns=[
                "Hub",
                "Shipments Due",
                "Delivered On Time",
                "Breached",
                "Breach %",
            ]
        )

    summary = (
        due_df.groupby("hub", as_index=False)
        .agg(
            **{
                "Shipments Due": ("shipment_id", "count"),
                "Delivered On Time": ("is_on_time", "sum"),
                "Breached": ("is_breached", "sum"),
            }
        )
        .rename(columns={"hub": "Hub"})
    )

    summary["Delivered On Time"] = summary["Delivered On Time"].astype(int)
    summary["Breached"] = summary["Breached"].astype(int)
    summary["Breach %"] = (
        (summary["Breached"] / summary["Shipments Due"]) * 100.0
    ).round(1)

    return summary.sort_values(
        by=["Breach %", "Breached", "Hub"],
        ascending=[False, False, True],
    ).reset_index(drop=True)


def build_hub_report(
    data_dir: Path = BASE_DIR,
    report_date: date = DEFAULT_REPORT_DATE,
) -> pd.DataFrame:
    """Load data files from data_dir and return the per-hub SLA summary table."""
    shipments = load_shipments(data_dir / SHIPMENTS_FILENAME)
    holidays = load_holidays(data_dir / HOLIDAYS_FILENAME)
    evaluated = evaluate_shipments(shipments, holidays, report_date=report_date)
    return summarize_by_hub(evaluated)
