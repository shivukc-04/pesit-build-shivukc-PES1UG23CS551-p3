# P3: Late Delivery Report — Submission

## How to run

```bash
pip install -r requirements.txt && streamlit run app.py
```

Open in browser: `http://localhost:8501`

## Assumptions I made

- **Report date cutoff (`2026-12-08`)**: Shipments with a blank `delivered_at` (13 rows) or a delivery recorded after `2026-12-08` are treated as undelivered as of the report date and therefore **Breached** once due.
- **Hub holidays (`p3_holidays.txt`)**: Since hubs do not deliver on their holidays (`2026-12-06` for `PNQ-HADP` and `BLR-KORA`), any `promised_by` falling on a hub holiday rolls forward day-by-day to the next non-holiday day (`2026-12-07 23:59`, which makes `SF4102` **On Time**).
- **Boundary condition**: Deliveries completed at the exact promised timestamp (`delivered_at <= effective_promised_by`) count as **On Time** (`SF4100` at `2026-12-03 23:59`).
- **Mixed timestamp formats**: Slash-formatted timestamps (`04/12/2026 18:30` in `SF4101`) are parsed strictly as `DD/MM/YYYY HH:MM` (December 4, 2026), making `SF4101` **On Time**.
- **Anomalies (`SF4103`, `SF4009`, `SF4010`)**: `SF4103` (`promised_by < created_at`) is explicitly flagged as `promised_before_created` and counted as **Breached** by default (`BLR-KORA`: 12 due / 58.3%), with a UI checkbox (`exclude_invalid_promises`) to exclude it (`BLR-KORA`: 11 due / 54.5%). `SF4009` and `SF4010` (delivered on holiday `2026-12-06`) are flagged as `delivered_on_holiday`.

## One thing the AI got wrong and how I caught it

In Stage 1, the baseline `evaluate_shipments` logic silently counted `SF4103` (`promised_by < created_at`) as a normal breach without flagging the impossible promise date, ignored deliveries recorded on listed hub holidays (`SF4009` and `SF4010` on `2026-12-06`), and only checked `pd.isna(delivered)` without guarding `delivered_at.date() > report_date`. I caught these during Stage 2 row-by-row data inspection and unit test design, then added `_detect_anomalies` / `get_anomalies`, the `exclude_invalid_promises` toggle, and the `report_date` cutoff guard.

## One bug I hit and how I fixed it

`parse_timestamp` initially guarded `isinstance(value, float) and pd.isna(value)` before calling `str(value).strip()`. Under pandas 3.x, `pd.NA` and `pd.NaT` are not `float` instances, so they passed the guard, stringified to `"<NA>"` / `"NaT"`, and raised `ValueError`. I fixed this by simplifying the guard to `if value is None or pd.isna(value): return pd.NaT`, and also replaced Streamlit's deprecated `use_container_width=True` with `width="stretch"` for Streamlit 1.68 compatibility.

## What I would do with more time

- Add an interactive report-date picker and hub/status filters in the UI, plus CSV export for breached and anomalous shipments.
- Support configurable holiday rules (e.g., whether intermediate holidays between `created_at` and `promised_by` also extend the SLA, not only holidays falling on `promised_by`).
- Add automated Streamlit UI tests (`streamlit.testing.v1.AppTest`) alongside `test_logic.py` and GitHub Actions CI.
