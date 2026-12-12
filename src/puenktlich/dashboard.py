"""Streamlit dashboard: delays by line and by hour of day.

Run with:  puenktlich dashboard   (or: streamlit run src/puenktlich/dashboard.py)
"""

from __future__ import annotations

import dataclasses

import plotly.express as px
import streamlit as st

from puenktlich import config, queries

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

st.set_page_config(page_title="Pünktlich", page_icon="🚆", layout="wide")


@st.cache_resource
def get_connection():
    return queries.connect()


def fmt_pct(value) -> str:
    return "n/a" if value != value or value is None else f"{value:.1f} %"


def main() -> None:
    st.title("Pünktlich: Swiss public transport punctuality")
    st.caption(
        "Delays of trains, buses, trams and boats in Switzerland, by line and by hour of day. "
        f"On time = under {config.ON_TIME_THRESHOLD_S // 60} min late; "
        f"late = {config.LATE_THRESHOLD_S // 60} min or more."
    )

    if not queries.has_data():
        st.warning(
            f"No data found in `{config.mart_dir()}`. Run `puenktlich fetch --last 3` and "
            "`puenktlich build`, then reload."
        )
        return

    con = get_connection()
    opts = queries.filter_options(con)

    with st.sidebar:
        st.header("Filters")
        picked = st.date_input(
            "Operating days",
            value=(opts["min_day"], opts["max_day"]),
            min_value=opts["min_day"],
            max_value=opts["max_day"],
        )
        if len(picked) != 2:  # the user has picked the first day of a range, not yet the last
            st.info("Pick the last day of the range.")
            st.stop()
        start, end = picked
        event_type = st.radio(
            "Measured at",
            ["arrival", "departure"],
            horizontal=True,
            help="Punctuality at the moment the vehicle arrives at / leaves a stop.",
        )
        products = st.multiselect("Transport type", opts["products"])
        operators = st.multiselect("Operator", opts["operators"])
        min_measured = st.slider("Min. measured stops per line", 1, 500, 30)

    f = queries.Filters(
        start=start,
        end=end,
        event_type=event_type,
        products=tuple(products),
        operators=tuple(operators),
    )

    s = queries.summary(con, f)
    if not s["n_measured"]:
        st.info("No measured stop events for this selection.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("On time", fmt_pct(s["punctuality_pct"]))
    c2.metric("Mean delay", f"{s['mean_delay_min']:.1f} min")
    c3.metric("Late", fmt_pct(s["late_pct"]))
    c4.metric("Cancelled stops", fmt_pct(s["cancelled_pct"]))

    tab_hour, tab_line, tab_heat = st.tabs(["By hour of day", "By line", "Weekday × hour"])

    with tab_hour:
        line_options = [""] + queries.by_line(con, f, min_measured)["line_key"].tolist()
        chosen = st.selectbox(
            "Line (optional)", line_options, format_func=lambda x: x or "All lines"
        )
        fh = dataclasses.replace(f, line_key=chosen or None)
        hours = queries.by_hour(con, fh)
        left, right = st.columns(2)
        left.plotly_chart(
            px.line(
                hours,
                x="hour",
                y="punctuality_pct",
                markers=True,
                labels={"hour": "Scheduled hour", "punctuality_pct": "On time (%)"},
                title="Share of stops on time",
            ),
            use_container_width=True,
        )
        right.plotly_chart(
            px.bar(
                hours,
                x="hour",
                y="mean_delay_min",
                labels={"hour": "Scheduled hour", "mean_delay_min": "Mean delay (min)"},
                title="Mean delay",
            ),
            use_container_width=True,
        )

    with tab_line:
        lines = queries.by_line(con, f, min_measured)
        st.caption(
            f"{len(lines)} lines with at least {min_measured} measured stops. Least punctual first."
        )
        worst = lines.head(20).iloc[::-1]
        st.plotly_chart(
            px.bar(
                worst,
                x="punctuality_pct",
                y="line_key",
                orientation="h",
                labels={"punctuality_pct": "On time (%)", "line_key": ""},
                title="20 least punctual lines",
            ),
            use_container_width=True,
        )
        st.dataframe(
            lines.rename(
                columns={
                    "line_key": "Line",
                    "product": "Type",
                    "n_measured": "Measured stops",
                    "punctuality_pct": "On time %",
                    "late_pct": "Late %",
                    "mean_delay_min": "Mean delay (min)",
                    "cancelled_pct": "Cancelled %",
                }
            )[
                [
                    "Line",
                    "Type",
                    "Measured stops",
                    "On time %",
                    "Late %",
                    "Mean delay (min)",
                    "Cancelled %",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )

    with tab_heat:
        grid = queries.weekday_hour(con, f)
        pivot = grid.pivot(index="weekday", columns="hour", values="punctuality_pct")
        pivot.index = [WEEKDAYS[i - 1] for i in pivot.index]
        st.plotly_chart(
            px.imshow(
                pivot,
                aspect="auto",
                color_continuous_scale="RdYlGn",
                labels={"x": "Scheduled hour", "y": "", "color": "On time (%)"},
                title="Share of stops on time",
            ),
            use_container_width=True,
        )
        if opts["min_day"] == opts["max_day"] or (end - start).days < 6:
            st.caption("Fewer than 7 days selected: some weekdays are empty.")

    st.divider()
    st.caption(
        "Source: opentransportdata.swiss, Ist-Daten (actual data) v2, published by SBB and "
        "partners under open terms of use (source must be cited)."
    )


main()
