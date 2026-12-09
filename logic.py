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
    """Parse mixed-format timestamp strings (ISO or DD/MM/YYYY) into Timestamp or NaT."""
    if value is None or pd.isna(value):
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
            hub, date_str = parts[0].strip(), parts[1].strip()
            holiday_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            holidays.setdefault(hub, set()).add(holiday_date)
    return holidays


def load_shipments(path: Path) -> pd.DataFrame:
    """Load shipments CSV, normalize IDs/hubs, and parse timestamp columns."""
    df = pd.read_csv(path, dtype={"shipment_id": str, "hub": str})
    df["shipment_id"] = df["shipment_id"].str.strip()
    df["hub"] = df["hub"].str.strip()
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


def _detect_anomalies(
    df: pd.DataFrame,
    holidays: Dict[str, Set[date]],
) -> pd.DataFrame:
    """Flag data-quality anomalies: promised_by < created_at and holiday deliveries."""
    df["is_invalid_promise"] = (
        df["promised_by"].notna()
        & df["created_at"].notna()
        & (df["promised_by"] < df["created_at"])
    )

    def _delivered_on_holiday(row: pd.Series) -> bool:
        delivered = row["delivered_at"]
        if pd.isna(delivered):
            return False
        return delivered.date() in holidays.get(row["hub"], set())

    df["is_holiday_delivery"] = df.apply(_delivered_on_holiday, axis=1)
    df["has_anomaly"] = df["is_invalid_promise"] | df["is_holiday_delivery"]

    def _format_reasons(row: pd.Series) -> str:
        reasons = []
        if row["is_invalid_promise"]:
            reasons.append("promised_before_created")
        if row["is_holiday_delivery"]:
            reasons.append("delivered_on_holiday")
        return "; ".join(reasons)

    df["anomaly_reasons"] = df.apply(_format_reasons, axis=1)
    return df


def evaluate_shipments(
    shipments_df: pd.DataFrame,
    holidays: Dict[str, Set[date]],
    report_date: date = DEFAULT_REPORT_DATE,
) -> pd.DataFrame:
    """Compute effective deadlines, due/SLA status, and anomaly flags per shipment."""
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
        if pd.isna(delivered) or delivered.date() > report_date:
            return "Breached"
        if delivered <= row["effective_promised_by"]:
            return "On Time"
        return "Breached"

    df["status"] = df.apply(_classify_status, axis=1)
    df["is_on_time"] = df["status"] == "On Time"
    df["is_breached"] = df["status"] == "Breached"
    return _detect_anomalies(df, holidays)


def get_anomalies(evaluated_df: pd.DataFrame) -> pd.DataFrame:
    """Return all shipments flagged with any data-quality or operational anomaly."""
    cols = [
        "shipment_id",
        "hub",
        "created_at",
        "promised_by",
        "delivered_at",
        "status",
        "anomaly_reasons",
    ]
    return evaluated_df.loc[evaluated_df["has_anomaly"], cols].reset_index(drop=True)


def summarize_by_hub(
    evaluated_df: pd.DataFrame,
    exclude_invalid_promises: bool = False,
) -> pd.DataFrame:
    """Aggregate shipment metrics per hub for due shipments.

    By default, shipments with ``promised_by < created_at`` remain flagged and
    counted in SLA totals (classified as Breached); set
    ``exclude_invalid_promises=True`` to omit those corrupt rows from totals.
    """
    due_mask = evaluated_df["is_due"]
    if exclude_invalid_promises:
        due_mask = due_mask & ~evaluated_df["is_invalid_promise"]
    due_df = evaluated_df[due_mask]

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
    exclude_invalid_promises: bool = False,
) -> pd.DataFrame:
    """Load data files from data_dir and return the per-hub SLA summary table."""
    shipments = load_shipments(data_dir / SHIPMENTS_FILENAME)
    holidays = load_holidays(data_dir / HOLIDAYS_FILENAME)
    evaluated = evaluate_shipments(shipments, holidays, report_date=report_date)
    return summarize_by_hub(
        evaluated,
        exclude_invalid_promises=exclude_invalid_promises,
    )
