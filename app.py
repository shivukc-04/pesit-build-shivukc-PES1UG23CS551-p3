"""Minimal Streamlit app for P3: Late Delivery Report."""

import streamlit as st

from logic import DEFAULT_REPORT_DATE, build_hub_report


def main() -> None:
    st.set_page_config(page_title="P3 - Late Delivery Report", layout="centered")
    st.title("Late Delivery Report (Per Hub)")
    st.caption(f"Report date: {DEFAULT_REPORT_DATE.isoformat()}")

    summary_df = build_hub_report()

    st.dataframe(
        summary_df,
        width="stretch",
        hide_index=True,
        column_config={
            "Breach %": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )


if __name__ == "__main__":
    main()
