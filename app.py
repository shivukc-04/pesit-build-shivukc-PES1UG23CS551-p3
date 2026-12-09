"""Streamlit UI for P3: Late Delivery Report."""

import streamlit as st

from logic import (
    BASE_DIR,
    DEFAULT_REPORT_DATE,
    HOLIDAYS_FILENAME,
    SHIPMENTS_FILENAME,
    evaluate_shipments,
    get_anomalies,
    load_holidays,
    load_shipments,
    summarize_by_hub,
)


def main() -> None:
    st.set_page_config(page_title="P3 - Late Delivery Report", layout="wide")
    st.title("Late Delivery Report (Per Hub)")
    st.caption(
        f"Report date: {DEFAULT_REPORT_DATE.isoformat()} | "
        "Sorted by Breach % descending (worst hubs first)"
    )

    shipments_df = load_shipments(BASE_DIR / SHIPMENTS_FILENAME)
    holidays = load_holidays(BASE_DIR / HOLIDAYS_FILENAME)
    evaluated_df = evaluate_shipments(
        shipments_df,
        holidays,
        report_date=DEFAULT_REPORT_DATE,
    )

    exclude_invalid_promises = st.checkbox(
        "Exclude invalid promises (promised_by < created_at, e.g. SF4103)",
        value=False,
        help=(
            "When unchecked (default), SF4103 is flagged and counted as Breached "
            "(BLR-KORA: 12 due / 58.3%). When checked, SF4103 is excluded "
            "(BLR-KORA: 11 due / 54.5%)."
        ),
    )

    summary_df = summarize_by_hub(
        evaluated_df,
        exclude_invalid_promises=exclude_invalid_promises,
    )

    st.dataframe(
        summary_df,
        width="stretch",
        hide_index=True,
        column_config={
            "Breach %": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )

    st.download_button(
        label="Download Hub Breach Report (CSV)",
        data=summary_df.to_csv(index=False),
        file_name="hub_breach_report.csv",
        mime="text/csv",
    )

    anomalies_df = get_anomalies(evaluated_df)
    with st.expander(f"Data Anomalies ({len(anomalies_df)})", expanded=False):
        st.caption(
            "Shipments with corrupt timestamps (promised_before_created) or "
            "deliveries recorded on a listed hub holiday (delivered_on_holiday)."
        )
        st.dataframe(anomalies_df, width="stretch", hide_index=True)

    evaluated_display_cols = [
        "shipment_id",
        "hub",
        "created_at",
        "promised_by",
        "effective_promised_by",
        "delivered_at",
        "status",
        "anomaly_reasons",
    ]
    with st.expander(
        f"All Evaluated Shipments ({len(evaluated_df)})",
        expanded=False,
    ):
        st.dataframe(
            evaluated_df[evaluated_display_cols],
            width="stretch",
            hide_index=True,
        )


if __name__ == "__main__":
    main()
