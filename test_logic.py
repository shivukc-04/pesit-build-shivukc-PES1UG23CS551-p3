"""Unit tests for P3 Late Delivery Report core logic."""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from logic import (
    BASE_DIR,
    DEFAULT_REPORT_DATE,
    HOLIDAYS_FILENAME,
    SHIPMENTS_FILENAME,
    adjust_for_holidays,
    build_hub_report,
    evaluate_shipments,
    get_anomalies,
    load_holidays,
    load_shipments,
    parse_timestamp,
    summarize_by_hub,
)


@pytest.fixture(scope="module")
def repo_evaluated() -> pd.DataFrame:
    """Load and evaluate the real repository dataset once for invariant checks."""
    shipments = load_shipments(BASE_DIR / SHIPMENTS_FILENAME)
    holidays = load_holidays(BASE_DIR / HOLIDAYS_FILENAME)
    return evaluate_shipments(shipments, holidays, report_date=DEFAULT_REPORT_DATE)


def test_parse_timestamp_mixed_formats() -> None:
    """Slash date 04/12/2026 18:30 must parse strictly as Dec 4, 2026 (not Apr 12)."""
    ts_slash = parse_timestamp("04/12/2026 18:30")
    assert ts_slash == pd.Timestamp(2026, 12, 4, 18, 30)
    assert ts_slash.month == 12
    assert ts_slash.day == 4

    ts_iso = parse_timestamp("2026-12-04 17:19")
    assert ts_iso == pd.Timestamp(2026, 12, 4, 17, 19)

    assert pd.isna(parse_timestamp(""))
    assert pd.isna(parse_timestamp(None))
    assert pd.isna(parse_timestamp(pd.NA))


def test_sf4101_mixed_date_on_time(repo_evaluated: pd.DataFrame) -> None:
    """SF4101 uses DD/MM/YYYY format and was delivered on Dec 4 before 23:59 -> On Time."""
    row = repo_evaluated.loc[repo_evaluated["shipment_id"] == "SF4101"].iloc[0]
    assert row["delivered_at"] == pd.Timestamp(2026, 12, 4, 18, 30)
    assert row["status"] == "On Time"
    assert bool(row["is_on_time"]) is True


def test_blank_delivered_at_is_breached(repo_evaluated: pd.DataFrame) -> None:
    """Shipments with blank delivered_at and promised_by <= 2026-12-08 are Breached."""
    undelivered = repo_evaluated[repo_evaluated["delivered_at"].isna()]
    assert len(undelivered) == 13
    assert (undelivered["status"] == "Breached").all()
    assert undelivered["is_breached"].all()

    # Also verify report_date cutoff: a delivery made on Dec 8 is still undelivered on Dec 7.
    df = pd.DataFrame(
        [
            {
                "shipment_id": "T1",
                "hub": "BLR-KORA",
                "created_at": pd.Timestamp(2026, 12, 4, 10, 0),
                "promised_by": pd.Timestamp(2026, 12, 5, 23, 59),
                "delivered_at": pd.Timestamp(2026, 12, 8, 12, 0),
            }
        ]
    )
    evaluated = evaluate_shipments(df, {}, report_date=date(2026, 12, 7))
    assert evaluated.iloc[0]["status"] == "Breached"


def test_holiday_roll_forward_sf4102(repo_evaluated: pd.DataFrame) -> None:
    """SF4102 (PNQ-HADP) rolls from holiday 2026-12-06 to 2026-12-07 23:59 -> On Time."""
    row = repo_evaluated.loc[repo_evaluated["shipment_id"] == "SF4102"].iloc[0]
    assert row["promised_by"] == pd.Timestamp(2026, 12, 6, 23, 59)
    assert row["effective_promised_by"] == pd.Timestamp(2026, 12, 7, 23, 59)
    assert row["delivered_at"] == pd.Timestamp(2026, 12, 7, 11, 0)
    assert row["status"] == "On Time"

    # Consecutive holidays should roll forward past all of them.
    rolled = adjust_for_holidays(
        pd.Timestamp(2026, 12, 6, 23, 59),
        {date(2026, 12, 6), date(2026, 12, 7)},
    )
    assert rolled == pd.Timestamp(2026, 12, 8, 23, 59)


def test_exact_boundary_sf4100(repo_evaluated: pd.DataFrame) -> None:
    """SF4100 delivered_at == promised_by (23:59) must be On Time (<=); +1 min is Breached."""
    row = repo_evaluated.loc[repo_evaluated["shipment_id"] == "SF4100"].iloc[0]
    assert row["delivered_at"] == row["effective_promised_by"]
    assert row["status"] == "On Time"

    late_df = pd.DataFrame(
        [
            {
                "shipment_id": "T2",
                "hub": "BLR-WHFD",
                "created_at": pd.Timestamp(2026, 12, 1, 10, 0),
                "promised_by": pd.Timestamp(2026, 12, 3, 23, 59),
                "delivered_at": pd.Timestamp(2026, 12, 4, 0, 0),
            }
        ]
    )
    evaluated = evaluate_shipments(late_df, {}, report_date=DEFAULT_REPORT_DATE)
    assert evaluated.iloc[0]["status"] == "Breached"


def test_anomaly_detection_sf4103_sf4009_sf4010(repo_evaluated: pd.DataFrame) -> None:
    """Flag SF4103 (promised_by < created_at) and SF4009/SF4010 (holiday deliveries)."""
    anomalies = get_anomalies(repo_evaluated)
    assert set(anomalies["shipment_id"]) == {"SF4009", "SF4010", "SF4103"}

    sf4103 = repo_evaluated.loc[repo_evaluated["shipment_id"] == "SF4103"].iloc[0]
    assert bool(sf4103["is_invalid_promise"]) is True
    assert bool(sf4103["is_holiday_delivery"]) is False
    assert sf4103["anomaly_reasons"] == "promised_before_created"
    assert sf4103["status"] == "Breached"

    for sid in ("SF4009", "SF4010"):
        row = repo_evaluated.loc[repo_evaluated["shipment_id"] == sid].iloc[0]
        assert bool(row["is_holiday_delivery"]) is True
        assert bool(row["is_invalid_promise"]) is False
        assert row["anomaly_reasons"] == "delivered_on_holiday"

    # Verify default keeps SF4103 counted, while exclude_invalid_promises=True drops it.
    included = summarize_by_hub(repo_evaluated, exclude_invalid_promises=False)
    excluded = summarize_by_hub(repo_evaluated, exclude_invalid_promises=True)

    kora_inc = included.loc[included["Hub"] == "BLR-KORA"].iloc[0]
    kora_exc = excluded.loc[excluded["Hub"] == "BLR-KORA"].iloc[0]
    assert (kora_inc["Shipments Due"], kora_inc["Breached"]) == (12, 7)
    assert (kora_exc["Shipments Due"], kora_exc["Breached"]) == (11, 6)


def test_build_hub_report_uses_relative_path() -> None:
    """build_hub_report runs cleanly with default relative Path(__file__).parent."""
    summary = build_hub_report()
    assert list(summary.columns) == [
        "Hub",
        "Shipments Due",
        "Delivered On Time",
        "Breached",
        "Breach %",
    ]
    assert len(summary) == 3
    assert summary["Shipments Due"].sum() == 34
